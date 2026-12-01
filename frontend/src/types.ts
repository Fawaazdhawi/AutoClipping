export interface RectNorm {
  x: number
  y: number
  w: number
  h: number
}

export interface LayoutConfig {
  mode: 'split' | 'blur' | 'full'
  split_ratio: number
  facecam_box: RectNorm
  gameplay_box: RectNorm
  divider_enabled: boolean
  divider_color: string
  divider_thickness: number
  watermark_text: string
  watermark_position: 'top_left' | 'top_right' | 'bottom_center'
}

export interface SubtitleStyle {
  enabled: boolean
  preset: 'tiktok_pop' | 'neon_gaming' | 'classic_bold' | 'minimal'
  font_name: string
  font_size: number
  primary_color: string
  highlight_color: string
  outline_color: string
  outline_width: number
  words_per_line: number
  position_y: number
  uppercase: boolean
  pop_animation: boolean
}

export interface WordToken {
  start: number
  end: number
  word: string
}

export interface TranscriptSegment {
  start: number
  end: number
  text: string
  words: WordToken[]
}

export interface SignalTimeline {
  step_sec: number
  audio_hype: number[]
  visual_activity: number[]
  killfeed_activity: number[]
  combined_hype: number[]
}

export interface VideoInfo {
  path: string
  filename: string
  width: number
  height: number
  duration: number
  fps: number
  has_audio: boolean
  size_bytes: number
}

export interface ClipSegment {
  id: string
  role: 'hook' | 'highlight' | 'funny' | 'clip'
  label: string
  start: number
  end: number
  reason: string
  subtitle_words: WordToken[]
  subtitle_text: string
}

export type TransitionType = 'cut' | 'fade' | 'flash' | 'slide'

export interface ClipCandidate {
  id: string
  title: string
  hook: string
  reason: string
  score: number
  tags: string[]
  start: number
  end: number
  segments?: ClipSegment[]
  transition?: TransitionType
  transition_duration?: number
  audio_hype: number
  visual_activity: number
  subtitle_words: WordToken[]
  subtitle_text: string
  rendered_filename: string | null
  rendered_url: string | null
  rendered_at: string | null
  render_status: 'idle' | 'rendering' | 'done' | 'error'
  render_error: string | null
}

export interface AnalysisConfig {
  ai_provider: 'local' | 'gemini'
  model_name: string
  prompt: string
  game: 'valorant' | 'cs2' | 'apex' | 'general'
  clip_count: number
  clips_per_video: number
  compilation_structure: 'hook_then_highlights' | 'highlights_only' | 'funny_compilation'
  hook_max_duration: number
  transition: TransitionType
  min_duration: number
  max_duration: number
  language: 'auto' | 'id' | 'en'
  whisper_model: 'base' | 'small' | 'medium' | 'large-v3-turbo'
  use_visual_analysis: boolean
  use_audio_hype: boolean
  force_retranscribe: boolean
  style_reference_id?: string | null
}

export interface StyleBlueprint {
  id: string
  name: string
  source_filenames: string[]
  created_at: string
  summary: string
  target_clip_duration: string
  hook_style: string
  pacing_rules: string
  moment_criteria: string[]
  reject_criteria: string[]
  title_hook_tone: string
  ai_prompt_instructions: string
  recommended_min_duration: number
  recommended_max_duration: number
  recommended_clips_per_video: number
}

export interface ProjectRecord {
  id: string
  name: string
  source_type: 'local_upload' | 'local_path' | 'youtube'
  source_url: string | null
  created_at: string
  updated_at: string
  video: VideoInfo
  preview_image_url: string | null
  preview_timestamp: number
  layout: LayoutConfig
  subtitle: SubtitleStyle
  last_analysis_config: AnalysisConfig | null
  transcript: TranscriptSegment[]
  transcript_language: string | null
  signals: SignalTimeline | null
  clips: ClipCandidate[]
}

export interface OllamaModelInfo {
  name: string
  size_gb: number
  vision: boolean
}

export interface SystemStatus {
  app_name: string
  hardware: {
    ffmpeg_path: string | null
    ffprobe_path: string | null
    ffmpeg_ready: boolean
    libass_available: boolean
    gpu_name: string | null
    vram_mb: number | null
    cuda_available: boolean
    nvenc_available: boolean
  }
  ollama: {
    online: boolean
    models: OllamaModelInfo[]
    error: string | null
  }
  settings: {
    gemini_api_key_set: boolean
    gemini_api_key_masked: string
    gemini_model: string
    ollama_url: string
    ollama_model: string
    whisper_model: string
    preferred_encoder: 'auto' | 'h264_nvenc' | 'libx264'
    output_fps: number
    watermark_default: string
  }
}

export interface JobState {
  job_id: string
  project_id: string | null
  kind: 'youtube_download' | 'analyze' | 'render'
  status: 'queued' | 'running' | 'completed' | 'failed'
  stage: string
  progress: number
  message: string
  logs: string[]
  result: Record<string, any> | null
  error: string | null
}

export interface YoutubeProbeResult {
  id: string
  title: string
  uploader: string
  duration: number
  thumbnail: string
  is_live: boolean
  was_live: boolean
  webpage_url: string
}
