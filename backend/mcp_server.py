from __future__ import annotations

import contextlib
import json
import logging
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Literal, Optional

# Ensure backend/ is importable regardless of working directory
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Keep stdout 100% clean for MCP JSON-RPC stdio frames
logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import httpx
from mcp.server.mcpserver import MCPServer

from app.config import (
    DATA_DIR,
    EXPORTS_DIR,
    PROJECT_ROOT,
    detect_hardware,
    load_settings,
    save_settings,
)
from app.models.schemas import (
    AnalysisConfig,
    ClipCandidate,
    ClipSegment,
    LayoutConfig,
    ProjectRecord,
    RectNorm,
    SubtitleStyle,
)
from app.services.ai_curator import (
    build_stitched_words,
    curate_clips,
    extract_words_for_range,
    list_ollama_models,
)
from app.services.media_ingest import (
    download_youtube_video,
    extract_preview_frame,
    probe_video,
    probe_youtube_url,
)
from app.services.signal_analyzer import analyze_signals
from app.services.store import (
    delete_project as store_delete_project,
    get_project,
    list_projects as store_list_projects,
    now_iso,
    project_dir,
    save_project,
)
from app.services.subtitle_engine import sync_edited_text_to_words
from app.services.transcriber import transcribe_video
from app.services.video_renderer import render_clip

mcp = MCPServer(
    "autoclipping",
    title="AutoClipping — AI Gaming Auto-Clipper",
    version="1.0.0",
    log_level="WARNING",
    instructions=(
        "AutoClipping MCP Server: kontrol penuh aplikasi AI Gaming Auto-Clipper di D:\\AutoClipping. "
        "Bisa impor video lokal/YouTube, atur layout split-screen Facecam atas + Gameplay bawah, "
        "kustom subtitle pop-up CapCut, analisis momen gaming hybrid (Whisper CUDA + lonjakan audio + "
        "killfeed + Local Ollama / Gemini API), edit klip, render MP4 1080x1920 via NVENC, dan nyalakan Web Studio."
    ),
)

FACECAM_PRESETS: dict[str, dict[str, float]] = {
    "bottom_left": {"x": 0.015, "y": 0.62, "w": 0.25, "h": 0.35},
    "bottom_right": {"x": 0.735, "y": 0.62, "w": 0.25, "h": 0.35},
    "top_left": {"x": 0.015, "y": 0.04, "w": 0.25, "h": 0.35},
    "top_right": {"x": 0.735, "y": 0.04, "w": 0.25, "h": 0.35},
}

SUBTITLE_PRESETS: dict[str, dict[str, Any]] = {
    "tiktok_pop": {
        "primary_color": "#FFFFFF",
        "highlight_color": "#FFE600",
        "outline_color": "#000000",
        "outline_width": 6,
        "uppercase": True,
        "pop_animation": True,
        "font_size": 64,
    },
    "neon_gaming": {
        "primary_color": "#FFFFFF",
        "highlight_color": "#22FF88",
        "outline_color": "#000000",
        "outline_width": 7,
        "uppercase": True,
        "pop_animation": True,
        "font_size": 66,
    },
    "classic_bold": {
        "primary_color": "#FFFFFF",
        "highlight_color": "#38BDF8",
        "outline_color": "#000000",
        "outline_width": 6,
        "uppercase": True,
        "pop_animation": False,
        "font_size": 58,
    },
    "minimal": {
        "primary_color": "#F8FAFC",
        "highlight_color": "#F8FAFC",
        "outline_color": "#000000",
        "outline_width": 3,
        "uppercase": False,
        "pop_animation": False,
        "font_size": 52,
    },
}


def _web_studio_alive(port: int = 8000) -> bool:
    try:
        with httpx.Client(timeout=1.5) as client:
            r = client.get(f"http://127.0.0.1:{port}/api/system/status")
            return r.status_code == 200
    except Exception:
        return False


