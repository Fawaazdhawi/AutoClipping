from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from app.config import UPLOADS_DIR, load_settings
from app.models.schemas import (
    BundleClipsRequest,
    ClipCandidate,
    ClipSegment,
    ClipUpdateRequest,
    LayoutConfig,
    LocalPathImportRequest,
    ProjectRecord,
    SubtitleStyle,
    YoutubeImportRequest,
    YoutubeProbeRequest,
)
from app.services.ai_curator import build_stitched_words, extract_words_for_range
from app.services.media_ingest import (
    download_youtube_video,
    extract_preview_frame,
    probe_video,
    probe_youtube_url,
)
from app.services.store import (
    create_job,
    delete_project,
    get_project,
    list_projects,
    now_iso,
    project_dir,
    save_project,
    update_job,
)
from app.services.subtitle_engine import sync_edited_text_to_words

router = APIRouter(tags=["projects"])

ALLOWED_VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".m4v", ".ts"}


def _create_project_from_video(
    video_path: Path,
    name: str,
    source_type: str,
    source_url: str | None = None,
    project_id: str | None = None,
) -> ProjectRecord:
    pid = project_id or uuid.uuid4().hex[:10]
    pdir = project_dir(pid)
    vinfo = probe_video(video_path)

    preview_ts = min(max(0.0, vinfo.duration * 0.15), max(0.0, vinfo.duration - 0.5))
    preview_path = pdir / "preview.jpg"
    extract_preview_frame(video_path, preview_path, timestamp_sec=preview_ts)

    settings = load_settings()
    layout = LayoutConfig(watermark_text=settings.watermark_default)

    ts_now = now_iso()
    project = ProjectRecord(
        id=pid,
        name=name.strip() or video_path.stem,
        source_type=source_type,  # type: ignore[arg-type]
        source_url=source_url,
        created_at=ts_now,
        updated_at=ts_now,
        video=vinfo,
        preview_image_url=f"/media/projects/{pid}/preview.jpg?t=0",
        preview_timestamp=round(preview_ts, 2),
        layout=layout,
        subtitle=SubtitleStyle(),
    )
    return save_project(project)


@router.get("/api/projects")
def api_list_projects():
    return {"projects": [p.model_dump() for p in list_projects()]}


@router.get("/api/projects/{project_id}")
def api_get_project(project_id: str):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")
    return proj.model_dump()


@router.delete("/api/projects/{project_id}")
def api_delete_project(project_id: str):
    ok = delete_project(project_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")
    return {"ok": True}


@router.post("/api/projects/browse-file")
def api_browse_local_file():
    """Open native Windows file dialog so user can pick huge local VOD files without copying."""
    try:
        from app.config import BACKEND_DIR

        res = subprocess.run(
            [sys.executable, "-m", "app.services.file_picker"],
            cwd=str(BACKEND_DIR),
            capture_output=True,
            text=True,
            timeout=180,
        )
        chosen = (res.stdout or "").strip()
        return {"path": chosen}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal membuka dialog file: {exc}") from exc


@router.post("/api/projects/local-path")
def api_import_local_path(req: LocalPathImportRequest):
    raw = req.file_path.strip().strip('"').strip("'")
    p = Path(raw)
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=400, detail=f"File tidak ditemukan: {raw}")
    if p.suffix.lower() not in ALLOWED_VIDEO_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Format '{p.suffix}' tidak didukung. Gunakan MP4, MKV, MOV, WEBM, AVI, atau TS.",
        )
    try:
        project = _create_project_from_video(
            video_path=p,
            name=req.name or p.stem,
            source_type="local_path",
        )
        return project.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/projects/upload")
def api_upload_video(
    file: UploadFile = File(...),
    name: str = Form(default=""),
):
    orig_name = file.filename or "video.mp4"
    ext = Path(orig_name).suffix.lower() or ".mp4"
    if ext not in ALLOWED_VIDEO_EXTS:
        raise HTTPException(status_code=400, detail=f"Format file '{ext}' tidak didukung.")

    pid = uuid.uuid4().hex[:10]
    save_path = UPLOADS_DIR / f"{pid}_{Path(orig_name).name}"
    try:
        with save_path.open("wb") as buf:
            shutil.copyfileobj(file.file, buf, length=1024 * 1024 * 4)
        project = _create_project_from_video(
            video_path=save_path,
            name=name.strip() or Path(orig_name).stem,
            source_type="local_upload",
            project_id=pid,
        )
        return project.model_dump()
    except Exception as exc:
        if save_path.exists():
            save_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        file.file.close()


