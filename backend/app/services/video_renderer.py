from __future__ import annotations

import re
import subprocess
import threading
from pathlib import Path
from typing import Callable, Optional

from app.config import detect_hardware, get_ffmpeg_path
from app.models.schemas import (
    ClipCandidate,
    ClipSegment,
    LayoutConfig,
    RectNorm,
    SubtitleStyle,
    VideoInfo,
)
from app.services.ai_curator import build_stitched_words
from app.services.subtitle_engine import generate_ass_file, sync_edited_text_to_words

XFADE_MAP: dict[str, str] = {
    "fade": "fadeblack",
    "flash": "fadewhite",
    "slide": "smoothleft",
}


def _even(val: int, minimum: int = 16) -> int:
    v = max(minimum, int(val))
    return v - (v % 2)


def _norm_rect_to_px(rect: RectNorm, src_w: int, src_h: int) -> tuple[int, int, int, int]:
    x = max(0, min(src_w - 16, int(round(rect.x * src_w))))
    y = max(0, min(src_h - 16, int(round(rect.y * src_h))))
    w = _even(int(round(rect.w * src_w)), minimum=16)
    h = _even(int(round(rect.h * src_h)), minimum=16)
    if x + w > src_w:
        w = _even(src_w - x, minimum=16)
    if y + h > src_h:
        h = _even(src_h - y, minimum=16)
    return x, y, w, h


def _hex_to_ffmpeg_color(hex_color: str) -> str:
    c = (hex_color or "#22d3ee").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        c = "22d3ee"
    return f"0x{c}"


def _build_layout_chain(
    input_idx: int,
    prefix: str,
    video_info: VideoInfo,
    layout: LayoutConfig,
    out_label: str,
    fps: Optional[int] = None,
    out_w: int = 1080,
    out_h: int = 1920,
) -> list[str]:
    src_w, src_h = video_info.width, video_info.height
    parts: list[str] = []
    norm_tail = f"fps={fps},settb=AVTB,setpts=PTS-STARTPTS,format=yuv420p" if fps else "format=yuv420p"

    if layout.mode == "split":
        top_h = _even(int(round(out_h * layout.split_ratio)), minimum=200)
        bot_h = _even(out_h - top_h, minimum=400)
        if top_h + bot_h != out_h:
            bot_h = out_h - top_h

        fx, fy, fw, fh = _norm_rect_to_px(layout.facecam_box, src_w, src_h)
        gx, gy, gw, gh = _norm_rect_to_px(layout.gameplay_box, src_w, src_h)

        parts.append(f"[{input_idx}:v]split=2[{prefix}_cam][{prefix}_game]")
        parts.append(
            f"[{prefix}_cam]crop={fw}:{fh}:{fx}:{fy},"
            f"scale={out_w}:{top_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{top_h},setsar=1[{prefix}_top]"
        )
        parts.append(
            f"[{prefix}_game]crop={gw}:{gh}:{gx}:{gy},"
            f"scale={out_w}:{bot_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{bot_h},setsar=1[{prefix}_bot]"
        )
        parts.append(f"[{prefix}_top][{prefix}_bot]vstack=inputs=2[{prefix}_st]")
        current = f"[{prefix}_st]"

        if layout.divider_enabled and layout.divider_thickness > 0:
            bar_color = _hex_to_ffmpeg_color(layout.divider_color)
            bar_y = max(0, top_h - layout.divider_thickness // 2)
            parts.append(
                f"{current}drawbox=x=0:y={bar_y}:w={out_w}:h={layout.divider_thickness}:color={bar_color}:t=fill[{prefix}_div]"
            )
            current = f"[{prefix}_div]"

        parts.append(f"{current}{norm_tail}[{out_label}]")

    elif layout.mode == "blur":
        gx, gy, gw, gh = _norm_rect_to_px(layout.gameplay_box, src_w, src_h)
        parts.append(f"[{input_idx}:v]split=2[{prefix}_bgsrc][{prefix}_fgsrc]")
        parts.append(
            f"[{prefix}_bgsrc]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},boxblur=24:6,setsar=1[{prefix}_bg]"
        )
        parts.append(
            f"[{prefix}_fgsrc]crop={gw}:{gh}:{gx}:{gy},"
            f"scale={out_w}:-2:force_original_aspect_ratio=decrease,setsar=1[{prefix}_fg]"
        )
        parts.append(f"[{prefix}_bg][{prefix}_fg]overlay=(W-w)/2:(H-h)/2,{norm_tail}[{out_label}]")

    else:  # "full"
        gx, gy, gw, gh = _norm_rect_to_px(layout.gameplay_box, src_w, src_h)
        parts.append(
            f"[{input_idx}:v]crop={gw}:{gh}:{gx}:{gy},"
            f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},setsar=1,{norm_tail}[{out_label}]"
        )

    return parts