def _create_project_record(
    video_path: Path,
    name: str,
    source_type: Literal["local_upload", "local_path", "youtube"],
    source_url: Optional[str] = None,
    project_id: Optional[str] = None,
) -> ProjectRecord:
    pid = project_id or uuid.uuid4().hex[:10]
    pdir = project_dir(pid)
    vinfo = probe_video(video_path)
    preview_ts = min(max(0.0, vinfo.duration * 0.15), max(0.0, vinfo.duration - 0.5))
    extract_preview_frame(video_path, pdir / "preview.jpg", timestamp_sec=preview_ts)

    settings = load_settings()
    ts_now = now_iso()
    project = ProjectRecord(
        id=pid,
        name=name.strip() or video_path.stem,
        source_type=source_type,
        source_url=source_url,
        created_at=ts_now,
        updated_at=ts_now,
        video=vinfo,
        preview_image_url=f"/media/projects/{pid}/preview.jpg?t=0",
        preview_timestamp=round(preview_ts, 2),
        layout=LayoutConfig(watermark_text=settings.watermark_default),
        subtitle=SubtitleStyle(),
    )
    return save_project(project)


def _summarize_project(p: ProjectRecord) -> dict[str, Any]:
    exp_dir = (project_dir(p.id) / "exports").resolve()
    rendered = [c for c in p.clips if c.render_status == "done" and c.rendered_filename]
    return {
        "id": p.id,
        "name": p.name,
        "source_type": p.source_type,
        "source_url": p.source_url,
        "updated_at": p.updated_at,
        "video": {
            "path": p.video.path,
            "resolution": f"{p.video.width}x{p.video.height}",
            "duration_sec": p.video.duration,
            "fps": p.video.fps,
            "has_audio": p.video.has_audio,
        },
        "transcript_segments": len(p.transcript),
        "clips_count": len(p.clips),
        "rendered_count": len(rendered),
        "exports_dir": str(exp_dir),
    }


def _summarize_clip(p_id: str, c: ClipCandidate) -> dict[str, Any]:
    exp_path = (
        str((project_dir(p_id) / "exports" / c.rendered_filename).resolve())
        if c.rendered_filename
        else None
    )
    if c.segments:
        _, _, total_dur = build_stitched_words(c.segments, c.transition, c.transition_duration)
    else:
        total_dur = round(max(0.0, c.end - c.start), 2)
    return {
        "id": c.id,
        "title": c.title,
        "hook": c.hook,
        "reason": c.reason,
        "score": c.score,
        "tags": c.tags,
        "start": c.start,
        "end": c.end,
        "duration_sec": total_dur,
        "segments_count": len(c.segments) if c.segments else 1,
        "transition": c.transition,
        "segments": [
            {
                "id": s.id,
                "role": s.role,
                "label": s.label,
                "start": s.start,
                "end": s.end,
                "duration_sec": round(max(0.0, s.end - s.start), 2),
                "subtitle_text": s.subtitle_text,
            }
            for s in c.segments
        ],
        "audio_hype": c.audio_hype,
        "visual_activity": c.visual_activity,
        "subtitle_text": c.subtitle_text,
        "render_status": c.render_status,
        "rendered_file": exp_path,
        "render_error": c.render_error,
    }


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def get_system_status() -> dict[str, Any]:
    """Check AutoClipping hardware (GPU, CUDA, NVENC, FFmpeg), Ollama models, Gemini readiness, and Web Studio status."""
    with contextlib.redirect_stdout(sys.stderr):
        hw = detect_hardware()
        settings = load_settings()
        ollama = list_ollama_models(settings.ollama_url)
        projects = store_list_projects()

    return {
        "app_name": "AutoClipping",
        "project_root": str(PROJECT_ROOT),
        "data_dir": str(DATA_DIR),
        "web_studio_running": _web_studio_alive(8000),
        "web_studio_url": "http://127.0.0.1:8000",
        "projects_count": len(projects),
        "hardware": hw,
        "ollama": ollama,
        "settings": {
            "gemini_api_key_set": bool(settings.gemini_api_key.strip()),
            "gemini_model": settings.gemini_model,
            "ollama_url": settings.ollama_url,
            "ollama_model": settings.ollama_model,
            "whisper_model": settings.whisper_model,
            "preferred_encoder": settings.preferred_encoder,
            "output_fps": settings.output_fps,
            "watermark_default": settings.watermark_default,
        },
    }


@mcp.tool()
def list_projects() -> dict[str, Any]:
    """List all AutoClipping video projects with duration, clip count, and export directory."""
    items = [_summarize_project(p) for p in store_list_projects()]
    return {"count": len(items), "projects": items}


