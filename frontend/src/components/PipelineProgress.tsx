import { useState } from 'react'
import { CheckCircle2, ChevronDown, ChevronUp, Loader2, Terminal, XCircle } from 'lucide-react'
import type { JobState } from '../types'

interface Props {
  job: JobState
}

export function PipelineProgress({ job }: Props) {
  const [showLogs, setShowLogs] = useState(false)
  const isDone = job.status === 'completed'
  const isFailed = job.status === 'failed'

  return (
    <div
      className={`rounded-2xl border p-4 transition ${
        isFailed
          ? 'border-rose-500/40 bg-rose-950/30'
          : isDone
            ? 'border-emerald-500/40 bg-emerald-950/25'
            : 'border-cyan-500/35 bg-[#0d1524]'
      }`}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          {isFailed ? (
            <XCircle className="h-5 w-5 text-rose-400" />
          ) : isDone ? (
            <CheckCircle2 className="h-5 w-5 text-emerald-400" />
          ) : (
            <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
          )}
          <div>
            <div className="text-xs font-bold text-white">{job.stage}</div>
            {job.message && <div className="text-[11px] text-slate-400">{job.message}</div>}
          </div>
        </div>

        <div className="flex items-center gap-3">
          <span className="font-mono-code text-sm font-bold text-cyan-300">
            {Math.round(job.progress)}%
          </span>
          {job.logs.length > 0 && (
            <button
              type="button"
              onClick={() => setShowLogs((v) => !v)}
              className="flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-300 hover:text-white"
            >
              <Terminal className="h-3 w-3" />
              Log
              {showLogs ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
            </button>
          )}
        </div>
      </div>

      {/* Progress bar */}
      <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-800/90">
        <div
          className={`h-full rounded-full transition-all duration-300 ${
            isFailed
              ? 'bg-rose-500'
              : isDone
                ? 'bg-emerald-400'
                : 'bg-gradient-to-r from-cyan-400 via-teal-400 to-emerald-400'
          }`}
          style={{ width: `${Math.max(2, Math.min(100, job.progress))}%` }}
        />
      </div>

      {job.error && (
        <div className="mt-3 rounded-lg border border-rose-500/30 bg-rose-950/50 px-3 py-2 text-xs text-rose-200">
          {job.error}
        </div>
      )}

      {showLogs && job.logs.length > 0 && (
        <div className="font-mono-code mt-3 max-h-40 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/90 p-3 text-[11px] leading-relaxed text-slate-300">
          {job.logs.map((line, i) => (
            <div key={i} className="whitespace-pre-wrap">
              <span className="mr-2 text-slate-600">{String(i + 1).padStart(2, '0')}</span>
              {line}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
