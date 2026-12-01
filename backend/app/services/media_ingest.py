from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Callable, Optional

from app.config import get_ffmpeg_path, get_ffprobe_path
from app.models.schemas import VideoInfo


def _parse_fps(rate_str: str) -> float:
    if not rate_str:
        return 30.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            n, d = float(num), float(den)
            return round(n / d, 2) if d > 0 else 30.0
        except ValueError:
            return 30.0
    try:
        return round(float(rate_str), 2)
    except ValueError:
        return 30.0


def probe_video(video_path: str | Path) -> VideoInfo:
    p = Path(video_path)
    if not p.exists():
        raise FileNotFoundError(f"File video tidak ditemukan: {p}")

    ffprobe = get_ffprobe_path()
    cmd = [
        ffprobe,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(p),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"Gagal membaca metadata video (ffprobe): {res.stderr.strip()}")

    info = json.loads(res.stdout)
    streams = info.get("streams", [])
    fmt = info.get("format", {})

    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not vstream:
        raise ValueError("File ini tidak memiliki stream video yang valid.")

    width = int(vstream.get("width", 1920))
    height = int(vstream.get("height", 1080))
    fps = _parse_fps(vstream.get("avg_frame_rate") or vstream.get("r_frame_rate") or "30/1")
    duration = float(fmt.get("duration") or vstream.get("duration") or 0.0)

    return VideoInfo(
        path=str(p.resolve()),
        filename=p.name,
        width=width,
        height=height,
        duration=round(duration, 2),
        fps=fps if fps > 0 else 30.0,
        has_audio=astream is not None,
        size_bytes=p.stat().st_size,
    )


def extract_preview_frame(
    video_path: str | Path,
    out_image_path: str | Path,
    timestamp_sec: float = 0.0,
) -> Path:
    ffmpeg = get_ffmpeg_path()
    out = Path(out_image_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ts = max(0.0, timestamp_sec)
    cmd = [
        ffmpeg,
        "-y",
        "-ss",
        f"{ts:.3f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0 or not out.exists():
        # Retry at t=0 if seeking near EOF failed
        cmd[3] = "0"
        res2 = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res2.returncode != 0 or not out.exists():
            raise RuntimeError(f"Gagal mengekstrak preview frame: {res2.stderr.strip()}")
    return out


def parse_hms_to_seconds(ts: Optional[str]) -> Optional[float]:
    if not ts or not ts.strip():
        return None
    s = ts.strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    parts = s.split(":")
    try:
        nums = [float(x) for x in parts]
    except ValueError as exc:
        raise ValueError(f"Format waktu tidak valid: '{ts}'. Gunakan HH:MM:SS atau MM:SS.") from exc
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    raise ValueError(f"Format waktu tidak valid: '{ts}'.")


def probe_youtube_url(url: str) -> dict:
    try:
        import yt_dlp  # type: ignore
    except ImportError as exc:
        raise RuntimeError("Paket yt-dlp belum terpasang di environment Python.") from exc

    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 15,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        msg = str(exc)
        if any(k in msg.lower() for k in ("timed out", "connection", "getaddrinfo", "ssl", "403", "blocked", "unable to download")):
            raise RuntimeError(
                "Tidak bisa terhubung ke YouTube dari jaringan saat ini (kemungkinan diblokir Wi-Fi kantor/firewall). "
                "Kamu bisa tetap memakai tab File Lokal, atau coba lagi di jaringan yang membuka akses YouTube."
            ) from exc
        raise RuntimeError(f"Gagal membaca info YouTube: {msg}") from exc

    return {
        "id": info.get("id", ""),
        "title": info.get("title", "YouTube Video"),
        "uploader": info.get("uploader") or info.get("channel") or "",
        "duration": float(info.get("duration") or 0),
        "thumbnail": info.get("thumbnail", ""),
        "is_live": bool(info.get("is_live", False)),
        "was_live": bool(info.get("was_live", False)),
        "webpage_url": info.get("webpage_url") or url,
    }


def download_youtube_video(
    url: str,
    output_dir: Path,
    max_height: int = 1080,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> tuple[Path, dict]:
    try:
        import yt_dlp  # type: ignore
    except ImportError as exc:
        raise RuntimeError("Paket yt-dlp belum terpasang.") from exc

    ffmpeg_path = get_ffmpeg_path()
    output_dir.mkdir(parents=True, exist_ok=True)
    out_tmpl = str(output_dir / "source_%(id)s.%(ext)s")

    def hook(d: dict) -> None:
        if not progress_cb:
            return
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            pct = (downloaded / total * 100.0) if total > 0 else 0.0
            speed = d.get("_speed_str", "").strip()
            eta = d.get("_eta_str", "").strip()
            progress_cb(min(92.0, pct * 0.92), f"Mengunduh YouTube... {pct:.1f}% ({speed}, ETA {eta})")
        elif status == "finished":
            progress_cb(95.0, "Menggabungkan video & audio (FFmpeg)...")

    ydl_opts: dict = {
        "format": f"bestvideo[height<={max_height}][ext=mp4]+bestaudio[ext=m4a]/best[height<={max_height}][ext=mp4]/best[height<={max_height}]/best",
        "merge_output_format": "mp4",
        "outtmpl": out_tmpl,
        "ffmpeg_location": str(Path(ffmpeg_path).parent),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
        "socket_timeout": 20,
    }

    start_sec = parse_hms_to_seconds(start_time)
    end_sec = parse_hms_to_seconds(end_time)
    if start_sec is not None or end_sec is not None:
        s_val = start_sec if start_sec is not None else 0.0
        e_val = end_sec if end_sec is not None else 999999.0
        if e_val <= s_val:
            raise ValueError("Waktu selesai (end_time) harus lebih besar dari waktu mulai (start_time).")
        ydl_opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [(s_val, e_val)])
        ydl_opts["force_keyframes_at_cuts"] = True

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
    except Exception as exc:
        msg = str(exc)
        if any(k in msg.lower() for k in ("timed out", "connection", "getaddrinfo", "ssl", "403", "blocked", "unable to download")):
            raise RuntimeError(
                "Gagal mengunduh dari YouTube karena akses jaringan diblokir/terputus. "
                "Gunakan File Lokal atau jalankan di jaringan yang membuka akses YouTube."
            ) from exc
        raise RuntimeError(f"Gagal mengunduh video YouTube: {msg}") from exc

    # Locate the merged mp4 file
    candidate = Path(filename)
    if not candidate.exists():
        mp4_alt = candidate.with_suffix(".mp4")
        if mp4_alt.exists():
            candidate = mp4_alt
        else:
            mp4s = sorted(output_dir.glob("source_*.*"), key=lambda x: x.stat().st_mtime, reverse=True)
            if not mp4s:
                raise RuntimeError("Video selesai diunduh tetapi file output tidak ditemukan.")
            candidate = mp4s[0]

    meta = {
        "title": info.get("title", "YouTube Video"),
        "uploader": info.get("uploader") or info.get("channel") or "",
        "webpage_url": info.get("webpage_url") or url,
    }
    return candidate, meta