@mcp.tool()
def get_project_details(project_id: str) -> dict[str, Any]:
    """Get full details of an AutoClipping project including layout, subtitle style, and all clips."""
    proj = get_project(project_id)
    if not proj:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")

    return {
        **_summarize_project(proj),
        "preview_image_path": str((project_dir(proj.id) / "preview.jpg").resolve()),
        "layout": proj.layout.model_dump(),
        "subtitle": proj.subtitle.model_dump(),
        "transcript_language": proj.transcript_language,
        "clips": [_summarize_clip(proj.id, c) for c in proj.clips],
    }


@mcp.tool()
def import_local_video(file_path: str, name: str = "") -> dict[str, Any]:
    """Import a local gaming video file (MP4, MKV, MOV, WEBM, AVI, TS) directly without copying."""
    raw = file_path.strip().strip('"').strip("'")
    p = Path(raw)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"File video tidak ditemukan: {raw}")

    with contextlib.redirect_stdout(sys.stderr):
        proj = _create_project_record(p, name=name or p.stem, source_type="local_path")

    return {
        "ok": True,
        "project": _summarize_project(proj),
        "preview_image_path": str((project_dir(proj.id) / "preview.jpg").resolve()),
    }


@mcp.tool()
def probe_youtube_video(url: str) -> dict[str, Any]:
    """Inspect metadata (title, channel, duration, live replay status) of a YouTube video or livestream replay."""
    with contextlib.redirect_stdout(sys.stderr):
        return probe_youtube_url(url.strip())


@mcp.tool()
def import_youtube_video(
    url: str,
    name: str = "",
    max_height: int = 1080,
    start_time: str = "",
    end_time: str = "",
) -> dict[str, Any]:
    """Download a YouTube video or live stream replay (full or time range HH:MM:SS) into a new AutoClipping project."""
    pid = uuid.uuid4().hex[:10]
    pdir = project_dir(pid)
    with contextlib.redirect_stdout(sys.stderr):
        video_path, meta = download_youtube_video(
            url=url.strip(),
            output_dir=pdir / "source",
            max_height=max_height,
            start_time=start_time.strip() or None,
            end_time=end_time.strip() or None,
        )
        proj = _create_project_record(
            video_path=video_path,
            name=name.strip() or meta.get("title") or "YouTube Replay",
            source_type="youtube",
            source_url=meta.get("webpage_url") or url.strip(),
            project_id=pid,
        )
    return {"ok": True, "project": _summarize_project(proj)}


@mcp.tool()
def configure_layout(
    project_id: str,
    mode: Literal["split", "blur", "full"] = "split",
    split_ratio: float = 0.35,
    facecam_preset: str = "",
    facecam_box: Optional[dict[str, float]] = None,
    gameplay_box: Optional[dict[str, float]] = None,
    divider_enabled: bool = True,
    divider_color: str = "#22d3ee",
    divider_thickness: int = 4,
    watermark_text: Optional[str] = None,
    watermark_position: Literal["top_left", "top_right", "bottom_center"] = "top_right",
) -> dict[str, Any]:
    """Configure 9:16 vertical layout (Split Screen facecam top + gameplay bottom, blur, or full crop).

    facecam_preset accepts: 'bottom_left', 'bottom_right', 'top_left', 'top_right'.
    facecam_box / gameplay_box accept normalized dicts: {'x': 0..1, 'y': 0..1, 'w': 0..1, 'h': 0..1}.
    """
    proj = get_project(project_id)
    if not proj:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")

    cur = proj.layout
    fc = cur.facecam_box
    if facecam_preset and facecam_preset in FACECAM_PRESETS:
        fc = RectNorm(**FACECAM_PRESETS[facecam_preset])
    if facecam_box:
        fc = RectNorm(**facecam_box)

    gp = RectNorm(**gameplay_box) if gameplay_box else cur.gameplay_box

    proj.layout = LayoutConfig(
        mode=mode,
        split_ratio=split_ratio,
        facecam_box=fc,
        gameplay_box=gp,
        divider_enabled=divider_enabled,
        divider_color=divider_color,
        divider_thickness=divider_thickness,
        watermark_text=cur.watermark_text if watermark_text is None else watermark_text,
        watermark_position=watermark_position,
    )
    save_project(proj)
    return {"ok": True, "project_id": project_id, "layout": proj.layout.model_dump()}


