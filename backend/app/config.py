from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
BIN_DIR = BACKEND_DIR / "bin"
DATA_DIR = BACKEND_DIR / "data"
PROJECTS_DIR = DATA_DIR / "projects"
EXPORTS_DIR = DATA_DIR / "exports"
UPLOADS_DIR = DATA_DIR / "uploads"
SETTINGS_FILE = DATA_DIR / "settings.json"

for _d in (BIN_DIR, DATA_DIR, PROJECTS_DIR, EXPORTS_DIR, UPLOADS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def setup_cuda_dll_paths() -> list[str]:
    """Register pip-installed NVIDIA CUDA/cuDNN DLL directories on Windows."""
    added: list[str] = []
    if sys.platform != "win32":
        return added

    site_candidates: list[Path] = []
    for p in sys.path:
        path_obj = Path(p)
        if path_obj.name == "site-packages" and path_obj.exists():
            site_candidates.append(path_obj)
    venv_site = BACKEND_DIR / ".venv" / "Lib" / "site-packages"
    if venv_site.exists() and venv_site not in site_candidates:
        site_candidates.append(venv_site)

    dll_subpaths = [
        Path("nvidia") / "cublas" / "bin",
        Path("nvidia") / "cudnn" / "bin",
        Path("nvidia") / "cuda_runtime" / "bin",
        Path("ctranslate2"),
    ]

    for site_dir in site_candidates:
        for sub in dll_subpaths:
            full = site_dir / sub
            if full.exists():
                full_str = str(full)
                if full_str not in added:
                    try:
                        os.add_dll_directory(full_str)
                    except (AttributeError, OSError):
                        pass
                    if full_str not in os.environ.get("PATH", ""):
                        os.environ["PATH"] = full_str + os.pathsep + os.environ.get("PATH", "")
                    added.append(full_str)
    return added


# Initialize CUDA DLL discovery immediately on module import
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
setup_cuda_dll_paths()


def _find_binary(name: str) -> Optional[str]:
    exe = f"{name}.exe" if sys.platform == "win32" else name
    local_bin = BIN_DIR / exe
    if local_bin.exists():
        return str(local_bin)

    in_path = shutil.which(name)
    if in_path:
        return in_path

    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            winget_link = Path(local_app) / "Microsoft" / "WinGet" / "Links" / exe
            if winget_link.exists():
                return str(winget_link)
            pkgs = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
            if pkgs.exists():
                for match in pkgs.rglob(exe):
                    return str(match)
        for fallback in (Path("C:/ffmpeg/bin") / exe, Path("C:/Program Files/ffmpeg/bin") / exe):
            if fallback.exists():
                return str(fallback)
    return None


def get_ffmpeg_path() -> str:
    path = _find_binary("ffmpeg")
    if not path:
        raise FileNotFoundError(
            "FFmpeg tidak ditemukan. Pastikan ffmpeg.exe ada di backend/bin atau PATH sistem."
        )
    return path


def get_ffprobe_path() -> str:
    path = _find_binary("ffprobe")
    if not path:
        raise FileNotFoundError(
            "FFprobe tidak ditemukan. Pastikan ffprobe.exe ada di backend/bin atau PATH sistem."
        )
    return path


class AppSettings(BaseModel):
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    whisper_model: str = "small"
    preferred_encoder: str = "auto"  # auto | h264_nvenc | libx264
    output_fps: int = 30
    watermark_default: str = ""


def load_settings() -> AppSettings:
    if SETTINGS_FILE.exists():
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            return AppSettings(**data)
        except Exception:
            pass
    return AppSettings()


def save_settings(settings: AppSettings) -> AppSettings:
    SETTINGS_FILE.write_text(
        json.dumps(settings.model_dump(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return settings


_HW_CACHE: Optional[dict[str, Any]] = None


def detect_hardware(force_refresh: bool = False) -> dict[str, Any]:
    global _HW_CACHE
    if _HW_CACHE is not None and not force_refresh:
        return _HW_CACHE

    ffmpeg_path = _find_binary("ffmpeg")
    ffprobe_path = _find_binary("ffprobe")
    gpu_name: Optional[str] = None
    vram_mb: Optional[int] = None
    nvenc_available = False
    cuda_available = False
    libass_available = False

    # Check NVIDIA GPU via nvidia-smi (also check System32/NVSMI when spawned with minimal PATH)
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi and sys.platform == "win32":
        for cand in (
            Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe",
            Path(r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"),
        ):
            if cand.exists():
                nvidia_smi = str(cand)
                break
    if nvidia_smi:
        try:
            res = subprocess.run(
                [nvidia_smi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip():
                line = res.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in line.split(",")]
                if parts:
                    gpu_name = parts[0]
                if len(parts) > 1 and parts[1].isdigit():
                    vram_mb = int(parts[1])
        except Exception:
            pass

    # Check CUDA via ctranslate2 (used by faster-whisper)
    try:
        import ctranslate2  # type: ignore

        cuda_available = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        cuda_available = False

    # Check FFmpeg encoders & filters
    if ffmpeg_path:
        try:
            enc = subprocess.run(
                [ffmpeg_path, "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if "h264_nvenc" in enc.stdout and (gpu_name or cuda_available):
                nvenc_available = True
        except Exception:
            pass
        try:
            flt = subprocess.run(
                [ffmpeg_path, "-hide_banner", "-filters"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if " ass " in flt.stdout or "subtitles" in flt.stdout:
                libass_available = True
        except Exception:
            pass

    _HW_CACHE = {
        "ffmpeg_path": ffmpeg_path,
        "ffprobe_path": ffprobe_path,
        "ffmpeg_ready": bool(ffmpeg_path and ffprobe_path),
        "libass_available": libass_available,
        "gpu_name": gpu_name,
        "vram_mb": vram_mb,
        "cuda_available": cuda_available,
        "nvenc_available": nvenc_available,
    }
    return _HW_CACHE
