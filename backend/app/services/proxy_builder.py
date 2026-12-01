from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Optional

from app.config import detect_hardware, get_ffmpeg_path
from app.services.subtitle_engine import _format_ass_time


def _fmt_mmss(sec: float) -> str:
    sec = max(0.0, sec)
    m = int(sec // 60)
    s = int(sec % 60)
    return f"{m:02d}:{s:02d}"


def _write_reel_timestamp_ass(
    out_ass: Path,
    reel_map: list[dict[str, Any]],
    width: int = 640,
    height: int = 360,
) -> Path:
    """Create a lightweight ASS subtitle burning the exact ORIGINAL VOD timestamp every second
    onto the proxy reel so Gemini Native Video can read exact VOD seconds directly off the video!
    """
    lines = [
        "[Script Info]",
        "Title: Proxy Reel VOD Timestamps",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        # High-contrast yellow badge with solid black box (BorderStyle=3) at top-left (Alignment=7)
        "Style: Stamp,Arial,22,&H0000F0FF,&H0000F0FF,&H00000000,&HC0000000,-1,0,0,0,100,100,0,0,3,4,0,7,10,10,8,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    for item in reel_map:
        cid = item["id"]
        r_start = float(item["reel_start"])
        v_start = float(item["vod_start"])
        seg_dur = float(item["duration"])
        n_ticks = max(1, int(seg_dur))
        for sec_i in range(n_ticks):
            t0 = r_start + sec_i
            t1 = min(r_start + seg_dur, t0 + 1.0)
            if t1 <= t0:
                continue
            vod_sec = int(round(v_start + sec_i))
            label = f"KANDIDAT #{cid} | VOD {vod_sec}s ({_fmt_mmss(vod_sec)})"
            lines.append(
                f"Dialogue: 0,{_format_ass_time(t0)},{_format_ass_time(t1)},Stamp,,0,0,0,,{label}"
            )

    out_ass.parent.mkdir(parents=True, exist_ok=True)
    out_ass.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_ass


def build_candidate_video_reel(
    video_path: str | Path,
    candidates: list[dict[str, Any]],
    duration: float,
    out_dir: Path,
    has_audio: bool = True,
    max_candidates: int = 8,
    window_before: float = 16.0,
    window_after: float = 14.0,
    fps: int = 10,
    width: int = 640,
    height: int = 360,
) -> tuple[Optional[Path], list[dict[str, Any]]]:
    """Stitch the top Stage-1 gaming candidates into ONE lightweight 360p MP4 proxy reel WITH AUDIO
    and burned-in per-second original VOD timestamps so Gemini Native Video can actually WATCH & HEAR
    the gunfights, kill sounds, voice tone, and POV vs Spectate status!
    """
    if not candidates or duration <= 0:
        return None, []

    ffmpeg = get_ffmpeg_path()
    hw = detect_hardware()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Pick up to max_candidates, capped at ~240s total so file stays ~8-14MB (instant inline upload!)
    chosen = candidates[:max_candidates]
    reel_map: list[dict[str, Any]] = []
    reel_cursor = 0.0

    for cand in chosen:
        pk = float(cand["peak_ts"])
        vs = max(0.0, round(pk - window_before, 1))
        ve = min(duration, round(pk + window_after, 1))
        if ve - vs < 4.0:
            vs = max(0.0, round(min(duration - 4.0, vs), 1))
            ve = min(duration, round(vs + 4.0, 1))
        seg_dur = round(ve - vs, 2)
        if seg_dur < 1.5:
            continue
        reel_map.append(
            {
                "id": cand["id"],
                "peak_ts": pk,
                "vod_start": vs,
                "vod_end": ve,
                "reel_start": round(reel_cursor, 2),
                "reel_end": round(reel_cursor + seg_dur, 2),
                "duration": seg_dur,
            }
        )
        reel_cursor += seg_dur

    if not reel_map:
        return None, []

    ass_name = "proxy_reel_stamps.ass"
    ass_path = out_dir / ass_name
    use_ass = bool(hw.get("libass_available", True))
    if use_ass:
        _write_reel_timestamp_ass(ass_path, reel_map, width=width, height=height)

    reel_path = out_dir / "candidate_proxy_reel.mp4"
    if reel_path.exists():
        try:
            reel_path.unlink()
        except Exception:
            pass

    # Build single-pass FFmpeg filter_complex
    n = len(reel_map)
    parts: list[str] = []
    for i in range(n):
        parts.append(
            f"[{i}:v]fps={fps},scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setpts=PTS-STARTPTS,format=yuv420p[v{i}]"
        )
        if has_audio:
            parts.append(
                f"[{i}:a:0]aresample=24000,aformat=sample_fmts=fltp:channel_layouts=mono,asetpts=PTS-STARTPTS[a{i}]"
            )

    if n == 1:
        v_cat = "[v0]"
        a_cat = "[a0]" if has_audio else ""
    else:
        if has_audio:
            in_str = "".join(f"[v{i}][a{i}]" for i in range(n))
            parts.append(f"{in_str}concat=n={n}:v=1:a=1[vcat][acat]")
            v_cat, a_cat = "[vcat]", "[acat]"
        else:
            in_str = "".join(f"[v{i}]" for i in range(n))
            parts.append(f"{in_str}concat=n={n}:v=1:a=0[vcat]")
            v_cat, a_cat = "[vcat]", ""

    if use_ass:
        parts.append(f"{v_cat}ass={ass_name},format=yuv420p[vout]")
    else:
        parts.append(f"{v_cat}format=yuv420p[vout]")

    filter_complex = ";".join(parts)

    encoders = ["h264_nvenc", "libx264"] if hw.get("nvenc_available") else ["libx264"]
    for enc in encoders:
        cmd = [ffmpeg, "-y", "-v", "error"]
        for item in reel_map:
            cmd.extend([
                "-accurate_seek",
                "-ss",
                f"{item['vod_start']:.3f}",
                "-t",
                f"{item['duration']:.3f}",
                "-avoid_negative_ts",
                "make_zero",
                "-i",
                str(video_path),
            ])
        cmd.extend(["-filter_complex", filter_complex, "-map", "[vout]"])
        if has_audio and a_cat:
            cmd.extend(["-map", a_cat, "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-ar", "24000"])

        if enc == "h264_nvenc":
            cmd.extend(["-c:v", "h264_nvenc", "-preset", "p1", "-rc", "vbr", "-cq", "30", "-b:v", "0", "-maxrate", "420k", "-bufsize", "840k"])
        else:
            cmd.extend(["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-maxrate", "420k", "-bufsize", "840k"])

        cmd.extend(["-movflags", "+faststart", str(reel_path.resolve())])

        res = subprocess.run(cmd, cwd=str(out_dir), capture_output=True, text=True, timeout=240)
        if res.returncode == 0 and reel_path.exists() and reel_path.stat().st_size > 1024:
            return reel_path, reel_map

    return None, []


def compress_reference_video(
    src_path: str | Path,
    out_path: Path,
    max_duration: float = 95.0,
) -> Path:
    """Compress a user-uploaded TikTok/Shorts reference clip into a tiny 360p/12fps MP4 with audio
    so Gemini Native Video can watch 1-3 viral reference clips cleanly in seconds.
    """
    ffmpeg = get_ffmpeg_path()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Keep aspect ratio (works for both 9:16 TikTok vertical and 16:9 horizontal), cap shortest side at 360px
    vf = "scale='if(gt(iw,ih),-2,360)':'if(gt(iw,ih),360,-2)',fps=12,format=yuv420p"
    cmd = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        str(src_path),
        "-t",
        f"{max_duration:.1f}",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "28",
        "-maxrate",
        "450k",
        "-bufsize",
        "900k",
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        "-ac",
        "1",
        "-ar",
        "24000",
        "-movflags",
        "+faststart",
        str(out_path.resolve()),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 512:
        raise RuntimeError(f"Gagal memproses video referensi: {res.stderr[-300:]}")
    return out_path