@mcp.tool()
def configure_subtitle(
    project_id: str,
    enabled: bool = True,
    preset: Literal["tiktok_pop", "neon_gaming", "classic_bold", "minimal"] = "tiktok_pop",
    position_y: float = 0.37,
    font_size: Optional[int] = None,
    words_per_line: int = 3,
    primary_color: Optional[str] = None,
    highlight_color: Optional[str] = None,
    uppercase: Optional[bool] = None,
    pop_animation: Optional[bool] = None,
) -> dict[str, Any]:
    """Configure automatic word-by-word pop-up subtitles (CapCut/TikTok style) for a project."""
    proj = get_project(project_id)
    if not proj:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")

    base = dict(SUBTITLE_PRESETS.get(preset, SUBTITLE_PRESETS["tiktok_pop"]))
    if font_size is not None:
        base["font_size"] = font_size
    if primary_color is not None:
        base["primary_color"] = primary_color
    if highlight_color is not None:
        base["highlight_color"] = highlight_color
    if uppercase is not None:
        base["uppercase"] = uppercase
    if pop_animation is not None:
        base["pop_animation"] = pop_animation

    proj.subtitle = SubtitleStyle(
        enabled=enabled,
        preset=preset,
        position_y=position_y,
        words_per_line=words_per_line,
        **base,
    )
    save_project(proj)
    return {"ok": True, "project_id": project_id, "subtitle": proj.subtitle.model_dump()}


@mcp.tool()
def analyze_and_find_clips(
    project_id: str,
    ai_provider: Literal["local", "gemini"] = "local",
    model_name: str = "",
    prompt: str = "Cari momen clutch 1vX, ace, headshot flick, reaksi heboh, rage, atau momen lucu saat main game",
    game: Literal["valorant", "cs2", "apex", "general"] = "valorant",
    clip_count: int = 5,
    clips_per_video: int = 1,
    compilation_structure: Literal["hook_then_highlights", "highlights_only", "funny_compilation"] = "hook_then_highlights",
    hook_max_duration: int = 10,
    transition: Literal["cut", "fade", "flash", "slide"] = "cut",
    min_duration: int = 15,
    max_duration: int = 55,
    language: Literal["auto", "id", "en"] = "auto",
    whisper_model: Literal["base", "small", "medium", "large-v3-turbo"] = "small",
    use_audio_hype: bool = True,
    use_visual_analysis: bool = True,
    force_retranscribe: bool = False,
) -> dict[str, Any]:
    """Run the Hybrid Gaming AI pipeline (Whisper CUDA + Audio/Killfeed + Ollama/Gemini).

    Set clips_per_video > 1 (e.g. 3 or 4) to create viral multi-clip compilations in 1 video
    where clip #1 is an opening funny/hype Hook and clips #2..N are clutch/multi-kill/flick Highlights.
    """
    proj = get_project(project_id)
    if not proj:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")

    settings = load_settings()
    if ai_provider == "gemini" and not settings.gemini_api_key.strip():
        raise ValueError(
            "Gemini API Key belum diatur. Atur di Pengaturan AI Web Studio (http://127.0.0.1:8000) "
            "atau panggil configure_ai_settings terlebih dahulu."
        )

    effective_model = model_name.strip() or (
        settings.gemini_model if ai_provider == "gemini" else settings.ollama_model
    )
    cfg = AnalysisConfig(
        ai_provider=ai_provider,
        model_name=effective_model,
        prompt=prompt,
        game=game,
        clip_count=clip_count,
        clips_per_video=clips_per_video,
        compilation_structure=compilation_structure,
        hook_max_duration=hook_max_duration,
        transition=transition,
        min_duration=min_duration,
        max_duration=max_duration,
        language=language,
        whisper_model=whisper_model,
        use_audio_hype=use_audio_hype,
        use_visual_analysis=use_visual_analysis,
        force_retranscribe=force_retranscribe,
    )

    pdir = project_dir(project_id)
    work_dir = pdir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    vpath = Path(proj.video.path)

    whisper_device = "cached"
    with contextlib.redirect_stdout(sys.stderr):
        need_transcribe = (
            cfg.force_retranscribe
            or len(proj.transcript) == 0
            or (
                proj.last_analysis_config is not None
                and proj.last_analysis_config.whisper_model != cfg.whisper_model
            )
        )
        if proj.video.has_audio and need_transcribe:
            segments, lang, dev = transcribe_video(
                video_path=vpath,
                work_dir=work_dir,
                duration=proj.video.duration,
                model_size=cfg.whisper_model,
                language=cfg.language,
            )
            proj.transcript = segments
            proj.transcript_language = lang
            whisper_device = dev
            save_project(proj)

        if (proj.signals is None or cfg.force_retranscribe) and (
            cfg.use_audio_hype or cfg.use_visual_analysis
        ):
            proj.signals = analyze_signals(
                video_path=vpath,
                duration=proj.video.duration,
                use_audio=cfg.use_audio_hype and proj.video.has_audio,
                use_visual=cfg.use_visual_analysis,
            )
            save_project(proj)

        clips, ai_label = curate_clips(
            video_path=vpath,
            work_dir=work_dir,
            duration=proj.video.duration,
            transcript=proj.transcript,
            signals=proj.signals,
            config=cfg,
            gemini_api_key=settings.gemini_api_key,
            ollama_url=settings.ollama_url,
        )

    proj.clips = clips
    proj.last_analysis_config = cfg
    save_project(proj)

    return {
        "ok": True,
        "project_id": project_id,
        "ai_engine": ai_label,
        "whisper_device": whisper_device,
        "transcript_segments": len(proj.transcript),
        "clips_count": len(clips),
        "clips": [_summarize_clip(project_id, c) for c in clips],
    }


