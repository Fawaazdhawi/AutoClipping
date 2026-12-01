from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class RectNorm(BaseModel):
    """Normalized rectangle in 0.0..1.0 source video coordinates."""

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(gt=0.01, le=1.0)
    h: float = Field(gt=0.01, le=1.0)


class LayoutConfig(BaseModel):
    mode: Literal["split", "blur", "full"] = "split"
    split_ratio: float = Field(default=0.35, ge=0.20, le=0.58)
    facecam_box: RectNorm = Field(
        default_factory=lambda: RectNorm(x=0.02, y=0.62, w=0.25, h=0.34)
    )
    gameplay_box: RectNorm = Field(
        default_factory=lambda: RectNorm(x=0.22, y=0.05, w=0.56, h=0.90)
    )
    divider_enabled: bool = True
    divider_color: str = "#22d3ee"
    divider_thickness: int = Field(default=4, ge=0, le=16)
    watermark_text: str = ""
    watermark_position: Literal["top_left", "top_right", "bottom_center"] = "top_right"


class SubtitleStyle(BaseModel):
    enabled: bool = True
    preset: Literal["tiktok_pop", "neon_gaming", "classic_bold", "minimal"] = "tiktok_pop"
    font_name: str = "Arial Black"
    font_size: int = Field(default=64, ge=28, le=120)
    primary_color: str = "#FFFFFF"
    highlight_color: str = "#FFE600"
    outline_color: str = "#000000"
    outline_width: int = Field(default=6, ge=0, le=14)
    words_per_line: int = Field(default=3, ge=1, le=7)
    position_y: float = Field(default=0.37, ge=0.10, le=0.92)
    uppercase: bool = True
    pop_animation: bool = True


class WordToken(BaseModel):
    start: float
    end: float
    word: str


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str
    words: list[WordToken] = Field(default_factory=list)


class SignalTimeline(BaseModel):
    step_sec: float = 1.0
    signal_version: int = 1
    audio_hype: list[float] = Field(default_factory=list)
    visual_activity: list[float] = Field(default_factory=list)
    killfeed_activity: list[float] = Field(default_factory=list)
    in_game_mask: list[float] = Field(default_factory=list)
    combined_hype: list[float] = Field(default_factory=list)


class VideoInfo(BaseModel):
    path: str
    filename: str
    width: int
    height: int
    duration: float
    fps: float
    has_audio: bool = True
    size_bytes: int = 0


class ClipSegment(BaseModel):
    id: str
    role: Literal["hook", "highlight", "funny", "clip"] = "highlight"
    label: str = ""
    start: float
    end: float
    reason: str = ""
    subtitle_words: list[WordToken] = Field(default_factory=list)
    subtitle_text: str = ""


class ClipCandidate(BaseModel):
    id: str
    title: str
    hook: str = ""
    reason: str = ""
    score: int = Field(default=80, ge=0, le=100)
    tags: list[str] = Field(default_factory=list)
    start: float
    end: float
    segments: list[ClipSegment] = Field(default_factory=list)
    transition: Literal["cut", "fade", "flash", "slide"] = "cut"
    transition_duration: float = Field(default=0.25, ge=0.1, le=0.8)
    audio_hype: float = 0.0
    visual_activity: float = 0.0
    subtitle_words: list[WordToken] = Field(default_factory=list)
    subtitle_text: str = ""
    rendered_filename: Optional[str] = None
    rendered_url: Optional[str] = None
    rendered_at: Optional[str] = None
    render_status: Literal["idle", "rendering", "done", "error"] = "idle"
    render_error: Optional[str] = None


class AnalysisConfig(BaseModel):
    ai_provider: Literal["local", "gemini"] = "local"
    model_name: str = ""
    prompt: str = "Cari momen clutch, ace, headshot flick, reaksi heboh, rage, atau momen lucu saat main game"
    game: Literal["valorant", "cs2", "apex", "general"] = "valorant"
    clip_count: int = Field(default=5, ge=1, le=15)
    clips_per_video: int = Field(default=1, ge=1, le=8)
    compilation_structure: Literal[
        "hook_then_highlights", "highlights_only", "funny_compilation"
    ] = "hook_then_highlights"
    hook_max_duration: int = Field(default=10, ge=3, le=25)
    transition: Literal["cut", "fade", "flash", "slide"] = "cut"
    min_duration: int = Field(default=15, ge=5, le=180)
    max_duration: int = Field(default=55, ge=10, le=180)
    language: Literal["auto", "id", "en"] = "auto"
    whisper_model: Literal["base", "small", "medium", "large-v3-turbo"] = "small"
    use_visual_analysis: bool = True
    use_audio_hype: bool = True
    force_retranscribe: bool = False
    style_reference_id: Optional[str] = None


