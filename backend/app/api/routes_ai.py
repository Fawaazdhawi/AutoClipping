from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.config import load_settings
from app.models.schemas import AnalysisConfig
from app.services.ai_curator import curate_clips
from app.services.signal_analyzer import CURRENT_SIGNAL_VERSION, analyze_signals
from app.services.style_reference import get_style_blueprint
from app.services.store import (
    create_job,
    get_job,
    get_project,
    project_dir,
    save_project,
    subscribe_job,
    update_job,
)
from app.services.transcriber import transcribe_video

router = APIRouter(tags=["ai"])


@router.post("/api/projects/{project_id}/analyze")
def api_analyze_project(project_id: str, config: AnalysisConfig):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")

    settings = load_settings()
    if config.ai_provider == "gemini" and not settings.gemini_api_key.strip():
        raise HTTPException(
            status_code=400,
            detail="Gemini API Key belum diatur. Buka Pengaturan AI di pojok kanan atas dan masukkan API Key Gemini kamu.",
        )

    job = create_job("analyze", project_id=project_id, stage="Menyiapkan pipeline analisis hybrid...")

    def worker() -> None:
        update_job(job.job_id, status="running", progress=2.0, stage="Memulai analisis video...")
        try:
            current = get_project(project_id)
            if not current:
                raise RuntimeError("Project tidak ditemukan.")

            pdir = project_dir(project_id)
            work_dir = pdir / "work"
            work_dir.mkdir(parents=True, exist_ok=True)
            vpath = Path(current.video.path)

            # Stage 1: Word-level transcription via faster-whisper (0% -> 45%)
            need_transcribe = (
                config.force_retranscribe
                or len(current.transcript) == 0
                or (
                    config.language != "auto"
                    and current.transcript_language is not None
                    and current.transcript_language != config.language
                )
                or (
                    current.last_analysis_config is not None
                    and current.last_analysis_config.whisper_model != config.whisper_model
                )
            )
            if current.video.has_audio and need_transcribe:
                def on_tr(pct: float, msg: str) -> None:
                    update_job(job.job_id, progress=2.0 + pct * 0.43, stage="Transkrip Whisper", message=msg)

                update_job(
                    job.job_id,
                    progress=4.0,
                    stage="Transkrip Whisper",
                    log_line=f"Menjalankan faster-whisper ({config.whisper_model}, bahasa={config.language})...",
                )
                segments, lang, dev = transcribe_video(
                    video_path=vpath,
                    work_dir=work_dir,
                    duration=current.video.duration,
                    model_size=config.whisper_model,
                    language=config.language,
                    progress_cb=on_tr,
                )
                current.transcript = segments
                current.transcript_language = lang
                save_project(current)
                update_job(
                    job.job_id,
                    progress=46.0,
                    log_line=f"Transkrip selesai di {dev.upper()}: {len(segments)} segmen (bahasa: {lang}).",
                )
            else:
                reason = "video tanpa audio" if not current.video.has_audio else f"memakai cache ({len(current.transcript)} segmen)"
                update_job(
                    job.job_id,
                    progress=46.0,
                    stage="Transkrip siap",
                    message=f"Lewati transkrip ulang ({reason})",
                    log_line=f"Transkrip: {reason}.",
                )

            # Stage 2: Audio hype & visual/killfeed signal analysis (46% -> 72%)
            need_signals = (
                current.signals is None
                or getattr(current.signals, "signal_version", 1) < CURRENT_SIGNAL_VERSION
                or config.force_retranscribe
            )
            if need_signals and (config.use_audio_hype or config.use_visual_analysis):
                def on_sig(pct: float, msg: str) -> None:
                    update_job(job.job_id, progress=46.0 + pct * 0.26, stage="Sinyal Audio & Visual", message=msg)

                update_job(
                    job.job_id,
                    progress=48.0,
                    stage="Sinyal Audio & Visual",
                    log_line="Menganalisis lonjakan audio hype & aktivitas visual/killfeed...",
                )
                signals = analyze_signals(
                    video_path=vpath,
                    duration=current.video.duration,
                    use_audio=config.use_audio_hype and current.video.has_audio,
                    use_visual=config.use_visual_analysis,
                    progress_cb=on_sig,
                )
                current.signals = signals
                save_project(current)
                update_job(job.job_id, progress=72.0, log_line="Timeline hype audio & visual berhasil dibuat.")
            else:
                update_job(job.job_id, progress=72.0, log_line="Memakai cache sinyal audio & visual.")

            # Stage 3: AI Curator (Local Ollama or Gemini API) (72% -> 98%)
            def on_ai(pct: float, msg: str) -> None:
                update_job(job.job_id, progress=72.0 + pct * 0.26, stage="Kurasi Momen AI", message=msg)

            effective_model = config.model_name.strip() or (
                settings.gemini_model if config.ai_provider == "gemini" else settings.ollama_model
            )
            effective_cfg = config.model_copy(update={"model_name": effective_model})

            update_job(
                job.job_id,
                progress=74.0,
                stage="Kurasi Momen AI",
                log_line=f"Mencari {effective_cfg.clip_count} klip terbaik via {effective_cfg.ai_provider.upper()} ({effective_model})...",
            )

            style_bp = get_style_blueprint(effective_cfg.style_reference_id)
            if style_bp:
                update_job(
                    job.job_id,
                    log_line=f"Menerapkan Standar Referensi TikTok: '{style_bp.name}' ({style_bp.target_clip_duration}).",
                )

            clips, ai_label = curate_clips(
                video_path=vpath,
                work_dir=work_dir,
                duration=current.video.duration,
                transcript=current.transcript,
                signals=current.signals,
                config=effective_cfg,
                gemini_api_key=settings.gemini_api_key,
                ollama_url=settings.ollama_url,
                progress_cb=on_ai,
                style_blueprint=style_bp,
                has_audio=current.video.has_audio,
            )

            current.clips = clips
            current.last_analysis_config = effective_cfg
            save_project(current)

            update_job(
                job.job_id,
                status="completed",
                progress=100.0,
                stage="Analisis selesai!",
                message=f"Ditemukan {len(clips)} klip gaming terbaik ({ai_label})",
                log_line=f"Selesai! {len(clips)} kandidat klip siap direview & dirender.",
                result={"project_id": current.id, "clips_count": len(clips), "ai_engine": ai_label},
            )
        except Exception as exc:
            update_job(
                job.job_id,
                status="failed",
                stage="Analisis gagal",
                error=str(exc),
                log_line=f"ERROR: {exc}",
            )

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job.job_id}


@router.get("/api/jobs/{job_id}")
def api_get_job(job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
    return job.model_dump()


@router.get("/api/jobs/{job_id}/stream")
async def api_stream_job(job_id: str):
    if not get_job(job_id):
        raise HTTPException(status_code=404, detail="Job tidak ditemukan.")

    queue, unsubscribe = subscribe_job(job_id)

    async def event_gen():
        try:
            while True:
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
                    if data.get("status") in ("completed", "failed"):
                        break
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    snap = get_job(job_id)
                    if not snap or snap.status in ("completed", "failed"):
                        if snap:
                            yield f"data: {json.dumps(snap.model_dump(), ensure_ascii=False)}\n\n"
                        break
        finally:
            unsubscribe()

    return StreamingResponse(event_gen(), media_type="text/event-stream")