@mcp.tool()
def edit_clip(
    project_id: str,
    clip_id: str,
    title: Optional[str] = None,
    hook: Optional[str] = None,
    start: Optional[float] = None,
    end: Optional[float] = None,
    subtitle_text: Optional[str] = None,
) -> dict[str, Any]:
    """Edit a clip's title, start/end timestamps (seconds), or subtitle text before rendering."""
    proj = get_project(project_id)
    if not proj:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")

    target = next((c for c in proj.clips if c.id == clip_id), None)
    if not target:
        raise ValueError(f"Klip '{clip_id}' tidak ditemukan di project '{project_id}'.")

    time_changed = False
    if title is not None and title.strip():
        target.title = title.strip()
    if hook is not None:
        target.hook = hook.strip()
    if start is not None:
        target.start = round(max(0.0, min(proj.video.duration - 1.0, start)), 2)
        time_changed = True
    if end is not None:
        target.end = round(max(target.start + 1.0, min(proj.video.duration, end)), 2)
        time_changed = True

    if time_changed and proj.transcript and subtitle_text is None:
        words, sub_text = extract_words_for_range(proj.transcript, target.start, target.end)
        target.subtitle_words = words
        target.subtitle_text = sub_text
    elif subtitle_text is not None:
        target.subtitle_text = subtitle_text.strip()
        target.subtitle_words = sync_edited_text_to_words(
            target.subtitle_text,
            target.subtitle_words,
            max(1.0, target.end - target.start),
        )

    save_project(proj)
    return {"ok": True, "clip": _summarize_clip(project_id, target)}


@mcp.tool()
def add_manual_clip(
    project_id: str,
    start: float,
    end: float,
    title: str = "",
    subtitle_text: str = "",
) -> dict[str, Any]:
    """Manually add a clip segment (start/end in seconds) to a project."""
    proj = get_project(project_id)
    if not proj:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")

    s = round(max(0.0, min(proj.video.duration - 1.0, start)), 2)
    e = round(max(s + 1.0, min(proj.video.duration, end)), 2)

    if subtitle_text.strip():
        words = sync_edited_text_to_words(subtitle_text.strip(), [], max(1.0, e - s))
        sub_txt = subtitle_text.strip()
    elif proj.transcript:
        words, sub_txt = extract_words_for_range(proj.transcript, s, e)
    else:
        words, sub_txt = [], ""

    clip = ClipCandidate(
        id=uuid.uuid4().hex[:10],
        title=title.strip() or f"Klip Manual #{len(proj.clips) + 1}",
        hook="KLIP MANUAL",
        reason="Ditambahkan via MCP.",
        score=90,
        tags=["gaming", "autoclipping", "shorts"],
        start=s,
        end=e,
        subtitle_words=words,
        subtitle_text=sub_txt,
    )
    proj.clips.append(clip)
    save_project(proj)
    return {"ok": True, "clip": _summarize_clip(project_id, clip)}


