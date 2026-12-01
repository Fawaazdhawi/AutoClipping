import { useRef, useState } from 'react'
import {
  AlertCircle,
  Clock,
  Film,
  HardDrive,
  Loader2,
  Radio,
  Trash2,
  UploadCloud,
  Youtube,
} from 'lucide-react'
import { api, formatBytes, formatTime, streamJob } from '../api'
import type { JobState, ProjectRecord, YoutubeProbeResult } from '../types'
import { PipelineProgress } from './PipelineProgress'

interface Props {
  projects: ProjectRecord[]
  onProjectReady: (project: ProjectRecord) => void
  onDeleteProject: (id: string) => Promise<void>
}

export function SourcePanel({ projects, onProjectReady, onDeleteProject }: Props) {
  const [tab, setTab] = useState<'local' | 'youtube'>('local')
  const [dragOver, setDragOver] = useState(false)
  const [projectName, setProjectName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // YouTube state
  const [ytUrl, setYtUrl] = useState('')
  const [ytProbe, setYtProbe] = useState<YoutubeProbeResult | null>(null)
  const [probingYt, setProbingYt] = useState(false)
  const [ytQuality, setYtQuality] = useState(1080)
  const [ytStart, setYtStart] = useState('')
  const [ytEnd, setYtEnd] = useState('')
  const [ytJob, setYtJob] = useState<JobState | null>(null)

  const handleUploadFile = async (file: File) => {
    setError(null)
    setBusy(true)
    try {
      const proj = await api.uploadLocalFile(file, projectName || undefined)
      onProjectReady(proj)
    } catch (e: any) {
      setError(e.message || 'Gagal mengimpor file video.')
    } finally {
      setBusy(false)
    }
  }

  const handleProbeYoutube = async () => {
    if (!ytUrl.trim()) return
    setError(null)
    setYtProbe(null)
    setProbingYt(true)
    try {
      const info = await api.probeYoutube(ytUrl.trim())
      setYtProbe(info)
      if (!projectName) setProjectName(info.title)
    } catch (e: any) {
      setError(e.message || 'Gagal mengambil informasi YouTube.')
    } finally {
      setProbingYt(false)
    }
  }

  const handleImportYoutube = async () => {
    if (!ytUrl.trim()) return
    setError(null)
    setBusy(true)
    try {
      const { job_id } = await api.importYoutube({
        url: ytUrl.trim(),
        name: projectName || ytProbe?.title || undefined,
        max_height: ytQuality,
        start_time: ytStart.trim() || undefined,
        end_time: ytEnd.trim() || undefined,
      })

      streamJob(
        job_id,
        (j) => setYtJob(j),
        async (doneJob) => {
          setBusy(false)
          if (doneJob.status === 'completed' && doneJob.result?.project_id) {
            try {
              const proj = await api.getProject(doneJob.result.project_id)
              onProjectReady(proj)
            } catch (e: any) {
              setError(e.message)
            }
          } else if (doneJob.status === 'failed') {
            setError(doneJob.error || 'Unduhan YouTube gagal.')
          }
        }
      )
    } catch (e: any) {
      setBusy(false)
      setError(e.message || 'Gagal memulai download YouTube.')
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-8 py-6">
      {/* Hero Banner */}
      <div className="relative overflow-hidden rounded-3xl border border-slate-800 bg-gradient-to-br from-[#101828] via-[#0c1220] to-[#0a0f18] p-6 sm:p-8">
        <div className="pointer-events-none absolute -right-24 -top-24 h-72 w-72 rounded-full bg-cyan-500/10 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-24 left-1/3 h-64 w-64 rounded-full bg-emerald-500/10 blur-3xl" />

        <div className="relative z-10 max-w-2xl">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-3 py-1 text-[11px] font-bold uppercase tracking-wider text-cyan-300">
            Valorant • CS2 • Apex • Replay Live Gaming
          </span>
          <h1 className="mt-3 text-2xl font-extrabold tracking-tight text-white sm:text-3xl">
            Potong Video Gaming Panjang Jadi Klip Viral 9:16 Otomatis
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-slate-400">
            Impor rekaman lokal atau replay live YouTube. Pilih <strong className="text-slate-200">AI Lokal (Ollama)</strong> atau{' '}
            <strong className="text-slate-200">Gemini API</strong>, atur posisi Facecam atas + Gameplay bawah, lalu render otomatis dengan subtitle pop-up CapCut & NVENC.
          </p>
        </div>

        {/* Source Mode Switcher */}
        <div className="relative z-10 mt-6 inline-flex rounded-xl border border-slate-800 bg-slate-950/80 p-1">
          <button
            onClick={() => {
              setTab('local')
              setError(null)
            }}
            className={`flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition ${
              tab === 'local'
                ? 'bg-gradient-to-r from-cyan-500 to-teal-500 text-slate-950 shadow'
                : 'text-slate-400 hover:text-white'
            }`}
          >
            <HardDrive className="h-4 w-4" />
            File Video Lokal
          </button>
          <button
            onClick={() => {
              setTab('youtube')
              setError(null)
            }}
            className={`flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold transition ${
              tab === 'youtube'
                ? 'bg-gradient-to-r from-rose-500 to-red-500 text-white shadow'
                : 'text-slate-400 hover:text-white'
            }`}
          >
            <Youtube className="h-4 w-4" />
            Link YouTube / Replay Live
          </button>
        </div>

        {/* Optional Project Title */}
        <div className="relative z-10 mt-5 max-w-lg">
          <label className="mb-1.5 block text-xs font-semibold text-slate-300">
            Nama Project (opsional)
          </label>
          <input
            type="text"
            value={projectName}
            onChange={(e) => setProjectName(e.target.value)}
            placeholder="misal: Valorant Ranked Ascendant — Clutch Match"
            className="w-full rounded-xl border border-slate-700/80 bg-slate-950/80 px-3.5 py-2.5 text-sm text-white placeholder-slate-500 outline-none focus:border-cyan-500"
          />
        </div>

        {/* TAB 1: LOCAL VIDEO */}
        {tab === 'local' && (
          <div className="relative z-10 mt-5">
            {/* Drag & Drop Upload */}
            <div
              onDragOver={(e) => {
                e.preventDefault()
                setDragOver(true)
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDragOver(false)
                const file = e.dataTransfer.files?.[0]
                if (file) handleUploadFile(file)
              }}
              onClick={() => !busy && fileInputRef.current?.click()}
              className={`flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed py-14 px-6 text-center transition ${
                dragOver
                  ? 'border-cyan-400 bg-cyan-500/10'
                  : 'border-slate-700/80 bg-slate-950/60 hover:border-cyan-500/60 hover:bg-slate-900/60'
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept="video/*,.mkv,.mp4,.mov,.webm,.avi,.ts"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  if (file) handleUploadFile(file)
                }}
              />
              <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-slate-800/90 text-cyan-400 shadow-lg shadow-cyan-500/10">
                {busy ? <Loader2 className="h-8 w-8 animate-spin" /> : <UploadCloud className="h-8 w-8" />}
              </div>
              <h3 className="mt-4 text-base font-bold text-white">
                {busy ? 'Sedang memproses video...' : 'Drag & Drop Video ke Sini atau Klik untuk Memilih'}
              </h3>
              <p className="mt-1.5 text-xs text-slate-400">
                Mendukung file rekaman gaming MP4, MKV, MOV, WEBM, AVI, TS
              </p>
              <div className="mt-4 inline-flex items-center gap-2 rounded-xl bg-cyan-500/15 px-4 py-2 text-xs font-semibold text-cyan-300 ring-1 ring-cyan-500/30 transition hover:bg-cyan-500/25">
                <Film className="h-4 w-4" />
                <span>Pilih File Video dari PC</span>
              </div>
            </div>

            {error && (
              <div className="mt-3 flex items-center gap-2 rounded-xl border border-rose-500/40 bg-rose-950/50 px-4 py-3 text-xs text-rose-300">
                <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
                <span>{error}</span>
              </div>
            )}
          </div>
        )}

        {/* TAB 2: YOUTUBE LINK */}
        {tab === 'youtube' && (
          <div className="relative z-10 mt-5 space-y-4 rounded-2xl border border-rose-500/25 bg-slate-950/75 p-5">
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                type="url"
                value={ytUrl}
                onChange={(e) => setYtUrl(e.target.value)}
                placeholder="https://www.youtube.com/watch?v=... atau link replay live streaming"
                className="flex-1 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2.5 text-xs text-white placeholder-slate-500 outline-none focus:border-rose-400"
              />
              <button
                type="button"
                onClick={handleProbeYoutube}
                disabled={probingYt || !ytUrl.trim() || busy}
                className="flex items-center justify-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800 px-4 py-2.5 text-xs font-bold text-white transition hover:border-rose-400 disabled:opacity-40"
              >
                {probingYt ? <Loader2 className="h-4 w-4 animate-spin" /> : <Youtube className="h-4 w-4 text-rose-400" />}
                Cek Info Video
              </button>
            </div>

            {ytProbe && (
              <div className="flex flex-col gap-4 rounded-xl border border-slate-800 bg-slate-900/90 p-3.5 sm:flex-row">
                {ytProbe.thumbnail && (
                  <img
                    src={ytProbe.thumbnail}
                    alt={ytProbe.title}
                    className="h-24 w-40 rounded-lg object-cover"
                  />
                )}
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    {ytProbe.was_live && (
                      <span className="inline-flex items-center gap-1 rounded bg-rose-500/20 px-2 py-0.5 text-[10px] font-bold text-rose-300">
                        <Radio className="h-3 w-3" /> Replay Live Stream
                      </span>
                    )}
                    <span className="inline-flex items-center gap-1 text-xs text-slate-400">
                      <Clock className="h-3.5 w-3.5" /> {formatTime(ytProbe.duration)}
                    </span>
                  </div>
                  <h4 className="mt-1 truncate text-sm font-bold text-white">{ytProbe.title}</h4>
                  <p className="text-xs text-slate-400">{ytProbe.uploader}</p>
                </div>
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-300">
                  Resolusi Maksimal
                </label>
                <select
                  value={ytQuality}
                  onChange={(e) => setYtQuality(Number(e.target.value))}
                  className="w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white outline-none focus:border-rose-400"
                >
                  <option value={1080}>1080p Full HD (Direkomendasikan)</option>
                  <option value={720}>720p HD (Download lebih cepat)</option>
                  <option value={1440}>1440p 2K</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-300">
                  Potong Mulai (opsional, HH:MM:SS)
                </label>
                <input
                  type="text"
                  value={ytStart}
                  onChange={(e) => setYtStart(e.target.value)}
                  placeholder="contoh: 00:15:00"
                  className="w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white placeholder-slate-500 outline-none focus:border-rose-400"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-300">
                  Potong Selesai (opsional, HH:MM:SS)
                </label>
                <input
                  type="text"
                  value={ytEnd}
                  onChange={(e) => setYtEnd(e.target.value)}
                  placeholder="contoh: 00:45:00"
                  className="w-full rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white placeholder-slate-500 outline-none focus:border-rose-400"
                />
              </div>
            </div>

            <button
              type="button"
              onClick={handleImportYoutube}
              disabled={busy || !ytUrl.trim()}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-rose-500 to-orange-500 px-4 py-3 text-xs font-extrabold text-white transition hover:brightness-110 disabled:opacity-40"
            >
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Youtube className="h-4 w-4" />}
              Unduh & Buka di Studio AutoClipping
            </button>

            {ytJob && <PipelineProgress job={ytJob} />}
          </div>
        )}

        {error && (
          <div className="relative z-10 mt-4 flex items-start gap-2.5 rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-xs text-rose-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <span>{error}</span>
          </div>
        )}
      </div>

      {/* Recent Projects */}
      {projects.length > 0 && (
        <section>
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-bold uppercase tracking-wider text-slate-300">
              Project Tersimpan ({projects.length})
            </h2>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {projects.map((proj) => {
              const renderedCount = proj.clips.filter((c) => c.render_status === 'done').length
              return (
                <div
                  key={proj.id}
                  onClick={() => onProjectReady(proj)}
                  className="group cursor-pointer overflow-hidden rounded-2xl border border-slate-800 bg-[#0e131e] transition hover:border-cyan-500/60 hover:shadow-lg hover:shadow-cyan-500/10"
                >
                  <div className="relative aspect-video w-full overflow-hidden bg-slate-950">
                    {proj.preview_image_url ? (
                      <img
                        src={proj.preview_image_url}
                        alt={proj.name}
                        className="h-full w-full object-cover transition duration-300 group-hover:scale-105"
                      />
                    ) : (
                      <div className="flex h-full items-center justify-center text-slate-600">
                        <Film className="h-8 w-8" />
                      </div>
                    )}
                    <div className="absolute bottom-2 left-2 rounded-md bg-black/80 px-2 py-0.5 text-[11px] font-semibold text-white backdrop-blur">
                      {formatTime(proj.video.duration)} • {proj.video.width}×{proj.video.height}
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        onDeleteProject(proj.id)
                      }}
                      className="absolute right-2 top-2 rounded-lg bg-black/70 p-1.5 text-slate-400 opacity-0 transition hover:bg-rose-600 hover:text-white group-hover:opacity-100"
                      title="Hapus Project"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <div className="p-4">
                    <h3 className="truncate text-sm font-bold text-white group-hover:text-cyan-300">
                      {proj.name}
                    </h3>
                    <div className="mt-2 flex items-center justify-between text-xs text-slate-400">
                      <span>{formatBytes(proj.video.size_bytes)}</span>
                      <span className="font-semibold text-emerald-400">
                        {proj.clips.length} klip ({renderedCount} dirender)
                      </span>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        </section>
      )}
    </div>
  )
}