@router.post("/api/projects/youtube/probe")
def api_youtube_probe(req: YoutubeProbeRequest):
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL YouTube tidak boleh kosong.")
    try:
        return probe_youtube_url(url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/projects/youtube/import")
def api_youtube_import(req: YoutubeImportRequest):
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL YouTube tidak boleh kosong.")

    pid = uuid.uuid4().hex[:10]
    job = create_job("youtube_download", project_id=pid, stage="Menyiapkan unduhan YouTube...")

    def worker() -> None:
        update_job(job.job_id, status="running", progress=3.0, stage="Menghubungi YouTube (yt-dlp)...")
        try:
            pdir = project_dir(pid)

            def on_prog(pct: float, msg: str) -> None:
                update_job(job.job_id, progress=pct, stage=msg, message=msg)

            video_path, meta = download_youtube_video(
                url=url,
                output_dir=pdir / "source",
                max_height=req.max_height,
                start_time=req.start_time,
                end_time=req.end_time,
                progress_cb=on_prog,
            )
            update_job(job.job_id, progress=96.0, stage="Membaca metadata & ekstrak frame preview...")
            project = _create_project_from_video(
                video_path=video_path,
                name=req.name or meta.get("title") or "YouTube Replay",
                source_type="youtube",
                source_url=meta.get("webpage_url") or url,
                project_id=pid,
            )
            update_job(
                job.job_id,
                status="completed",
                progress=100.0,
                stage="Video YouTube siap dianalisis!",
                message="Download selesai",
                log_line=f"Project '{project.name}' siap ({project.video.duration}s).",
                result={"project_id": project.id, "project": project.model_dump()},
            )
        except Exception as exc:
            update_job(
                job.job_id,
                status="failed",
                stage="Unduhan YouTube gagal",
                error=str(exc),
                log_line=f"ERROR: {exc}",
            )

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job.job_id, "project_id": pid}


@router.post("/api/projects/{project_id}/preview-frame")
def api_refresh_preview_frame(project_id: str, timestamp: float = Query(default=0.0, ge=0.0)):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")

    ts = max(0.0, min(max(0.0, proj.video.duration - 0.1), timestamp))
    pdir = project_dir(project_id)
    out_img = pdir / "preview.jpg"
    try:
        extract_preview_frame(proj.video.path, out_img, timestamp_sec=ts)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    bust = uuid.uuid4().hex[:6]
    proj.preview_timestamp = round(ts, 2)
    proj.preview_image_url = f"/media/projects/{project_id}/preview.jpg?t={bust}"
    save_project(proj)
    return {"preview_image_url": proj.preview_image_url, "preview_timestamp": proj.preview_timestamp}


@router.put("/api/projects/{project_id}/layout")
def api_update_layout(project_id: str, layout: LayoutConfig):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")
    proj.layout = layout
    save_project(proj)
    return {"ok": True, "layout": proj.layout.model_dump()}


@router.put("/api/projects/{project_id}/subtitle")
def api_update_subtitle(project_id: str, subtitle: SubtitleStyle):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")
    proj.subtitle = subtitle
    save_project(proj)
    return {"ok": True, "subtitle": proj.subtitle.model_dump()}


