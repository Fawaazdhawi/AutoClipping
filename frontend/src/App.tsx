import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, Clock, Film, FolderOpen, HardDrive, Youtube } from 'lucide-react'
import { api, formatBytes, formatTime, streamJob } from './api'
import { ClipControlPanel } from './components/ClipControlPanel'
import { ClipResultsStudio } from './components/ClipResultsStudio'
import { HeaderBar } from './components/HeaderBar'
import { PipelineProgress } from './components/PipelineProgress'
import { SettingsModal } from './components/SettingsModal'
import { SourcePanel } from './components/SourcePanel'
import { SplitLayoutEditor } from './components/SplitLayoutEditor'
import { SubtitleCustomizer } from './components/SubtitleCustomizer'
import type {
  AnalysisConfig,
  ClipSegment,
  JobState,
  LayoutConfig,
  ProjectRecord,
  SubtitleStyle,
  SystemStatus,
  TransitionType,
} from './types'

const DEFAULT_ANALYSIS: AnalysisConfig = {
  ai_provider: 'local',
  model_name: 'qwen2.5:7b',
  prompt: 'Cari momen clutch 1vX, ace, headshot flick, reaksi heboh, rage, atau momen ngakak saat main game',
  game: 'valorant',
  clip_count: 5,
  clips_per_video: 1,
  compilation_structure: 'hook_then_highlights',
  hook_max_duration: 10,
  transition: 'cut',
  min_duration: 15,
  max_duration: 55,
  language: 'auto',
  whisper_model: 'small',
  use_visual_analysis: true,
  use_audio_hype: true,
  force_retranscribe: false,
}