@mcp.tool()
def create_compilation_video(
    project_id: str,
    segments: list[dict[str, Any]],
    title: str = "",
    transition: Literal["cut", "fade", "flash", "slide"] = "cut",
) -> dict[str, Any]:
    """Create a multi-clip compilation video in 1 output (e.g., 1 funny/hype Hook + 2-3 clutch Highlights).

    Each item in segments: {'start': float, 'end': float, 'role': 'hook'|'highlight'|'funny', 'label': str}.
    """
    proj = get_project(project_id)
    if not proj:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")
    if not segments:
        raise ValueError("Daftar segments tidak boleh kosong.")

    clean_segs: list[ClipSegment] = []
    for idx, item in enumerate(segments):
        s = round(max(0.0, min(proj.video.duration - 1.0, float(item["start"]))), 2)
        e = round(max(s + 1.0, min(proj.video.duration, float(item["end"]))), 2)
        role = str(item.get("role") or ("hook" if idx == 0 else "highlight"))
        if role not in ("hook", "highlight", "funny", "clip"):
            role = "highlight"
        sub_override = str(item.get("subtitle_text") or "").strip()
        if sub_override:
            words = sync_edited_text_to_words(sub_override, [], max(1.0, e - s))
            sub_txt = sub_override
        elif proj.transcript:
            words, sub_txt = extract_words_for_range(proj.transcript, s, e)
        else:
            words, sub_txt = [], ""
        clean_segs.append(
            ClipSegment(
                id=uuid.uuid4().hex[:8],
                role=role,  # type: ignore[arg-type]
                label=str(item.get("label") or ("HOOK LUCU/HEBOH" if role == "hook" else f"HIGHLIGHT #{idx}")),
                start=s,
                end=e,
                reason=str(item.get("reason") or ""),
                subtitle_words=words,
                subtitle_text=sub_txt,
            )
        )

    stitched_words, stitched_text, total_dur = build_stitched_words(clean_segs, transition=transition)
    clip = ClipCandidate(
        id=uuid.uuid4().hex[:10],
        title=title.strip() or f"Kompilasi {len(clean_segs)} Klip Gaming",
        hook="HOOK + HIGHLIGHTS!",
        reason=f"Kompilasi {len(clean_segs)} segmen ({transition}) • total {total_dur:.0f}d.",
        score=92,
        tags=["gaming", "kompilasi", "shorts", "tiktokgaming"],
        start=clean_segs[0].start,
        end=round(clean_segs[0].start + total_dur, 2),
        segments=clean_segs,
        transition=transition,
        transition_duration=0.25,
        subtitle_words=stitched_words,
        subtitle_text=stitched_text,
    )
    proj.clips.insert(0, clip)
    save_project(proj)
    return {"ok": True, "clip": _summarize_clip(project_id, clip)}


@mcp.tool()
def delete_clip(project_id: str, clip_id: str) -> dict[str, Any]:
    """Remove a clip candidate from a project."""
    proj = get_project(project_id)
    if not proj:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")
    before = len(proj.clips)
    proj.clips = [c for c in proj.clips if c.id != clip_id]
    if len(proj.clips) == before:
        raise ValueError(f"Klip '{clip_id}' tidak ditemukan.")
    save_project(proj)
    return {"ok": True, "remaining_clips": len(proj.clips)}


@mcp.tool()
def render_clips(
    project_id: str,
    clip_ids: Optional[list[str]] = None,
    encoder: Literal["auto", "h264_nvenc", "libx264"] = "auto",
    fps: int = 30,
) -> dict[str, Any]:
    """Render selected clip_ids (or ALL clips if omitted) to 1080x1920 MP4 via NVIDIA NVENC with subtitles."""
    proj = get_project(project_id)
    if not proj:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")

    targets = (
        [c for c in proj.clips if c.id in set(clip_ids)]
        if clip_ids
        else list(proj.clips)
    )
    if not targets:
        raise ValueError("Tidak ada klip untuk dirender. Jalankan analyze_and_find_clips atau add_manual_clip dulu.")

    settings = load_settings()
    eff_encoder = encoder if encoder != "auto" else settings.preferred_encoder
    eff_fps = fps or settings.output_fps

    pdir = project_dir(project_id)
    out_dir = pdir / "exports"
    work_dir = pdir / "work" / "render"

    results: list[dict[str, Any]] = []
    with contextlib.redirect_stdout(sys.stderr):
        for clip in targets:
            try:
                out_file, used_enc = render_clip(
                    video_info=proj.video,
                    clip=clip,
                    layout=proj.layout,
                    subtitle=proj.subtitle,
                    output_dir=out_dir,
                    work_dir=work_dir,
                    encoder=eff_encoder,
                    fps=eff_fps,
                )
                bust = uuid.uuid4().hex[:6]
                clip.rendered_filename = out_file.name
                clip.rendered_url = f"/media/projects/{project_id}/exports/{out_file.name}?v={bust}"
                clip.rendered_at = now_iso()
                clip.render_status = "done"
                clip.render_error = None
                results.append(
                    {
                        "clip_id": clip.id,
                        "title": clip.title,
                        "status": "done",
                        "encoder": used_enc,
                        "output_file": str(out_file.resolve()),
                        "size_bytes": out_file.stat().st_size,
                    }
                )
            except Exception as exc:
                clip.render_status = "error"
                clip.render_error = str(exc)
                results.append(
                    {
                        "clip_id": clip.id,
                        "title": clip.title,
                        "status": "error",
                        "error": str(exc),
                    }
                )
            save_project(proj)

    return {
        "ok": any(r["status"] == "done" for r in results),
        "project_id": project_id,
        "exports_dir": str(out_dir.resolve()),
        "rendered": results,
    }


