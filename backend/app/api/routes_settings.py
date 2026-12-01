from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from app.config import (
    EXPORTS_DIR,
    detect_hardware,
    load_settings,
    save_settings,
)
from app.models.schemas import SettingsUpdateRequest
from app.services.ai_curator import (
    DEFAULT_GEMINI_MODEL,
    list_gemini_models,
    list_ollama_models,
    test_gemini_connection,
)
from app.services.store import project_dir

router = APIRouter(tags=["settings"])


def _mask_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "*" * len(k)
    return f"{k[:4]}{'*' * (len(k) - 8)}{k[-4:]}"


@router.get("/api/system/status")
def system_status():
    hw = detect_hardware()
    settings = load_settings()
    ollama = list_ollama_models(settings.ollama_url)
    return {
        "app_name": "AutoClipping",
        "hardware": hw,
        "ollama": ollama,
        "settings": {
            "gemini_api_key_set": bool(settings.gemini_api_key.strip()),
            "gemini_api_key_masked": _mask_key(settings.gemini_api_key),
            "gemini_model": settings.gemini_model,
            "ollama_url": settings.ollama_url,
            "ollama_model": settings.ollama_model,
            "whisper_model": settings.whisper_model,
            "preferred_encoder": settings.preferred_encoder,
            "output_fps": settings.output_fps,
            "watermark_default": settings.watermark_default,
        },
    }


@router.put("/api/settings")
def update_settings(req: SettingsUpdateRequest):
    cur = load_settings()
    data = cur.model_dump()
    patch = req.model_dump(exclude_none=True)
    # Only overwrite gemini_api_key if user sent a non-masked value
    if "gemini_api_key" in patch:
        val = patch["gemini_api_key"].strip()
        if val and "*" not in val:
            data["gemini_api_key"] = val
        elif val == "":
            data["gemini_api_key"] = ""
        patch.pop("gemini_api_key", None)
    data.update(patch)
    updated = save_settings(type(cur)(**data))
    return {
        "ok": True,
        "settings": {
            "gemini_api_key_set": bool(updated.gemini_api_key.strip()),
            "gemini_api_key_masked": _mask_key(updated.gemini_api_key),
            "gemini_model": updated.gemini_model,
            "ollama_url": updated.ollama_url,
            "ollama_model": updated.ollama_model,
            "whisper_model": updated.whisper_model,
            "preferred_encoder": updated.preferred_encoder,
            "output_fps": updated.output_fps,
            "watermark_default": updated.watermark_default,
        },
    }


@router.post("/api/settings/test-gemini")
def api_test_gemini(payload: dict):
    settings = load_settings()
    raw_key = str(payload.get("api_key") or "").strip()
    key = raw_key if (raw_key and "*" not in raw_key) else settings.gemini_api_key
    model = str(payload.get("model") or settings.gemini_model or DEFAULT_GEMINI_MODEL)
    return test_gemini_connection(key, model)


@router.post("/api/settings/gemini-models")
def api_gemini_models(payload: dict):
    settings = load_settings()
    raw_key = str(payload.get("api_key") or "").strip()
    key = raw_key if (raw_key and "*" not in raw_key) else settings.gemini_api_key
    if not key:
        return {"ok": False, "models": [], "message": "Masukkan Gemini API Key terlebih dahulu."}
    models = list_gemini_models(key)
    return {
        "ok": len(models) > 0,
        "models": models,
        "message": f"Ditemukan {len(models)} model Gemini aktif." if models else "Tidak ada model ditemukan (cek validitas API key).",
    }


@router.get("/api/settings/ollama-models")
def api_ollama_models(ollama_url: str = Query(default="")):
    settings = load_settings()
    url = ollama_url.strip() or settings.ollama_url
    return list_ollama_models(url)


@router.post("/api/system/open-folder")
def open_export_folder(project_id: str = Query(default="")):
    if project_id:
        target = project_dir(project_id) / "exports"
        target.mkdir(parents=True, exist_ok=True)
    else:
        target = EXPORTS_DIR
        target.mkdir(parents=True, exist_ok=True)

    resolved = Path(target).resolve()
    try:
        if sys.platform == "win32":
            # Launch explorer.exe directly so the window is reliably brought to the user's active desktop
            subprocess.Popen(["explorer.exe", str(resolved)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(resolved)])
        else:
            subprocess.Popen(["xdg-open", str(resolved)])
        return {"ok": True, "path": str(resolved)}
    except Exception as exc:
        try:
            os.startfile(str(resolved))  # type: ignore[attr-defined]
            return {"ok": True, "path": str(resolved)}
        except Exception as fallback_exc:
            raise HTTPException(status_code=500, detail=f"Gagal membuka folder: {fallback_exc}") from fallback_exc
