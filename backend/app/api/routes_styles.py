from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.config import DATA_DIR, load_settings
from app.services.style_reference import (
    analyze_reference_videos,
    delete_style_blueprint,
    download_reference_url,
    list_style_blueprints,
)

router = APIRouter(tags=["styles"])

ALLOWED_REF_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


class StyleUrlsRequest(BaseModel):
    name: str = "Standar TikTok Saya"
    urls: list[str] = Field(default_factory=list)


@router.get("/api/styles")
def api_list_styles():
    return {"styles": [s.model_dump(mode="json") for s in list_style_blueprints()]}


@router.post("/api/styles/analyze")
async def api_analyze_style_reference(
    name: str = Form(default="Standar TikTok Saya"),
    files: list[UploadFile] = File(...),
):
    settings = load_settings()
    if not settings.gemini_api_key.strip():
        raise HTTPException(
            status_code=400,
            detail="Gemini API Key belum diatur. Isi Gemini API Key di Pengaturan AI agar AI bisa menonton video referensi TikTok.",
        )
    if not files:
        raise HTTPException(status_code=400, detail="Upload minimal 1 video contoh klip TikTok/Shorts.")
    if len(files) > 3:
        raise HTTPException(status_code=400, detail="Maksimal 3 video referensi sekaligus agar analisis cepat & fokus.")

    tmp_dir = DATA_DIR / "style_refs_work" / f"up_{uuid.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    saved_paths: list[Path] = []
    filenames: list[str] = []

    try:
        for idx, up in enumerate(files):
            orig = up.filename or f"ref_{idx + 1}.mp4"
            ext = Path(orig).suffix.lower() or ".mp4"
            if ext not in ALLOWED_REF_EXTS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Format '{ext}' tidak didukung. Gunakan MP4, MOV, MKV, atau WEBM.",
                )
            dst = tmp_dir / f"src_{idx + 1}{ext}"
            with dst.open("wb") as f_out:
                while True:
                    chunk = await up.read(1024 * 1024)
                    if not chunk:
                        break
                    f_out.write(chunk)
            saved_paths.append(dst)
            filenames.append(orig)

        blueprint = analyze_reference_videos(
            video_paths=saved_paths,
            source_filenames=filenames,
            name=name,
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model,
        )
        return {"ok": True, "style": blueprint.model_dump(mode="json")}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal mempelajari standar referensi: {exc}") from exc
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@router.post("/api/styles/analyze-urls")
def api_analyze_style_urls(req: StyleUrlsRequest):
    """Download 1-3 TikTok / YouTube Shorts / Reels links via yt-dlp and extract a StyleBlueprint via Gemini."""
    settings = load_settings()
    if not settings.gemini_api_key.strip():
        raise HTTPException(
            status_code=400,
            detail="Gemini API Key belum diatur. Isi Gemini API Key di Pengaturan AI agar AI bisa menonton video referensi.",
        )

    cleaned_urls = [u.strip() for u in req.urls if u and u.strip()]
    if not cleaned_urls:
        raise HTTPException(status_code=400, detail="Masukkan minimal 1 link TikTok / YouTube Shorts / Reels.")
    if len(cleaned_urls) > 3:
        raise HTTPException(status_code=400, detail="Maksimal 3 link referensi sekaligus agar analisis cepat & fokus.")

    tmp_dir = DATA_DIR / "style_refs_work" / f"url_{uuid.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    saved_paths: list[Path] = []
    source_labels: list[str] = []

    try:
        for idx, url in enumerate(cleaned_urls):
            dl_path, label = download_reference_url(url, tmp_dir, idx)
            saved_paths.append(dl_path)
            source_labels.append(label)

        blueprint = analyze_reference_videos(
            video_paths=saved_paths,
            source_filenames=source_labels,
            name=req.name,
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model,
        )
        return {"ok": True, "style": blueprint.model_dump(mode="json")}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@router.delete("/api/styles/{style_id}")
def api_delete_style(style_id: str):
    ok = delete_style_blueprint(style_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Preset standar tidak ditemukan.")
    return {"ok": True}