class StyleBlueprint(BaseModel):
    id: str
    name: str
    source_filenames: list[str] = Field(default_factory=list)
    created_at: str
    summary: str = ""
    target_clip_duration: str = "15-35 detik"
    hook_style: str = ""
    pacing_rules: str = ""
    moment_criteria: list[str] = Field(default_factory=list)
    reject_criteria: list[str] = Field(default_factory=list)
    title_hook_tone: str = ""
    ai_prompt_instructions: str = ""
    recommended_min_duration: int = 15
    recommended_max_duration: int = 45
    recommended_clips_per_video: int = 1


class ProjectRecord(BaseModel):
    id: str
    name: str
    source_type: Literal["local_upload", "local_path", "youtube"]
    source_url: Optional[str] = None
    created_at: str
    updated_at: str
    video: VideoInfo
    preview_image_url: Optional[str] = None
    preview_timestamp: float = 0.0
    layout: LayoutConfig = Field(default_factory=LayoutConfig)
    subtitle: SubtitleStyle = Field(default_factory=SubtitleStyle)
    last_analysis_config: Optional[AnalysisConfig] = None
    transcript: list[TranscriptSegment] = Field(default_factory=list)
    transcript_language: Optional[str] = None
    signals: Optional[SignalTimeline] = None
    clips: list[ClipCandidate] = Field(default_factory=list)


class LocalPathImportRequest(BaseModel):
    file_path: str
    name: Optional[str] = None


class YoutubeProbeRequest(BaseModel):
    url: str


class YoutubeImportRequest(BaseModel):
    url: str
    name: Optional[str] = None
    max_height: int = Field(default=1080, ge=360, le=2160)
    start_time: Optional[str] = None  # e.g. "00:15:00"
    end_time: Optional[str] = None    # e.g. "00:45:00"


class ClipUpdateRequest(BaseModel):
    title: Optional[str] = None
    hook: Optional[str] = None
    start: Optional[float] = None
    end: Optional[float] = None
    segments: Optional[list[ClipSegment]] = None
    transition: Optional[Literal["cut", "fade", "flash", "slide"]] = None
    transition_duration: Optional[float] = Field(default=None, ge=0.1, le=0.8)
    subtitle_text: Optional[str] = None
    subtitle_words: Optional[list[WordToken]] = None


class BundleClipsRequest(BaseModel):
    clip_ids: list[str]
    title: str = ""
    transition: Literal["cut", "fade", "flash", "slide"] = "cut"
    first_is_hook: bool = True


class RenderRequest(BaseModel):
    clip_ids: list[str] = Field(default_factory=list)  # empty = render all
    layout: Optional[LayoutConfig] = None
    subtitle: Optional[SubtitleStyle] = None
    encoder: Literal["auto", "h264_nvenc", "libx264"] = "auto"
    fps: int = Field(default=30, ge=24, le=60)


class SettingsUpdateRequest(BaseModel):
    gemini_api_key: Optional[str] = None
    gemini_model: Optional[str] = None
    ollama_url: Optional[str] = None
    ollama_model: Optional[str] = None
    whisper_model: Optional[str] = None
    preferred_encoder: Optional[Literal["auto", "h264_nvenc", "libx264"]] = None
    output_fps: Optional[int] = Field(default=None, ge=24, le=60)
    watermark_default: Optional[str] = None


class JobState(BaseModel):
    job_id: str
    project_id: Optional[str] = None
    kind: Literal["youtube_download", "analyze", "render"]
    status: Literal["queued", "running", "completed", "failed"] = "queued"
    stage: str = "Menyiapkan..."
    progress: float = Field(default=0.0, ge=0.0, le=100.0)
    message: str = ""
    logs: list[str] = Field(default_factory=list)
    result: Optional[dict] = None
    error: Optional[str] = None