@mcp.tool()
def configure_ai_settings(
    gemini_api_key: Optional[str] = None,
    gemini_model: Optional[str] = None,
    ollama_url: Optional[str] = None,
    ollama_model: Optional[str] = None,
    whisper_model: Optional[str] = None,
    preferred_encoder: Optional[Literal["auto", "h264_nvenc", "libx264"]] = None,
    output_fps: Optional[int] = None,
    watermark_default: Optional[str] = None,
) -> dict[str, Any]:
    """Update persistent AutoClipping AI, Whisper, encoder, and watermark settings."""
    cur = load_settings()
    data = cur.model_dump()
    updates = {
        "gemini_api_key": gemini_api_key,
        "gemini_model": gemini_model,
        "ollama_url": ollama_url,
        "ollama_model": ollama_model,
        "whisper_model": whisper_model,
        "preferred_encoder": preferred_encoder,
        "output_fps": output_fps,
        "watermark_default": watermark_default,
    }
    for k, v in updates.items():
        if v is not None:
            data[k] = v
    saved = save_settings(type(cur)(**data))
    return {
        "ok": True,
        "settings": {
            "gemini_api_key_set": bool(saved.gemini_api_key.strip()),
            "gemini_model": saved.gemini_model,
            "ollama_url": saved.ollama_url,
            "ollama_model": saved.ollama_model,
            "whisper_model": saved.whisper_model,
            "preferred_encoder": saved.preferred_encoder,
            "output_fps": saved.output_fps,
            "watermark_default": saved.watermark_default,
        },
    }


@mcp.tool()
def ensure_web_studio_running(port: int = 8000) -> dict[str, Any]:
    """Ensure the AutoClipping local Web Studio UI is running and return its URL."""
    url = f"http://127.0.0.1:{port}"
    if _web_studio_alive(port):
        return {"ok": True, "already_running": True, "url": url}

    py_exe = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
    if not py_exe.exists():
        py_exe = Path(sys.executable)

    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

    subprocess.Popen(
        [str(py_exe), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )

    for _ in range(16):
        time.sleep(0.5)
        if _web_studio_alive(port):
            return {"ok": True, "already_running": False, "url": url}

    return {"ok": False, "already_running": False, "url": url, "message": "Server sedang memulai, coba cek lagi dalam beberapa detik."}


@mcp.tool()
def delete_project(project_id: str) -> dict[str, Any]:
    """Delete an AutoClipping project and its generated work/export files."""
    ok = store_delete_project(project_id)
    if not ok:
        raise ValueError(f"Project '{project_id}' tidak ditemukan.")
    return {"ok": True, "deleted_project_id": project_id}


# ---------------------------------------------------------------------------
# MCP Resources
# ---------------------------------------------------------------------------


@mcp.resource("autoclipping://status", mime_type="application/json")
def resource_status() -> str:
    return json.dumps(get_system_status(), indent=2, ensure_ascii=False)


@mcp.resource("autoclipping://projects", mime_type="application/json")
def resource_projects() -> str:
    return json.dumps(list_projects(), indent=2, ensure_ascii=False)


@mcp.resource("autoclipping://projects/{project_id}", mime_type="application/json")
def resource_project_detail(project_id: str) -> str:
    return json.dumps(get_project_details(project_id), indent=2, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run(transport="stdio")