@router.put("/api/projects/{project_id}/clips/{clip_id}")
def api_update_clip(project_id: str, clip_id: str, req: ClipUpdateRequest):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")

    target = next((c for c in proj.clips if c.id == clip_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Klip tidak ditemukan.")

    time_changed = False
    if req.title is not None:
        target.title = req.title.strip() or target.title
    if req.hook is not None:
        target.hook = req.hook.strip()
    if req.transition is not None:
        target.transition = req.transition
    if req.transition_duration is not None:
        target.transition_duration = req.transition_duration

    if req.segments is not None:
        prev_map = {s.id: s for s in target.segments}
        clean_segs: list[ClipSegment] = []
        for idx, seg in enumerate(req.segments):
            s_val = round(max(0.0, min(proj.video.duration - 1.0, seg.start)), 2)
            e_val = round(max(s_val + 1.0, min(proj.video.duration, seg.end)), 2)
            prev = prev_map.get(seg.id)
            seg_time_changed = (prev is None) or (abs(prev.start - s_val) > 0.01) or (abs(prev.end - e_val) > 0.01)
            seg_text_changed = (prev is not None) and (seg.subtitle_text.strip() != prev.subtitle_text.strip())

            # Use server's existing word timing anchors when user edits text so consecutive edits never drift
            base_words = list(prev.subtitle_words) if (prev and prev.subtitle_words) else list(seg.subtitle_words)
            words = list(base_words)
            sub_txt = seg.subtitle_text.strip()

            if seg_time_changed and not seg_text_changed and proj.transcript and (prev is not None or not sub_txt):
                words, sub_txt = extract_words_for_range(proj.transcript, s_val, e_val)
            elif seg_text_changed or (sub_txt and not words):
                words = sync_edited_text_to_words(sub_txt, base_words, max(1.0, e_val - s_val))
            elif not sub_txt:
                words = []

            clean_segs.append(
                ClipSegment(
                    id=seg.id or uuid.uuid4().hex[:8],
                    role=seg.role,
                    label=seg.label or ("HOOK LUCU/HEBOH" if seg.role == "hook" else f"HIGHLIGHT #{idx + 1}"),
                    start=s_val,
                    end=e_val,
                    reason=seg.reason,
                    subtitle_words=words,
                    subtitle_text=sub_txt,
                )
            )
        target.segments = clean_segs
        if clean_segs:
            stitched_words, stitched_text, total_dur = build_stitched_words(
                clean_segs, transition=target.transition, transition_duration=target.transition_duration
            )
            target.start = clean_segs[0].start
            target.end = round(clean_segs[0].start + total_dur, 2)
            target.subtitle_words = stitched_words
            target.subtitle_text = stitched_text
    else:
        if req.start is not None:
            target.start = round(max(0.0, min(proj.video.duration - 1.0, req.start)), 2)
            time_changed = True
        if req.end is not None:
            target.end = round(max(target.start + 1.0, min(proj.video.duration, req.end)), 2)
            time_changed = True

        if time_changed and proj.transcript and req.subtitle_text is None and req.subtitle_words is None:
            words, sub_text = extract_words_for_range(proj.transcript, target.start, target.end)
            target.subtitle_words = words
            target.subtitle_text = sub_text
        elif req.subtitle_words is not None:
            target.subtitle_words = req.subtitle_words
            target.subtitle_text = " ".join(w.word for w in req.subtitle_words).strip()
        elif req.subtitle_text is not None:
            target.subtitle_text = req.subtitle_text.strip()
            target.subtitle_words = sync_edited_text_to_words(
                target.subtitle_text,
                target.subtitle_words,
                max(1.0, target.end - target.start),
            )

    save_project(proj)
    return {"ok": True, "clip": target.model_dump()}


@router.post("/api/projects/{project_id}/clips/{clip_id}/refine-subtitles")
def api_refine_clip_subtitles(project_id: str, clip_id: str):
    """Listen directly to this clip's audio via Gemini Native Audio to produce accurate bilingual
    (Bahasa Indonesia + English gaming callouts) subtitles synced tightly to the voice!
    """
    from app.config import load_settings
    from app.services.subtitle_refiner import refine_clip_subtitles_gemini

    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")

    target = next((c for c in proj.clips if c.id == clip_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Klip tidak ditemukan.")

    settings = load_settings()
    if not settings.gemini_api_key.strip():
        raise HTTPException(
            status_code=400,
            detail="Gemini API Key belum diatur di Pengaturan AI. Isi API Key Gemini agar AI bisa mendengarkan audio klip (Indo+EN).",
        )

    try:
        work_dir = project_dir(project_id) / "work"
        refine_clip_subtitles_gemini(
            video_path=proj.video.path,
            clip=target,
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model,
            work_dir=work_dir,
        )
        save_project(proj)
        return {"ok": True, "clip": target.model_dump()}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal merapikan subtitle via Gemini Audio: {exc}") from exc


@router.post("/api/projects/{project_id}/clips/bundle")
def api_bundle_clips(project_id: str, req: BundleClipsRequest):
    """Merge 2+ selected clips into one multi-clip compilation video (Hook + Highlights)."""
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")

    clip_map = {c.id: c for c in proj.clips}
    chosen = [clip_map[cid] for cid in req.clip_ids if cid in clip_map]
    if len(chosen) < 2:
        raise HTTPException(status_code=400, detail="Pilih minimal 2 klip untuk digabung menjadi 1 video kompilasi.")

    segs: list[ClipSegment] = []
    for idx, c in enumerate(chosen):
        if c.segments:
            for sub in c.segments:
                segs.append(sub.model_copy(update={"id": uuid.uuid4().hex[:8]}))
        else:
            role = "hook" if (idx == 0 and req.first_is_hook) else "highlight"
            segs.append(
                ClipSegment(
                    id=uuid.uuid4().hex[:8],
                    role=role,  # type: ignore[arg-type]
                    label="HOOK LUCU/HEBOH" if role == "hook" else f"HIGHLIGHT #{idx if req.first_is_hook else idx + 1}",
                    start=c.start,
                    end=c.end,
                    reason=c.reason or c.title,
                    subtitle_words=list(c.subtitle_words),
                    subtitle_text=c.subtitle_text,
                )
            )

    stitched_words, stitched_text, total_dur = build_stitched_words(
        segs, transition=req.transition, transition_duration=0.25
    )
    bundled = ClipCandidate(
        id=uuid.uuid4().hex[:10],
        title=req.title.strip() or f"Kompilasi {len(segs)} Klip ({chosen[0].title[:28]})",
        hook=chosen[0].hook or "HOOK + HIGHLIGHT!",
        reason=f"Gabungan {len(segs)} klip terpilih ({'Hook + Highlights' if req.first_is_hook else 'Highlights'}) • total {total_dur:.0f}d.",
        score=max(c.score for c in chosen),
        tags=list(dict.fromkeys([t for c in chosen for t in c.tags]))[:6] or ["gaming", "kompilasi", "shorts"],
        start=segs[0].start,
        end=round(segs[0].start + total_dur, 2),
        segments=segs,
        transition=req.transition,
        transition_duration=0.25,
        audio_hype=max(c.audio_hype for c in chosen),
        visual_activity=max(c.visual_activity for c in chosen),
        subtitle_words=stitched_words,
        subtitle_text=stitched_text,
    )
    proj.clips.insert(0, bundled)
    save_project(proj)
    return {"ok": True, "clip": bundled.model_dump()}


@router.post("/api/projects/{project_id}/clips/manual")
def api_add_manual_clip(project_id: str, payload: dict):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")

    s = float(payload.get("start", 0.0))
    e = float(payload.get("end", min(proj.video.duration, s + 25.0)))
    s = round(max(0.0, min(proj.video.duration - 1.0, s)), 2)
    e = round(max(s + 1.0, min(proj.video.duration, e)), 2)
    title = str(payload.get("title") or f"Klip Manual #{len(proj.clips) + 1}")

    words, sub_text = extract_words_for_range(proj.transcript, s, e) if proj.transcript else ([], "")
    clip = ClipCandidate(
        id=uuid.uuid4().hex[:10],
        title=title,
        hook="KLIP MANUAL",
        reason="Ditambahkan manual oleh user.",
        score=90,
        tags=["gaming", "manual", "shorts"],
        start=s,
        end=e,
        subtitle_words=words,
        subtitle_text=sub_text,
    )
    proj.clips.append(clip)
    save_project(proj)
    return {"ok": True, "clip": clip.model_dump()}


@router.delete("/api/projects/{project_id}/clips/{clip_id}")
def api_delete_clip(project_id: str, clip_id: str):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")
    before = len(proj.clips)
    proj.clips = [c for c in proj.clips if c.id != clip_id]
    if len(proj.clips) == before:
        raise HTTPException(status_code=404, detail="Klip tidak ditemukan.")
    save_project(proj)
    return {"ok": True}
