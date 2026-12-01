import { Cpu, FolderOpen, Plus, Scissors, Settings, Sparkles, Zap } from 'lucide-react'
import type { ProjectRecord, SystemStatus } from '../types'

interface Props {
  status: SystemStatus | null
  projects: ProjectRecord[]
  activeProject: ProjectRecord | null
  onSelectProject: (p: ProjectRecord | null) => void
  onOpenSettings: () => void
  onOpenFolder: () => void
}

export function HeaderBar({
  status,
  projects,
  activeProject,
  onSelectProject,
  onOpenSettings,
  onOpenFolder,
}: Props) {
  const hw = status?.hardware
  const gpuShort = hw?.gpu_name
    ? hw.gpu_name.replace('NVIDIA GeForce ', '').replace(' Laptop GPU', '')
    : 'CPU Mode'

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-[#0b0f17]/90 backdrop-blur-xl">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        {/* Brand */}
        <button
          onClick={() => onSelectProject(null)}
          className="group flex items-center gap-3 text-left"
          title="Kembali ke Input Video"
        >
          <div className="relative flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-400 via-teal-400 to-emerald-500 text-slate-950 shadow-lg shadow-cyan-500/20 transition group-hover:scale-105">
            <Scissors className="h-5 w-5 stroke-[2.5]" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-lg font-extrabold tracking-tight text-white">
                Auto<span className="text-cyan-400">Clipping</span>
              </span>
              <span className="rounded-md border border-cyan-500/30 bg-cyan-500/10 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-cyan-300">
                Gaming AI
              </span>
            </div>
            <p className="text-xs text-slate-400">
              Auto-Clipper 9:16 • TikTok, Shorts & Reels
            </p>
          </div>
        </button>

        {/* Hardware & AI Readiness Pills */}
        <div className="hidden items-center gap-2 xl:flex">
          <div className="flex items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/90 px-3 py-1.5 text-xs">
            <Zap
              className={`h-3.5 w-3.5 ${
                hw?.nvenc_available ? 'text-emerald-400' : 'text-amber-400'
              }`}
            />
            <span className="font-medium text-slate-200">{gpuShort}</span>
            {hw?.nvenc_available && (
              <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-bold text-emerald-300">
                NVENC
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/90 px-3 py-1.5 text-xs">
            <Cpu
              className={`h-3.5 w-3.5 ${
                status?.ollama.online ? 'text-cyan-400' : 'text-slate-500'
              }`}
            />
            <span className="text-slate-300">
              Ollama:{' '}
              <strong className={status?.ollama.online ? 'text-cyan-300' : 'text-slate-400'}>
                {status?.ollama.online
                  ? `${status.ollama.models.length} model`
                  : 'Offline'}
              </strong>
            </span>
          </div>

          <div className="flex items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/90 px-3 py-1.5 text-xs">
            <Sparkles
              className={`h-3.5 w-3.5 ${
                status?.settings.gemini_api_key_set ? 'text-violet-400' : 'text-slate-500'
              }`}
            />
            <span className="text-slate-300">
              Gemini:{' '}
              <strong
                className={
                  status?.settings.gemini_api_key_set ? 'text-violet-300' : 'text-slate-400'
                }
              >
                {status?.settings.gemini_api_key_set ? 'API Ready' : 'Belum diatur'}
              </strong>
            </span>
          </div>
        </div>

        {/* Actions */}
        <div className="flex items-center gap-2">
          {projects.length > 0 && (
            <select
              value={activeProject?.id || ''}
              onChange={(e) => {
                const found = projects.find((p) => p.id === e.target.value) || null
                onSelectProject(found)
              }}
              className="max-w-[200px] truncate rounded-lg border border-slate-700/80 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 outline-none focus:border-cyan-500"
            >
              <option value="">+ Impor Video Baru</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.clips.length} klip)
                </option>
              ))}
            </select>
          )}

          {activeProject && (
            <button
              onClick={() => onSelectProject(null)}
              className="flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-cyan-500/60 hover:text-white"
            >
              <Plus className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Video Baru</span>
            </button>
          )}

          <button
            onClick={onOpenFolder}
            className="flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-emerald-500/60 hover:text-emerald-300"
            title="Buka Folder Export di Windows Explorer"
          >
            <FolderOpen className="h-3.5 w-3.5" />
            <span className="hidden md:inline">Folder Export</span>
          </button>

          <button
            onClick={onOpenSettings}
            className="flex items-center gap-1.5 rounded-lg bg-slate-800 px-3.5 py-2 text-xs font-semibold text-white ring-1 ring-slate-700 transition hover:bg-slate-700"
          >
            <Settings className="h-3.5 w-3.5 text-cyan-400" />
            <span>Pengaturan AI</span>
          </button>
        </div>
      </div>
    </header>
  )
}
