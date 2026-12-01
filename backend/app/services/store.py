from __future__ import annotations

import asyncio
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.config import PROJECTS_DIR
from app.models.schemas import JobState, ProjectRecord

_PROJECT_LOCK = threading.RLock()
_JOB_LOCK = threading.RLock()

_JOBS: dict[str, JobState] = {}
_SUBSCRIBERS: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]] = {}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def project_dir(project_id: str) -> Path:
    d = PROJECTS_DIR / project_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def project_file(project_id: str) -> Path:
    return project_dir(project_id) / "project.json"


def save_project(project: ProjectRecord) -> ProjectRecord:
    with _PROJECT_LOCK:
        project.updated_at = now_iso()
        pf = project_file(project.id)
        tmp = pf.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(project.model_dump(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(pf)
        return project


def get_project(project_id: str) -> Optional[ProjectRecord]:
    with _PROJECT_LOCK:
        pf = project_file(project_id)
        if not pf.exists():
            return None
        try:
            data = json.loads(pf.read_text(encoding="utf-8"))
            return ProjectRecord(**data)
        except Exception:
            return None


def list_projects() -> list[ProjectRecord]:
    with _PROJECT_LOCK:
        items: list[ProjectRecord] = []
        if not PROJECTS_DIR.exists():
            return items
        for child in PROJECTS_DIR.iterdir():
            if not child.is_dir():
                continue
            pf = child / "project.json"
            if pf.exists():
                try:
                    data = json.loads(pf.read_text(encoding="utf-8"))
                    items.append(ProjectRecord(**data))
                except Exception:
                    continue
        items.sort(key=lambda p: p.updated_at, reverse=True)
        return items


def delete_project(project_id: str) -> bool:
    import shutil

    with _PROJECT_LOCK:
        d = PROJECTS_DIR / project_id
        if not d.exists():
            return False
        shutil.rmtree(d, ignore_errors=True)
        return True


def create_job(kind: str, project_id: Optional[str] = None, stage: str = "Memulai...") -> JobState:
    job_id = uuid.uuid4().hex[:12]
    job = JobState(
        job_id=job_id,
        project_id=project_id,
        kind=kind,  # type: ignore[arg-type]
        status="queued",
        stage=stage,
        progress=0.0,
        message=stage,
        logs=[stage],
    )
    with _JOB_LOCK:
        _JOBS[job_id] = job
    return job


def get_job(job_id: str) -> Optional[JobState]:
    with _JOB_LOCK:
        job = _JOBS.get(job_id)
        return job.model_copy(deep=True) if job else None


def update_job(
    job_id: str,
    *,
    status: Optional[str] = None,
    stage: Optional[str] = None,
    progress: Optional[float] = None,
    message: Optional[str] = None,
    log_line: Optional[str] = None,
    project_id: Optional[str] = None,
    result: Optional[dict[str, Any]] = None,
    error: Optional[str] = None,
) -> Optional[JobState]:
    with _JOB_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return None
        if status is not None:
            job.status = status  # type: ignore[assignment]
        if stage is not None:
            job.stage = stage
        if progress is not None:
            job.progress = max(0.0, min(100.0, round(progress, 1)))
        if message is not None:
            job.message = message
        if project_id is not None:
            job.project_id = project_id
        if log_line:
            job.logs.append(log_line)
            if len(job.logs) > 80:
                job.logs = job.logs[-80:]
        if result is not None:
            job.result = result
        if error is not None:
            job.error = error

        payload = job.model_dump()
        subs = list(_SUBSCRIBERS.get(job_id, []))

    for loop, queue in subs:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, payload)
        except Exception:
            pass
    return job


def subscribe_job(job_id: str) -> tuple[asyncio.Queue[dict[str, Any]], callable]:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    entry = (loop, queue)
    with _JOB_LOCK:
        _SUBSCRIBERS.setdefault(job_id, []).append(entry)
        current = _JOBS.get(job_id)
        if current is not None:
            queue.put_nowait(current.model_dump())

    def unsubscribe() -> None:
        with _JOB_LOCK:
            lst = _SUBSCRIBERS.get(job_id)
            if lst and entry in lst:
                lst.remove(entry)
            if lst is not None and len(lst) == 0:
                _SUBSCRIBERS.pop(job_id, None)

    return queue, unsubscribe
