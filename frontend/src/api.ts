import type {
  AnalysisConfig,
  ClipCandidate,
  ClipSegment,
  JobState,
  LayoutConfig,
  ProjectRecord,
  SubtitleStyle,
  StyleBlueprint,
  SystemStatus,
  TransitionType,
  YoutubeProbeResult,
} from './types'

async function reqJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init)
  const text = await res.text()
  let data: any = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = { detail: text }
  }
  if (!res.ok) {
    throw new Error(data?.detail || data?.message || `HTTP ${res.status}`)
  }
  return data as T
}

export const api = {
  getSystemStatus: () => reqJson<SystemStatus>('/api/system/status'),

  updateSettings: (payload: Record<string, any>) =>
    reqJson<{ ok: boolean; settings: SystemStatus['settings'] }>('/api/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  testGemini: (apiKey: string, model: string) =>
    reqJson<{
      ok: boolean
      message: string
      resolved_model?: string
      available_models?: string[]
    }>('/api/settings/test-gemini', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ api_key: apiKey, model }),
    }),

  listGeminiModels: (apiKey: string) =>
    reqJson<{ ok: boolean; models: string[]; message: string }>('/api/settings/gemini-models', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ api_key: apiKey }),
    }),

  getOllamaModels: (ollamaUrl?: string) =>
    reqJson<SystemStatus['ollama']>(
      `/api/settings/ollama-models${ollamaUrl ? `?ollama_url=${encodeURIComponent(ollamaUrl)}` : ''}`
    ),

  openExportFolder: (projectId?: string) =>
    reqJson<{ ok: boolean; path: string }>(
      `/api/system/open-folder${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''}`,
      { method: 'POST' }
    ),

  listStyles: () => reqJson<{ styles: StyleBlueprint[] }>('/api/styles'),

  analyzeStyleReference: (name: string, files: File[]) => {
    const fd = new FormData()
    fd.append('name', name)
    for (const f of files.slice(0, 3)) {
      fd.append('files', f)
    }
    return reqJson<{ ok: boolean; style: StyleBlueprint }>('/api/styles/analyze', {
      method: 'POST',
      body: fd,
    })
  },

  analyzeStyleUrls: (name: string, urls: string[]) =>
    reqJson<{ ok: boolean; style: StyleBlueprint }>('/api/styles/analyze-urls', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, urls }),
    }),

  deleteStyle: (styleId: string) =>
    reqJson<{ ok: boolean }>(`/api/styles/${styleId}`, { method: 'DELETE' }),

  listProjects: () => reqJson<{ projects: ProjectRecord[] }>('/api/projects'),

  getProject: (id: string) => reqJson<ProjectRecord>(`/api/projects/${id}`),

  deleteProject: (id: string) =>
    reqJson<{ ok: boolean }>(`/api/projects/${id}`, { method: 'DELETE' }),

  browseLocalFile: () =>
    reqJson<{ path: string }>('/api/projects/browse-file', { method: 'POST' }),

  importLocalPath: (filePath: string, name?: string) =>
    reqJson<ProjectRecord>('/api/projects/local-path', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ file_path: filePath, name: name || undefined }),
    }),

  uploadLocalFile: (file: File, name?: string) => {
    const fd = new FormData()
    fd.append('file', file)
    if (name) fd.append('name', name)
    return reqJson<ProjectRecord>('/api/projects/upload', {
      method: 'POST',
      body: fd,
    })
  },

  probeYoutube: (url: string) =>
    reqJson<YoutubeProbeResult>('/api/projects/youtube/probe', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    }),

  importYoutube: (payload: {
    url: string
    name?: string
    max_height?: number
    start_time?: string
    end_time?: string
  }) =>
    reqJson<{ job_id: string; project_id: string }>('/api/projects/youtube/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  refreshPreviewFrame: (projectId: string, timestamp: number) =>
    reqJson<{ preview_image_url: string; preview_timestamp: number }>(
      `/api/projects/${projectId}/preview-frame?timestamp=${encodeURIComponent(timestamp.toFixed(2))}`,
      { method: 'POST' }
    ),

  updateLayout: (projectId: string, layout: LayoutConfig) =>
    reqJson<{ ok: boolean; layout: LayoutConfig }>(`/api/projects/${projectId}/layout`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(layout),
    }),

  updateSubtitle: (projectId: string, subtitle: SubtitleStyle) =>
    reqJson<{ ok: boolean; subtitle: SubtitleStyle }>(`/api/projects/${projectId}/subtitle`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(subtitle),
    }),

  analyzeProject: (projectId: string, config: AnalysisConfig) =>
    reqJson<{ job_id: string }>(`/api/projects/${projectId}/analyze`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(config),
    }),

  updateClip: (
    projectId: string,
    clipId: string,
    patch: {
      title?: string
      hook?: string
      start?: number
      end?: number
      segments?: ClipSegment[]
      transition?: TransitionType
      transition_duration?: number
      subtitle_text?: string
    }
  ) =>
    reqJson<{ ok: boolean; clip: ClipCandidate }>(`/api/projects/${projectId}/clips/${clipId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),

  bundleClips: (
    projectId: string,
    payload: {
      clip_ids: string[]
      title?: string
      transition?: TransitionType
      first_is_hook?: boolean
    }
  ) =>
    reqJson<{ ok: boolean; clip: ClipCandidate }>(`/api/projects/${projectId}/clips/bundle`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  addManualClip: (projectId: string, payload: { start: number; end: number; title?: string }) =>
    reqJson<{ ok: boolean; clip: ClipCandidate }>(`/api/projects/${projectId}/clips/manual`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  deleteClip: (projectId: string, clipId: string) =>
    reqJson<{ ok: boolean }>(`/api/projects/${projectId}/clips/${clipId}`, {
      method: 'DELETE',
    }),

  refineClipSubtitles: (projectId: string, clipId: string) =>
    reqJson<{ ok: boolean; clip: ClipCandidate }>(
      `/api/projects/${projectId}/clips/${clipId}/refine-subtitles`,
      { method: 'POST' }
    ),

  renderClips: (
    projectId: string,
    payload: {
      clip_ids?: string[]
      layout?: LayoutConfig
      subtitle?: SubtitleStyle
      encoder?: 'auto' | 'h264_nvenc' | 'libx264'
      fps?: number
    }
  ) =>
    reqJson<{ job_id: string }>(`/api/projects/${projectId}/render`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
}

export function streamJob(
  jobId: string,
  onUpdate: (job: JobState) => void,
  onDone?: (job: JobState) => void
): () => void {
  const es = new EventSource(`/api/jobs/${jobId}/stream`)
  let finished = false

  es.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data) as JobState
      onUpdate(data)
      if (data.status === 'completed' || data.status === 'failed') {
        finished = true
        es.close()
        onDone?.(data)
      }
    } catch {
      // ignore malformed event
    }
  }

  es.onerror = () => {
    if (finished) return
    // Fallback poll once if SSE drops
    fetch(`/api/jobs/${jobId}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data: JobState | null) => {
        if (data) {
          onUpdate(data)
          if (data.status === 'completed' || data.status === 'failed') {
            finished = true
            es.close()
            onDone?.(data)
          }
        }
      })
      .catch(() => {})
  }

  return () => {
    finished = true
    es.close()
  }
}

export function formatTime(sec: number): string {
  const s = Math.max(0, Math.floor(sec))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const rem = s % 60
  if (h > 0) {
    return `${h}:${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}`
  }
  return `${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}`
}

export function formatBytes(bytes: number): string {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let val = bytes
  let i = 0
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024
    i++
  }
  return `${val.toFixed(val >= 10 || i === 0 ? 0 : 1)} ${units[i]}`
}