def _build_multi_segment_filter(
    segments: list[ClipSegment],
    video_info: VideoInfo,
    layout: LayoutConfig,
    ass_filename: Optional[str],
    transition: str,
    transition_duration: float,
    fps: int,
) -> tuple[str, bool]:
    """Build filter_complex stitching N segments with optional transitions, subtitles, and normalized audio."""
    parts: list[str] = []
    seg_durs = [max(0.5, s.end - s.start) for s in segments]
    n = len(segments)

    for i in range(n):
        parts.extend(
            _build_layout_chain(
                input_idx=i,
                prefix=f"s{i}",
                video_info=video_info,
                layout=layout,
                out_label=f"v{i}",
                fps=fps,
            )
        )
        if video_info.has_audio:
            parts.append(
                f"[{i}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]"
            )

    if n == 1:
        v_stitched = "[v0]"
        a_stitched = "[a0]" if video_info.has_audio else ""
    elif transition == "cut" or transition not in XFADE_MAP:
        if video_info.has_audio:
            inputs_str = "".join(f"[v{i}][a{i}]" for i in range(n))
            parts.append(f"{inputs_str}concat=n={n}:v=1:a=1[vcat][acat]")
            v_stitched = "[vcat]"
            a_stitched = "[acat]"
        else:
            inputs_str = "".join(f"[v{i}]" for i in range(n))
            parts.append(f"{inputs_str}concat=n={n}:v=1:a=0[vcat]")
            v_stitched = "[vcat]"
            a_stitched = ""
    else:
        xf_name = XFADE_MAP[transition]
        v_cur = "[v0]"
        a_cur = "[a0]"
        cum_dur = seg_durs[0]

        for i in range(1, n):
            td = round(min(transition_duration, seg_durs[i - 1] * 0.35, seg_durs[i] * 0.35), 3)
            td = max(0.08, td)
            offset = round(max(0.05, cum_dur - td), 3)
            v_next = f"[vx{i}]"
            parts.append(f"{v_cur}[v{i}]xfade=transition={xf_name}:duration={td}:offset={offset}{v_next}")
            v_cur = v_next
            if video_info.has_audio:
                a_next = f"[ax{i}]"
                parts.append(f"{a_cur}[a{i}]acrossfade=d={td}:c1=tri:c2=tri{a_next}")
                a_cur = a_next
            cum_dur = offset + seg_durs[i]

        v_stitched = v_cur
        a_stitched = a_cur if video_info.has_audio else ""

    if ass_filename:
        parts.append(f"{v_stitched}ass={ass_filename},format=yuv420p[vout]")
    else:
        parts.append(f"{v_stitched}format=yuv420p[vout]")

    mapped_audio = False
    if video_info.has_audio and a_stitched:
        parts.append(f"{a_stitched}loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
        mapped_audio = True

    return ";".join(parts), mapped_audio


def _run_ffmpeg_encode(
    cmd: list[str],
    cwd: Path,
    clip_duration: float,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> tuple[bool, str]:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    stderr_tail: list[str] = []

    def _drain_stderr() -> None:
        if not proc.stderr:
            return
        for raw in proc.stderr:
            stderr_tail.append(raw.rstrip())
            if len(stderr_tail) > 40:
                del stderr_tail[0]

    err_thread = threading.Thread(target=_drain_stderr, daemon=True)
    err_thread.start()

    dur_us = max(1.0, clip_duration * 1_000_000.0)
    if proc.stdout:
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time_us="):
                val_str = line.split("=", 1)[1].strip()
                if val_str.isdigit():
                    pct = min(99.0, (int(val_str) / dur_us) * 100.0)
                    if progress_cb:
                        progress_cb(pct, f"Rendering video... {pct:.0f}%")

    proc.wait()
    err_thread.join(timeout=5)
    return proc.returncode == 0, "\n".join(stderr_tail[-15:])


def render_clip(
    video_info: VideoInfo,
    clip: ClipCandidate,
    layout: LayoutConfig,
    subtitle: SubtitleStyle,
    output_dir: Path,
    work_dir: Path,
    encoder: str = "auto",
    fps: int = 30,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> tuple[Path, str]:
    """Render a vertical 1080x1920 gaming video (single clip or stitched multi-clip Hook+Highlights) via NVENC."""
    ffmpeg = get_ffmpeg_path()
    hw = detect_hardware()

    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Determine active segments (supports both single-clip & multi-clip compilations seamlessly)
    if clip.segments and len(clip.segments) > 0:
        active_segments = list(clip.segments)
        words, _, total_duration = build_stitched_words(
            active_segments,
            transition=clip.transition,
            transition_duration=clip.transition_duration,
        )
        total_duration = max(1.0, total_duration)
    else:
        total_duration = max(1.0, clip.end - clip.start)
        words = clip.subtitle_words
        if clip.subtitle_text is not None:
            current_joined = " ".join(w.word for w in words).strip()
            if clip.subtitle_text.strip() != current_joined:
                words = sync_edited_text_to_words(clip.subtitle_text, words, total_duration)
        active_segments = [
            ClipSegment(
                id=clip.id,
                role="clip",
                start=clip.start,
                end=clip.end,
                subtitle_words=words,
                subtitle_text=clip.subtitle_text,
            )
        ]

    has_overlay_layer = (subtitle.enabled and len(words) > 0) or bool(layout.watermark_text.strip())
    ass_filename: Optional[str] = None
    if has_overlay_layer and hw.get("libass_available", True):
        ass_filename = f"sub_{clip.id}.ass"
        generate_ass_file(
            out_path=work_dir / ass_filename,
            words=words,
            style=subtitle,
            clip_duration=total_duration,
            layout=layout,
        )

    filter_complex, has_mapped_audio = _build_multi_segment_filter(
        segments=active_segments,
        video_info=video_info,
        layout=layout,
        ass_filename=ass_filename,
        transition=clip.transition,
        transition_duration=clip.transition_duration,
        fps=fps,
    )

    safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "_", clip.title).strip("_")[:36] or f"clip_{clip.id}"
    out_path = output_dir / f"{safe_title}_{clip.id}.mp4"

    want_nvenc = (encoder == "h264_nvenc") or (encoder == "auto" and bool(hw.get("nvenc_available")))
    attempts = ["h264_nvenc", "libx264"] if want_nvenc else ["libx264"]

    last_err = ""
    for used_enc in attempts:
        if progress_cb:
            enc_label = "NVIDIA NVENC (GPU)" if used_enc == "h264_nvenc" else "x264 (CPU)"
            seg_note = f" ({len(active_segments)} klip digabung)" if len(active_segments) > 1 else ""
            progress_cb(3.0, f"Memulai render 1080x1920{seg_note} via {enc_label}...")

        cmd = [ffmpeg, "-y"]
        for seg in active_segments:
            seg_dur = max(0.5, seg.end - seg.start)
            cmd.extend([
                "-accurate_seek",
                "-ss",
                f"{seg.start:.3f}",
                "-t",
                f"{seg_dur:.3f}",
                "-avoid_negative_ts",
                "make_zero",
                "-i",
                str(video_info.path),
            ])

        cmd.extend(["-filter_complex", filter_complex, "-map", "[vout]"])

        if has_mapped_audio:
            cmd.extend(["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"])

        cmd.extend(["-r", str(fps)])

        if used_enc == "h264_nvenc":
            cmd.extend(
                [
                    "-c:v",
                    "h264_nvenc",
                    "-preset",
                    "p4",
                    "-rc",
                    "vbr",
                    "-cq",
                    "20",
                    "-b:v",
                    "0",
                    "-pix_fmt",
                    "yuv420p",
                ]
            )
        else:
            cmd.extend(
                [
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "20",
                    "-pix_fmt",
                    "yuv420p",
                ]
            )

        cmd.extend(
            [
                "-movflags",
                "+faststart",
                "-progress",
                "pipe:1",
                "-nostats",
                str(out_path.resolve()),
            ]
        )

        ok, err_text = _run_ffmpeg_encode(cmd, cwd=work_dir, clip_duration=total_duration, progress_cb=progress_cb)
        if ok and out_path.exists() and out_path.stat().st_size > 0:
            if progress_cb:
                progress_cb(100.0, f"Render selesai via {used_enc}!")
            return out_path, used_enc
        last_err = err_text

    raise RuntimeError(f"FFmpeg gagal merender klip: {last_err}")
