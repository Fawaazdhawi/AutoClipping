from __future__ import annotations

import threading
import uuid

from fastapi import APIRouter, HTTPException

from app.config import load_settings
from app.models.schemas import RenderRequest
from app.services.store import (
    create_job,
    get_project,
    now_iso,
    project_dir,
    save_project,
    update_job,
)
from app.services.video_renderer import render_clip

router = APIRouter(tags=["render"])


@router.post("/api/projects/{project_id}/render")
def api_render_clips(project_id: str, req: RenderRequest):
    proj = get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan.")

    if req.layout is not None:
        proj.layout = req.layout
    if req.subtitle is not None:
        proj.subtitle = req.subtitle
    save_project(proj)

    targets = (
        [c for c in proj.clips if c.id in set(req.clip_ids)]
        if req.clip_ids
        else list(proj.clips)
    )
    if not targets:
        raise HTTPException(status_code=400, detail="Tidak ada klip yang dipilih untuk dirender.")

    settings = load_settings()
    encoder = req.encoder if req.encoder != "auto" else settings.preferred_encoder
    fps = req.fps or settings.output_fps

    job = create_job("render", project_id=project_id, stage=f"Menyiapkan render {len(targets)} klip...")

    def worker() -> None:
        update_job(job.job_id, status="running", progress=1.0, stage="Memulai rendering klip 9:16...")
        pdir = project_dir(project_id)
        out_dir = pdir / "exports"
        work_dir = pdir / "work" / "render"
        total = len(targets)
        completed_ids: list[str] = []
        used_encoders: set[str] = set()

        try:
            for idx, clip_snap in enumerate(targets):
                current = get_project(project_id)
                if not current:
                    raise RuntimeError("Project tidak ditemukan saat rendering.")
                clip = next((c for c in current.clips if c.id == clip_snap.id), None)
                if not clip:
                    continue

                clip.render_status = "rendering"
                clip.render_error = None
                save_project(current)

                base_pct = (idx / total) * 100.0
                span_pct = 100.0 / total

                def on_prog(pct: float, msg: str) -> None:
                    overall = base_pct + (pct / 100.0) * span_pct
                    update_job(
                        job.job_id,
                        progress=overall,
                        stage=f"Render klip {idx + 1}/{total}: {clip.title[:35]}",
                        message=msg,
                    )

                update_job(
                    job.job_id,
                    progress=base_pct + 1.0,
                    stage=f"Render klip {idx + 1}/{total}",
                    log_line=f"[{idx + 1}/{total}] Merender '{clip.title}' ({clip.start:.1f}s - {clip.end:.1f}s)...",
                )

                try:
                    out_file, used_enc = render_clip(
                        video_info=current.video,
                        clip=clip,
                        layout=current.layout,
                        subtitle=current.subtitle,
                        output_dir=out_dir,
                        work_dir=work_dir,
                        encoder=encoder,
                        fps=fps,
                        progress_cb=on_prog,
                    )
                    used_encoders.add(used_enc)
                    bust = uuid.uuid4().hex[:6]
                    refreshed = get_project(project_id)
                    if refreshed:
                        c_ref = next((c for c in refreshed.clips if c.id == clip.id), None)
                        if c_ref:
                            c_ref.rendered_filename = out_file.name
                            c_ref.rendered_url = f"/media/projects/{project_id}/exports/{out_file.name}?v={bust}"
                            c_ref.rendered_at = now_iso()
                            c_ref.render_status = "done"
                            c_ref.render_error = None
                            save_project(refreshed)
                    completed_ids.append(clip.id)
                    update_job(
                        job.job_id,
                        log_line=f"[{idx + 1}/{total}] Selesai: {out_file.name} ({used_enc})",
                    )
                except Exception as clip_err:
                    refreshed = get_project(project_id)
                    if refreshed:
                        c_ref = next((c for c in refreshed.clips if c.id == clip.id), None)
                        if c_ref:
                            c_ref.render_status = "error"
                            c_ref.render_error = str(clip_err)
                            save_project(refreshed)
                    update_job(
                        job.job_id,
                        log_line=f"[{idx + 1}/{total}] GAGAL: {clip_err}",
                    )

            if not completed_ids:
                raise RuntimeError("Semua klip gagal dirender. Periksa log untuk detail error FFmpeg.")

            update_job(
                job.job_id,
                status="completed",
                progress=100.0,
                stage="Rendering selesai!",
                message=f"{len(completed_ids)}/{total} klip siap upload ({', '.join(sorted(used_encoders))})",
                log_line=f"Export selesai! {len(completed_ids)} klip tersimpan di {out_dir}.",
                result={
                    "project_id": project_id,
                    "rendered_clip_ids": completed_ids,
                    "output_dir": str(out_dir.resolve()),
                },
            )
        except Exception as exc:
            update_job(
                job.job_id,
                status="failed",
                stage="Rendering gagal",
                error=str(exc),
                log_line=f"ERROR: {exc}",
            )

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job.job_id}