export default function App() {
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const [projects, setProjects] = useState<ProjectRecord[]>([])
  const [activeProject, setActiveProject] = useState<ProjectRecord | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)

  const [analysisConfig, setAnalysisConfig] = useState<AnalysisConfig>(DEFAULT_ANALYSIS)
  const [activeJob, setActiveJob] = useState<JobState | null>(null)
  const [toastError, setToastError] = useState<string | null>(null)
  const [toastSuccess, setToastSuccess] = useState<string | null>(null)

  const layoutTimer = useRef<number | null>(null)
  const subtitleTimer = useRef<number | null>(null)
  const stopStreamRef = useRef<(() => void) | null>(null)

  const loadStatusAndProjects = useCallback(async () => {
    try {
      const [st, pr] = await Promise.all([api.getSystemStatus(), api.listProjects()])
      setStatus(st)
      setProjects(pr.projects)
      setAnalysisConfig((prev) => {
        const defaultModel =
          prev.ai_provider === 'gemini'
            ? st.settings.gemini_model || 'gemini-3.8-flash'
            : st.ollama.models[0]?.name || st.settings.ollama_model || 'qwen2.5:7b'
        return {
          ...prev,
          model_name: prev.model_name || defaultModel,
          whisper_model: (st.settings.whisper_model as any) || prev.whisper_model,
        }
      })
    } catch (e: any) {
      setToastError(e.message || 'Gagal terhubung ke backend AutoClipping.')
    }
  }, [])

  useEffect(() => {
    loadStatusAndProjects()
    return () => {
      stopStreamRef.current?.()
    }
  }, [loadStatusAndProjects])

  const syncProject = useCallback(async (projectId: string) => {
    const fresh = await api.getProject(projectId)
    setActiveProject(fresh)
    setProjects((prev) => {
      const exists = prev.some((p) => p.id === fresh.id)
      return exists ? prev.map((p) => (p.id === fresh.id ? fresh : p)) : [fresh, ...prev]
    })
    return fresh
  }, [])

  const handleSelectProject = (proj: ProjectRecord | null) => {
    setActiveProject(proj)
    setActiveJob(null)
    setToastError(null)
    if (proj?.last_analysis_config) {
      setAnalysisConfig({
        ...DEFAULT_ANALYSIS,
        ...proj.last_analysis_config,
        force_retranscribe: false,
      })
    }
  }

  const handleProjectCreated = (proj: ProjectRecord) => {
    setProjects((prev) => [proj, ...prev.filter((p) => p.id !== proj.id)])
    setActiveProject(proj)
    setActiveJob(null)
    setToastError(null)
  }

  const handleDeleteProject = async (id: string) => {
    await api.deleteProject(id)
    setProjects((prev) => prev.filter((p) => p.id !== id))
    if (activeProject?.id === id) setActiveProject(null)
  }

  const handleLayoutChange = (next: LayoutConfig) => {
    if (!activeProject) return
    setActiveProject({ ...activeProject, layout: next })
    if (layoutTimer.current) window.clearTimeout(layoutTimer.current)
    const pid = activeProject.id
    layoutTimer.current = window.setTimeout(() => {
      api.updateLayout(pid, next).catch(() => {})
    }, 350)
  }

  const handleSubtitleChange = (next: SubtitleStyle) => {
    if (!activeProject) return
    setActiveProject({ ...activeProject, subtitle: next })
    if (subtitleTimer.current) window.clearTimeout(subtitleTimer.current)
    const pid = activeProject.id
    subtitleTimer.current = window.setTimeout(() => {
      api.updateSubtitle(pid, next).catch(() => {})
    }, 350)
  }

  const handleRefreshFrame = async (timestamp: number) => {
    if (!activeProject) return
    try {
      const res = await api.refreshPreviewFrame(activeProject.id, timestamp)
      setActiveProject((prev) =>
        prev
          ? {
              ...prev,
              preview_image_url: res.preview_image_url,
              preview_timestamp: res.preview_timestamp,
            }
          : null
      )
    } catch (e: any) {
      setToastError(e.message)
    }
  }

  const handleStartAnalyze = async () => {
    if (!activeProject) return
    setToastError(null)
    stopStreamRef.current?.()
    try {
      const { job_id } = await api.analyzeProject(activeProject.id, analysisConfig)
      stopStreamRef.current = streamJob(
        job_id,
        (j) => setActiveJob(j),
        async (done) => {
          if (done.status === 'completed') {
            await syncProject(activeProject.id)
          }
        }
      )
    } catch (e: any) {
      setToastError(e.message || 'Gagal memulai analisis AI.')
    }
  }

  const handleUpdateClip = async (
    clipId: string,
    patch: {
      title?: string
      start?: number
      end?: number
      segments?: ClipSegment[]
      transition?: TransitionType
      subtitle_text?: string
    }
  ) => {
    if (!activeProject) return
    try {
      const res = await api.updateClip(activeProject.id, clipId, patch)
      setActiveProject((prev) =>
        prev
          ? { ...prev, clips: prev.clips.map((c) => (c.id === clipId ? res.clip : c)) }
          : null
      )
    } catch (e: any) {
      setToastError(e.message)
    }
  }

  const handleBundleClips = async (clipIds: string[], transition: TransitionType) => {
    if (!activeProject) return
    try {
      const res = await api.bundleClips(activeProject.id, {
        clip_ids: clipIds,
        transition,
        first_is_hook: true,
      })
      setActiveProject((prev) => (prev ? { ...prev, clips: [res.clip, ...prev.clips] } : null))
    } catch (e: any) {
      setToastError(e.message || 'Gagal menggabungkan klip.')
    }
  }

  const handleDeleteClip = async (clipId: string) => {
    if (!activeProject) return
    await api.deleteClip(activeProject.id, clipId)
    setActiveProject((prev) =>
      prev ? { ...prev, clips: prev.clips.filter((c) => c.id !== clipId) } : null
    )
  }

  const handleRefineSubtitles = async (clipId: string) => {
    if (!activeProject) return
    setToastError(null)
    try {
      const res = await api.refineClipSubtitles(activeProject.id, clipId)
      setActiveProject((prev) =>
        prev
          ? { ...prev, clips: prev.clips.map((c) => (c.id === clipId ? res.clip : c)) }
          : null
      )
      setToastSuccess('Subtitle klip berhasil disinkronkan (Indo + English) langsung dari audio!')
      setTimeout(() => setToastSuccess(null), 4000)
    } catch (e: any) {
      setToastError(e.message || 'Gagal menyinkronkan subtitle via Gemini Audio.')
    }
  }

  const handleAddManualClip = async () => {
    if (!activeProject) return
    const dur = activeProject.video.duration
    const start = Math.max(0, Math.min(dur - 5, activeProject.preview_timestamp))
    const end = Math.min(dur, start + Math.min(30, dur))
    const res = await api.addManualClip(activeProject.id, {
      start: Number(start.toFixed(1)),
      end: Number(end.toFixed(1)),
      title: `Klip Manual #${activeProject.clips.length + 1}`,
    })
    setActiveProject((prev) => (prev ? { ...prev, clips: [...prev.clips, res.clip] } : null))
  }

  const handleRenderClips = async (clipIds: string[] = []) => {
    if (!activeProject) return
    setToastError(null)
    stopStreamRef.current?.()
    try {
      const { job_id } = await api.renderClips(activeProject.id, {
        clip_ids: clipIds,
        layout: activeProject.layout,
        subtitle: activeProject.subtitle,
        encoder: status?.settings.preferred_encoder || 'auto',
        fps: status?.settings.output_fps || 30,
      })
      stopStreamRef.current = streamJob(
        job_id,
        (j) => setActiveJob(j),
        async () => {
          await syncProject(activeProject.id)
        }
      )
    } catch (e: any) {
      setToastError(e.message || 'Gagal memulai rendering.')
    }
  }

  const handleOpenFolder = () => {
    api
      .openExportFolder(activeProject?.id)
      .then((res) => {
        setToastSuccess(`Folder Explorer berhasil dibuka: ${res.path}`)
        setTimeout(() => setToastSuccess(null), 4500)
      })
      .catch((e) => setToastError(e.message || 'Gagal membuka folder'))
  }

  const isJobRunning = activeJob?.status === 'running' || activeJob?.status === 'queued'

  return (
    <div className="min-h-screen bg-[#090b10] text-slate-100">
      <HeaderBar
        status={status}
        projects={projects}
        activeProject={activeProject}
        onSelectProject={handleSelectProject}
        onOpenSettings={() => setSettingsOpen(true)}
        onOpenFolder={handleOpenFolder}
      />

      <main className="mx-auto max-w-[1600px] px-4 pb-16 pt-4 sm:px-6">
        {toastSuccess && (
          <div className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-emerald-500/40 bg-emerald-950/60 px-4 py-3 text-xs text-emerald-200 shadow-lg shadow-emerald-950/40">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
              <span>{toastSuccess}</span>
            </div>
            <button
              onClick={() => setToastSuccess(null)}
              className="text-xs font-bold text-emerald-300 hover:text-white"
            >
              Tutup
            </button>
          </div>
        )}

        {toastError && (
          <div className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-950/50 px-4 py-3 text-xs text-rose-200">
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
              <span>{toastError}</span>
            </div>
            <button
              onClick={() => setToastError(null)}
              className="text-xs font-bold text-rose-300 hover:text-white"
            >
              Tutup
            </button>
          </div>
        )}

        {!activeProject ? (
          <SourcePanel
            projects={projects}
            onProjectReady={handleProjectCreated}
            onDeleteProject={handleDeleteProject}
          />
        ) : (
          <div className="space-y-5">
            {/* Project Meta Strip */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800/90 bg-[#0e131e] px-5 py-3.5">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-900 text-cyan-400">
                  {activeProject.source_type === 'youtube' ? (
                    <Youtube className="h-5 w-5 text-rose-400" />
                  ) : (
                    <HardDrive className="h-5 w-5 text-cyan-400" />
                  )}
                </div>
                <div>
                  <h1 className="text-sm font-extrabold text-white">{activeProject.name}</h1>
                  <div className="mt-0.5 flex flex-wrap items-center gap-3 text-[11px] text-slate-400">
                    <span className="inline-flex items-center gap-1">
                      <Film className="h-3.5 w-3.5" />
                      {activeProject.video.width}×{activeProject.video.height} •{' '}
                      {activeProject.video.fps} FPS
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3.5 w-3.5" />
                      {formatTime(activeProject.video.duration)}
                    </span>
                    <span>{formatBytes(activeProject.video.size_bytes)}</span>
                    {activeProject.transcript.length > 0 && (
                      <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 font-semibold text-emerald-300">
                        Transkrip siap ({activeProject.transcript.length} segmen)
                      </span>
                    )}
                  </div>
                </div>
              </div>
            </div>

            {/* Active Job Progress Stream */}
            {activeJob && <PipelineProgress job={activeJob} />}

            {/* Main Studio Workspace: Left Editor (Layout + Subtitles) | Right AI Control Panel */}
            <div className="grid items-start gap-5 xl:grid-cols-[1fr_400px]">
              <div className="space-y-5">
                <SplitLayoutEditor
                  previewImageUrl={activeProject.preview_image_url}
                  videoDuration={activeProject.video.duration}
                  previewTimestamp={activeProject.preview_timestamp}
                  layout={activeProject.layout}
                  subtitle={activeProject.subtitle}
                  onChangeLayout={handleLayoutChange}
                  onRefreshFrame={handleRefreshFrame}
                />

                <SubtitleCustomizer
                  subtitle={activeProject.subtitle}
                  onChange={handleSubtitleChange}
                />
              </div>

              <div className="xl:sticky xl:top-20">
                <ClipControlPanel
                  config={analysisConfig}
                  status={status}
                  busy={Boolean(isJobRunning && activeJob?.kind === 'analyze')}
                  hasCachedTranscript={activeProject.transcript.length > 0}
                  onChange={setAnalysisConfig}
                  onStartAnalyze={handleStartAnalyze}
                  onOpenSettings={() => setSettingsOpen(true)}
                  onRefreshStatus={loadStatusAndProjects}
                />
              </div>
            </div>

            {/* Results & Render Studio */}
            <ClipResultsStudio
              clips={activeProject.clips}
              videoDuration={activeProject.video.duration}
              rendering={Boolean(isJobRunning && activeJob?.kind === 'render')}
              onUpdateClip={handleUpdateClip}
              onDeleteClip={handleDeleteClip}
              onRefineSubtitles={handleRefineSubtitles}
              onAddManualClip={handleAddManualClip}
              onBundleClips={handleBundleClips}
              onRenderClips={handleRenderClips}
              onOpenFolder={handleOpenFolder}
            />
          </div>
        )}
      </main>

      <SettingsModal
        open={settingsOpen}
        status={status}
        onClose={() => setSettingsOpen(false)}
        onSaved={loadStatusAndProjects}
      />
    </div>
  )
}
