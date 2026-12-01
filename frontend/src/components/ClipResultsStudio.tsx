import { useState } from 'react'
import {
  ArrowDown,
  ArrowUp,
  Check,
  CheckCircle2,
  Copy,
  Download,
  Film,
  Flame,
  FolderOpen,
  Layers,
  Loader2,
  Play,
  Plus,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import { formatTime } from '../api'
import type { ClipCandidate, ClipSegment, TransitionType } from '../types'

interface Props {
  clips: ClipCandidate[]
  videoDuration: number
  rendering: boolean
  onUpdateClip: (
    clipId: string,
    patch: {
      title?: string
      start?: number
      end?: number
      segments?: ClipSegment[]
      transition?: TransitionType
      subtitle_text?: string
    }
  ) => Promise<void>
  onDeleteClip: (clipId: string) => Promise<void>
  onRefineSubtitles: (clipId: string) => Promise<void>
  onAddManualClip: () => Promise<void>
  onBundleClips: (clipIds: string[], transition: TransitionType) => Promise<void>
  onRenderClips: (clipIds?: string[]) => Promise<void>
  onOpenFolder: () => void
}

const ROLE_META: Record<
  ClipSegment['role'],
  { label: string; cls: string; next: ClipSegment['role'] }
> = {
  hook: {
    label: 'HOOK LUCU/HEBOH',
    cls: 'border-amber-400/40 bg-amber-500/20 text-amber-300',
    next: 'highlight',
  },
  highlight: {
    label: 'KLIP KEREN',
    cls: 'border-cyan-400/40 bg-cyan-500/20 text-cyan-300',
    next: 'funny',
  },
  funny: {
    label: 'LUCU / RAGE',
    cls: 'border-fuchsia-400/40 bg-fuchsia-500/20 text-fuchsia-300',
    next: 'hook',
  },
  clip: {
    label: 'KLIP',
    cls: 'border-slate-600 bg-slate-800 text-slate-300',
    next: 'hook',
  },
}

function getClipTotalDuration(clip: ClipCandidate): number {
  if (clip.segments && clip.segments.length > 0) {
    const rawSum = clip.segments.reduce((acc, s) => acc + Math.max(0.5, s.end - s.start), 0)
    const td = clip.transition && clip.transition !== 'cut' ? clip.transition_duration || 0.25 : 0
    return Math.max(1, rawSum - Math.max(0, clip.segments.length - 1) * td)
  }
  return Math.max(0, clip.end - clip.start)
}

export function ClipResultsStudio({
  clips,
  videoDuration,
  rendering,
  onUpdateClip,
  onDeleteClip,
  onRefineSubtitles,
  onAddManualClip,
  onBundleClips,
  onRenderClips,
  onOpenFolder,
}: Props) {
  const [previewClip, setPreviewClip] = useState<ClipCandidate | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [editingSubtitles, setEditingSubtitles] = useState<Record<string, string>>({})
  const [editingSegSubs, setEditingSegSubs] = useState<Record<string, string>>({})
  const [selectedForBundle, setSelectedForBundle] = useState<string[]>([])
  const [bundling, setBundling] = useState(false)
  const [refiningId, setRefiningId] = useState<string | null>(null)

  const handleRefineClick = async (clipId: string) => {
    setRefiningId(clipId)
    try {
      await onRefineSubtitles(clipId)
      // Clear local edit drafts for this clip so fresh bilingual subtitles appear immediately
      setEditingSubtitles((prev) => {
        const copy = { ...prev }
        delete copy[clipId]
        return copy
      })
      setEditingSegSubs((prev) => {
        const copy = { ...prev }
        for (const k of Object.keys(copy)) {
          if (k.startsWith(`${clipId}:`)) delete copy[k]
        }
        return copy
      })
    } finally {
      setRefiningId(null)
    }
  }

  const renderedCount = clips.filter((c) => c.render_status === 'done' && c.rendered_url).length

  const toggleSelect = (id: string) => {
    setSelectedForBundle((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    )
  }

  const handleBundleSelected = async () => {
    if (selectedForBundle.length < 2) return
    setBundling(true)
    try {
      await onBundleClips(selectedForBundle, 'cut')
      setSelectedForBundle([])
    } finally {
      setBundling(false)
    }
  }

  const handleCopyCaption = (clip: ClipCandidate) => {
    const hash = clip.tags.map((t) => `#${t}`).join(' ')
    const text = `${clip.title}\n\n${hash}`
    navigator.clipboard.writeText(text).catch(() => {})
    setCopiedId(clip.id)
    window.setTimeout(() => setCopiedId(null), 1800)
  }

  const updateSegmentList = (clip: ClipCandidate, nextSegs: ClipSegment[]) => {
    onUpdateClip(clip.id, { segments: nextSegs })
  }

  const addSegmentToClip = (clip: ClipCandidate) => {
    const existing: ClipSegment[] =
      clip.segments && clip.segments.length > 0
        ? [...clip.segments]
        : [
            {
              id: `seg_${Date.now()}_0`,
              role: 'hook',
              label: 'HOOK LUCU/HEBOH',
              start: clip.start,
              end: clip.end,
              reason: clip.reason,
              subtitle_words: clip.subtitle_words,
              subtitle_text: clip.subtitle_text,
            },
          ]
    const lastEnd = existing[existing.length - 1]?.end ?? 0
    const nextStart = Math.min(Math.max(0, videoDuration - 5), Number((lastEnd + 2).toFixed(1)))
    const nextEnd = Math.min(videoDuration, Number((nextStart + 12).toFixed(1)))
    existing.push({
      id: `seg_${Date.now()}_${existing.length}`,
      role: 'highlight',
      label: `HIGHLIGHT #${existing.length}`,
      start: nextStart,
      end: nextEnd,
      reason: 'Segmen tambahan',
      subtitle_words: [],
      subtitle_text: '',
    })
    updateSegmentList(clip, existing)
  }

  return (
    <div className="rounded-2xl border border-slate-800 bg-[#0e131e] p-5">
      {/* Studio Action Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-extrabold text-white">
            <Film className="h-4 w-4 text-cyan-400" />
            Hasil Kandidat Video ({clips.length})
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Atur batas waktu, susun urutan Hook + Highlight, rapikan subtitle, atau centang 2+ klip untuk digabung jadi 1 video kompilasi.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {selectedForBundle.length >= 2 && (
            <button
              type="button"
              onClick={handleBundleSelected}
              disabled={bundling || rendering}
              className="flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-fuchsia-500 to-amber-500 px-3.5 py-2 text-xs font-extrabold text-slate-950 shadow-lg shadow-fuchsia-500/20 transition hover:brightness-110 disabled:opacity-40"
            >
              {bundling ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Layers className="h-3.5 w-3.5" />
              )}
              Gabung {selectedForBundle.length} Klip jadi 1 Video (Hook + Keren)
            </button>
          )}

          <button
            type="button"
            onClick={onAddManualClip}
            disabled={rendering}
            className="flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-bold text-slate-200 transition hover:border-cyan-400 hover:text-white disabled:opacity-40"
          >
            <Plus className="h-3.5 w-3.5" />
            Klip Manual
          </button>

          {renderedCount > 0 && (
            <button
              type="button"
              onClick={onOpenFolder}
              className="flex items-center gap-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs font-bold text-emerald-300 transition hover:bg-emerald-500/20"
            >
              <FolderOpen className="h-3.5 w-3.5" />
              Buka Folder ({renderedCount})
            </button>
          )}

          {clips.length > 0 && (
            <button
              type="button"
              onClick={() => onRenderClips([])}
              disabled={rendering}
              className="flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-4 py-2 text-xs font-extrabold text-slate-950 shadow-lg shadow-emerald-500/15 transition hover:brightness-110 disabled:opacity-40"
            >
              {rendering ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              Render Semua Video ({clips.length})
            </button>
          )}
        </div>
      </div>

      {/* Empty State */}
      {clips.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-12 text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-900 text-slate-500">
            <Film className="h-6 w-6" />
          </div>
          <h3 className="mt-3 text-sm font-bold text-slate-200">Belum ada kandidat video</h3>
          <p className="mt-1 max-w-md text-xs text-slate-400">
            Atur <strong>Jumlah Klip dalam 1 Video</strong> (misal <strong>4 Klip = 1 Hook Lucu + 3 Klip Keren</strong>) di panel kanan lalu klik{' '}
            <strong>Cari Momen & Buat Kandidat Klip</strong>.
          </p>
        </div>
      ) : (
        <div className="mt-4 grid gap-4 xl:grid-cols-2">
          {clips.map((clip, idx) => {
            const segments = clip.segments && clip.segments.length > 0 ? clip.segments : null
            const isMulti = Boolean(segments && segments.length > 1)
            const totalDur = getClipTotalDuration(clip)
            const isSelected = selectedForBundle.includes(clip.id)
            const selectOrder = selectedForBundle.indexOf(clip.id)
            const subValue =
              editingSubtitles[clip.id] !== undefined
                ? editingSubtitles[clip.id]
                : clip.subtitle_text

            return (
              <div
                key={clip.id}
                className={`flex flex-col justify-between rounded-2xl border p-4 transition ${
                  isSelected
                    ? 'border-fuchsia-400/70 bg-fuchsia-950/15'
                    : isMulti
                      ? 'border-fuchsia-500/30 bg-slate-950/80 hover:border-fuchsia-400/50'
                      : 'border-slate-800 bg-slate-950/75 hover:border-slate-700'
                }`}
              >
                <div>
                  {/* Card Top Bar */}
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => toggleSelect(clip.id)}
                        className={`flex h-5 min-w-[20px] items-center justify-center rounded border px-1 text-[10px] font-extrabold transition ${
                          isSelected
                            ? 'border-fuchsia-400 bg-fuchsia-500 text-slate-950'
                            : 'border-slate-700 bg-slate-900 text-slate-500 hover:border-fuchsia-400 hover:text-fuchsia-300'
                        }`}
                        title="Centang untuk digabung jadi 1 video kompilasi (urutan klik = urutan klip, klik pertama jadi Hook)"
                      >
                        {isSelected ? (selectOrder === 0 ? 'HOOK' : `#${selectOrder + 1}`) : '+'}
                      </button>

                      <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[10px] font-extrabold text-slate-300">
                        #{idx + 1}
                      </span>

                      {isMulti && segments && (
                        <span className="inline-flex items-center gap-1 rounded-md border border-fuchsia-500/40 bg-fuchsia-500/15 px-2 py-0.5 text-[10px] font-extrabold text-fuchsia-300">
                          <Layers className="h-3 w-3" /> {segments.length} KLIP / VIDEO
                        </span>
                      )}

                      <span className="inline-flex items-center gap-1 rounded-md bg-amber-500/15 px-2 py-0.5 text-[11px] font-extrabold text-amber-300">
                        <Flame className="h-3 w-3" /> {clip.score}/100
                      </span>

                      <span className="font-mono-code rounded-md bg-cyan-500/10 px-2 py-0.5 text-[11px] font-semibold text-cyan-300">
                        {isMulti
                          ? `Total ~${Math.round(totalDur)}d`
                          : `${formatTime(clip.start)} → ${formatTime(clip.end)} (${Math.round(totalDur)}d)`}
                      </span>

                      {clip.render_status === 'done' && (
                        <span className="inline-flex items-center gap-1 rounded-md bg-emerald-500/15 px-2 py-0.5 text-[10px] font-bold text-emerald-300">
                          <CheckCircle2 className="h-3 w-3" /> Siap Upload
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => handleCopyCaption(clip)}
                        className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-cyan-300"
                        title="Salin Judul & Hashtag"
                      >
                        {copiedId === clip.id ? (
                          <Check className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() => onDeleteClip(clip.id)}
                        disabled={rendering}
                        className="rounded-lg p-1.5 text-slate-500 transition hover:bg-rose-950 hover:text-rose-400"
                        title="Hapus Video"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  {/* Editable Title */}
                  <input
                    type="text"
                    defaultValue={clip.title}
                    onBlur={(e) => {
                      const v = e.target.value.trim()
                      if (v && v !== clip.title) {
                        onUpdateClip(clip.id, { title: v })
                      }
                    }}
                    className="mt-2.5 w-full rounded-lg border border-transparent bg-transparent px-1 py-0.5 text-sm font-bold text-white outline-none hover:border-slate-700 focus:border-cyan-500 focus:bg-slate-900"
                  />

                  <p className="mt-1 px-1 text-[11px] leading-relaxed text-slate-400">
                    {clip.reason}
                  </p>

                  {/* Tags */}
                  {clip.tags.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1 px-1">
                      {clip.tags.map((tag) => (
                        <span
                          key={tag}
                          className="rounded bg-slate-900 px-1.5 py-0.5 text-[10px] font-medium text-slate-400"
                        >
                          #{tag}
                        </span>
                      ))}
                    </div>
                  )}

                  {/* MULTI-CLIP STORYBOARD VIEW vs SINGLE-CLIP CONTROLS */}
                  {segments ? (
                    <div className="mt-3 space-y-2 rounded-xl border border-slate-800/90 bg-slate-900/50 p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-fuchsia-300">
                          Susunan Klip dalam Video Ini ({segments.length} segmen)
                        </span>
                        <div className="flex items-center gap-2">
                          <select
                            value={clip.transition || 'cut'}
                            onChange={(e) =>
                              onUpdateClip(clip.id, {
                                transition: e.target.value as TransitionType,
                              })
                            }
                            className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-[10px] font-semibold text-slate-200 outline-none"
                            title="Transisi antar klip"
                          >
                            <option value="cut">Transisi: Hard Cut</option>
                            <option value="fade">Transisi: Fade</option>
                            <option value="flash">Transisi: Flash</option>
                            <option value="slide">Transisi: Slide</option>
                          </select>
                          <button
                            type="button"
                            onClick={() => addSegmentToClip(clip)}
                            className="flex items-center gap-1 rounded-md border border-cyan-500/40 bg-cyan-500/10 px-2 py-1 text-[10px] font-bold text-cyan-300 hover:bg-cyan-500/20"
                          >
                            <Plus className="h-3 w-3" /> Segmen
                          </button>
                        </div>
                      </div>

                      <div className="space-y-2">
                        {segments.map((seg, sIdx) => {
                          const meta = ROLE_META[seg.role] || ROLE_META.highlight
                          const segKey = `${clip.id}:${seg.id}`
                          const segSubVal =
                            editingSegSubs[segKey] !== undefined
                              ? editingSegSubs[segKey]
                              : seg.subtitle_text
                          const segDur = Math.max(0, seg.end - seg.start)

                          return (
                            <div
                              key={seg.id}
                              className="rounded-xl border border-slate-800 bg-slate-950/90 p-2.5"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-1.5">
                                <div className="flex items-center gap-1.5">
                                  <span className="font-mono-code text-[10px] font-bold text-slate-500">
                                    0{sIdx + 1}
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const next = segments.map((x, i) =>
                                        i === sIdx ? { ...x, role: meta.next } : x
                                      )
                                      updateSegmentList(clip, next)
                                    }}
                                    className={`rounded border px-1.5 py-0.5 text-[10px] font-extrabold transition hover:brightness-110 ${meta.cls}`}
                                    title="Klik untuk ganti peran (Hook / Klip Keren / Lucu)"
                                  >
                                    {meta.label}
                                  </button>
                                  <span className="font-mono-code text-[10px] text-slate-400">
                                    {formatTime(seg.start)}–{formatTime(seg.end)} ({Math.round(segDur)}d)
                                  </span>
                                </div>

                                <div className="flex items-center gap-0.5">
                                  <button
                                    type="button"
                                    disabled={sIdx === 0}
                                    onClick={() => {
                                      const copy = [...segments]
                                      ;[copy[sIdx - 1], copy[sIdx]] = [copy[sIdx], copy[sIdx - 1]]
                                      updateSegmentList(clip, copy)
                                    }}
                                    className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white disabled:opacity-25"
                                    title="Geser ke atas"
                                  >
                                    <ArrowUp className="h-3 w-3" />
                                  </button>
                                  <button
                                    type="button"
                                    disabled={sIdx === segments.length - 1}
                                    onClick={() => {
                                      const copy = [...segments]
                                      ;[copy[sIdx + 1], copy[sIdx]] = [copy[sIdx], copy[sIdx + 1]]
                                      updateSegmentList(clip, copy)
                                    }}
                                    className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white disabled:opacity-25"
                                    title="Geser ke bawah"
                                  >
                                    <ArrowDown className="h-3 w-3" />
                                  </button>
                                  {segments.length > 1 && (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        const next = segments.filter((_, i) => i !== sIdx)
                                        updateSegmentList(clip, next)
                                      }}
                                      className="rounded p-1 text-slate-500 hover:bg-rose-950 hover:text-rose-400"
                                      title="Hapus segmen ini"
                                    >
                                      <Trash2 className="h-3 w-3" />
                                    </button>
                                  )}
                                </div>
                              </div>

                              {/* Segment start/end */}
                              <div className="mt-2 grid grid-cols-2 gap-2 text-[11px]">
                                <div className="flex items-center gap-1">
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const next = segments.map((x, i) =>
                                        i === sIdx ? { ...x, start: Math.max(0, x.start - 1) } : x
                                      )
                                      updateSegmentList(clip, next)
                                    }}
                                    className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold text-slate-300 hover:bg-slate-700"
                                  >
                                    -1s
                                  </button>
                                  <input
                                    type="number"
                                    step="0.5"
                                    value={seg.start}
                                    onChange={(e) => {
                                      const v = Number(e.target.value)
                                      const next = segments.map((x, i) =>
                                        i === sIdx ? { ...x, start: v } : x
                                      )
                                      updateSegmentList(clip, next)
                                    }}
                                    className="font-mono-code w-full rounded bg-slate-900 px-1.5 py-0.5 text-center text-[11px] text-white outline-none"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const next = segments.map((x, i) =>
                                        i === sIdx
                                          ? { ...x, start: Math.min(x.end - 1, x.start + 1) }
                                          : x
                                      )
                                      updateSegmentList(clip, next)
                                    }}
                                    className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold text-slate-300 hover:bg-slate-700"
                                  >
                                    +1s
                                  </button>
                                </div>

                                <div className="flex items-center gap-1">
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const next = segments.map((x, i) =>
                                        i === sIdx
                                          ? { ...x, end: Math.max(x.start + 1, x.end - 1) }
                                          : x
                                      )
                                      updateSegmentList(clip, next)
                                    }}
                                    className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold text-slate-300 hover:bg-slate-700"
                                  >
                                    -1s
                                  </button>
                                  <input
                                    type="number"
                                    step="0.5"
                                    value={seg.end}
                                    onChange={(e) => {
                                      const v = Number(e.target.value)
                                      const next = segments.map((x, i) =>
                                        i === sIdx ? { ...x, end: v } : x
                                      )
                                      updateSegmentList(clip, next)
                                    }}
                                    className="font-mono-code w-full rounded bg-slate-900 px-1.5 py-0.5 text-center text-[11px] text-white outline-none"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const next = segments.map((x, i) =>
                                        i === sIdx
                                          ? { ...x, end: Math.min(videoDuration, x.end + 1) }
                                          : x
                                      )
                                      updateSegmentList(clip, next)
                                    }}
                                    className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold text-slate-300 hover:bg-slate-700"
                                  >
                                    +1s
                                  </button>
                                </div>
                              </div>

                              {/* Segment subtitle edit (diff-aligned timing preserved!) */}
                              <div className="mt-2 flex items-center gap-1.5">
                                <input
                                  type="text"
                                  value={segSubVal}
                                  onChange={(e) =>
                                    setEditingSegSubs((prev) => ({
                                      ...prev,
                                      [segKey]: e.target.value,
                                    }))
                                  }
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') {
                                      e.currentTarget.blur()
                                    }
                                  }}
                                  onBlur={async () => {
                                    if (
                                      editingSegSubs[segKey] !== undefined &&
                                      editingSegSubs[segKey] !== seg.subtitle_text
                                    ) {
                                      const val = editingSegSubs[segKey]
                                      const next = segments.map((x, i) =>
                                        i === sIdx ? { ...x, subtitle_text: val } : x
                                      )
                                      await updateSegmentList(clip, next)
                                      setEditingSegSubs((prev) => {
                                        const copy = { ...prev }
                                        delete copy[segKey]
                                        return copy
                                      })
                                    }
                                  }}
                                  placeholder="Teks subtitle segmen ini (Enter untuk simpan)..."
                                  className="flex-1 rounded-lg border border-slate-800 bg-slate-900/70 px-2.5 py-1.5 text-[11px] text-slate-200 placeholder-slate-600 outline-none focus:border-amber-400"
                                />
                                {editingSegSubs[segKey] !== undefined &&
                                  editingSegSubs[segKey] !== seg.subtitle_text && (
                                    <button
                                      type="button"
                                      onMouseDown={(e) => e.preventDefault()}
                                      onClick={async () => {
                                        const val = editingSegSubs[segKey]
                                        const next = segments.map((x, i) =>
                                          i === sIdx ? { ...x, subtitle_text: val } : x
                                        )
                                        await updateSegmentList(clip, next)
                                        setEditingSegSubs((prev) => {
                                          const copy = { ...prev }
                                          delete copy[segKey]
                                          return copy
                                        })
                                      }}
                                      className="rounded-lg bg-amber-400 px-2 py-1.5 text-[10px] font-extrabold text-slate-950 hover:bg-amber-300"
                                    >
                                      Simpan
                                    </button>
                                  )}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  ) : (
                    <>
                      {/* Single-Clip Start / End Fine-Tune */}
                      <div className="mt-3 grid grid-cols-2 gap-2.5 rounded-xl border border-slate-800/80 bg-slate-900/60 p-2.5 text-xs">
                        <div>
                          <span className="block text-[10px] font-semibold uppercase text-slate-400">
                            Mulai (detik)
                          </span>
                          <div className="mt-1 flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() =>
                                onUpdateClip(clip.id, { start: Math.max(0, clip.start - 1) })
                              }
                              className="rounded bg-slate-800 px-2 py-1 text-[11px] font-bold text-slate-300 hover:bg-slate-700"
                            >
                              -1s
                            </button>
                            <input
                              type="number"
                              step="0.5"
                              min={0}
                              max={Math.max(0, clip.end - 1)}
                              value={clip.start}
                              onChange={(e) =>
                                onUpdateClip(clip.id, { start: Number(e.target.value) })
                              }
                              className="font-mono-code w-full rounded bg-slate-950 px-2 py-1 text-center text-xs text-white outline-none"
                            />
                            <button
                              type="button"
                              onClick={() =>
                                onUpdateClip(clip.id, {
                                  start: Math.min(clip.end - 1, clip.start + 1),
                                })
                              }
                              className="rounded bg-slate-800 px-2 py-1 text-[11px] font-bold text-slate-300 hover:bg-slate-700"
                            >
                              +1s
                            </button>
                          </div>
                        </div>

                        <div>
                          <span className="block text-[10px] font-semibold uppercase text-slate-400">
                            Selesai (detik)
                          </span>
                          <div className="mt-1 flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() =>
                                onUpdateClip(clip.id, {
                                  end: Math.max(clip.start + 1, clip.end - 1),
                                })
                              }
                              className="rounded bg-slate-800 px-2 py-1 text-[11px] font-bold text-slate-300 hover:bg-slate-700"
                            >
                              -1s
                            </button>
                            <input
                              type="number"
                              step="0.5"
                              min={clip.start + 1}
                              max={videoDuration}
                              value={clip.end}
                              onChange={(e) =>
                                onUpdateClip(clip.id, { end: Number(e.target.value) })
                              }
                              className="font-mono-code w-full rounded bg-slate-950 px-2 py-1 text-center text-xs text-white outline-none"
                            />
                            <button
                              type="button"
                              onClick={() =>
                                onUpdateClip(clip.id, {
                                  end: Math.min(videoDuration, clip.end + 1),
                                })
                              }
                              className="rounded bg-slate-800 px-2 py-1 text-[11px] font-bold text-slate-300 hover:bg-slate-700"
                            >
                              +1s
                            </button>
                          </div>
                        </div>
                      </div>

                      {/* Single-Clip Editable Subtitle Box + Convert to Multi-Clip shortcut */}
                      <div className="mt-3">
                        <div className="mb-1 flex items-center justify-between text-[10px] font-semibold uppercase text-slate-400">
                          <span>Teks Subtitle Klip (bisa diedit sebelum render)</span>
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => addSegmentToClip(clip)}
                              className="rounded border border-fuchsia-500/40 bg-fuchsia-500/10 px-1.5 py-0.5 text-[10px] font-bold text-fuchsia-300 hover:bg-fuchsia-500/20"
                            >
                              + Jadikan Multi-Klip
                            </button>
                            {editingSubtitles[clip.id] !== undefined &&
                              editingSubtitles[clip.id] !== clip.subtitle_text && (
                                <button
                                  type="button"
                                  onClick={async () => {
                                    await onUpdateClip(clip.id, {
                                      subtitle_text: editingSubtitles[clip.id],
                                    })
                                    setEditingSubtitles((prev) => {
                                      const copy = { ...prev }
                                      delete copy[clip.id]
                                      return copy
                                    })
                                  }}
                                  className="rounded bg-cyan-500 px-2 py-0.5 text-[10px] font-bold text-slate-950"
                                >
                                  Simpan Teks
                                </button>
                              )}
                          </div>
                        </div>
                        <textarea
                          rows={2}
                          value={subValue}
                          onChange={(e) =>
                            setEditingSubtitles((prev) => ({
                              ...prev,
                              [clip.id]: e.target.value,
                            }))
                          }
                          onBlur={() => {
                            if (
                              editingSubtitles[clip.id] !== undefined &&
                              editingSubtitles[clip.id] !== clip.subtitle_text
                            ) {
                              onUpdateClip(clip.id, { subtitle_text: editingSubtitles[clip.id] })
                            }
                          }}
                          placeholder="Belum ada teks dialog di segmen ini (atau ketik caption custom)..."
                          className="w-full resize-none rounded-xl border border-slate-800 bg-slate-900/70 px-3 py-2 text-xs text-slate-200 placeholder-slate-600 outline-none focus:border-amber-400"
                        />
                      </div>
                    </>
                  )}

                  {clip.render_error && (
                    <div className="mt-2 rounded-lg border border-rose-500/40 bg-rose-950/40 px-2.5 py-1.5 text-[11px] text-rose-300">
                      Error render: {clip.render_error}
                    </div>
                  )}
                </div>

                {/* Card Footer Actions */}
                <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-3">
                  <button
                    type="button"
                    onClick={() => handleRefineClick(clip.id)}
                    disabled={rendering || refiningId !== null}
                    title="Dengarkan audio klip ini via Gemini untuk subtitle Indo + English super akurat & sinkron"
                    className="flex items-center justify-center gap-1.5 rounded-xl border border-violet-500/40 bg-violet-500/15 px-3 py-2 text-xs font-bold text-violet-200 transition hover:bg-violet-500/25 disabled:opacity-40"
                  >
                    {refiningId === clip.id ? (
                      <>
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        <span>Sync AI...</span>
                      </>
                    ) : (
                      <>
                        <Sparkles className="h-3.5 w-3.5 text-violet-300" />
                        <span>Subtitle AI (Indo+EN)</span>
                      </>
                    )}
                  </button>

                  <button
                    type="button"
                    onClick={() => onRenderClips([clip.id])}
                    disabled={rendering || refiningId === clip.id}
                    className="flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-slate-800 px-3 py-2 text-xs font-bold text-white transition hover:bg-cyan-500 hover:text-slate-950 disabled:opacity-40"
                  >
                    {clip.render_status === 'rendering' ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5" />
                    )}
                    {clip.render_status === 'done'
                      ? 'Render Ulang'
                      : isMulti
                        ? `Render Video (${segments?.length} Klip)`
                        : 'Render Klip'}
                  </button>

                  {clip.rendered_url && (
                    <>
                      <button
                        type="button"
                        onClick={() => setPreviewClip(clip)}
                        className="flex items-center gap-1.5 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-extrabold text-slate-950 transition hover:brightness-110"
                      >
                        <Play className="h-3.5 w-3.5 fill-current" />
                        Tonton 9:16
                      </button>

                      <a
                        href={clip.rendered_url}
                        download={clip.rendered_filename || `${clip.id}.mp4`}
                        className="flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-bold text-slate-200 transition hover:border-emerald-400 hover:text-emerald-300"
                        title="Download MP4"
                      >
                        <Download className="h-3.5 w-3.5" />
                      </a>
                    </>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* Vertical 9:16 Video Preview Modal */}
      {previewClip && previewClip.rendered_url && (
        <div
          onClick={() => setPreviewClip(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4 backdrop-blur-sm"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="flex max-h-[92vh] w-full max-w-md flex-col overflow-hidden rounded-3xl border border-slate-700 bg-[#0d121d] shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3.5">
              <div className="min-w-0 pr-3">
                <h3 className="truncate text-sm font-bold text-white">{previewClip.title}</h3>
                <p className="text-[11px] text-emerald-400">
                  1080×1920 MP4 • Siap Upload ke TikTok / Shorts / Reels
                </p>
              </div>
              <button
                onClick={() => setPreviewClip(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="flex flex-1 items-center justify-center bg-black p-3">
              <video
                key={previewClip.rendered_url}
                src={previewClip.rendered_url}
                controls
                autoPlay
                playsInline
                className="max-h-[70vh] rounded-2xl border border-slate-800 shadow-xl"
              />
            </div>

            <div className="flex items-center justify-between gap-2 border-t border-slate-800 px-5 py-3.5">
              <button
                type="button"
                onClick={() => handleCopyCaption(previewClip)}
                className="flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-bold text-slate-200 hover:border-cyan-400"
              >
                <Copy className="h-3.5 w-3.5" />
                Salin Caption
              </button>
              <a
                href={previewClip.rendered_url}
                download={previewClip.rendered_filename || `${previewClip.id}.mp4`}
                className="flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-emerald-500 px-4 py-2 text-xs font-extrabold text-slate-950"
              >
                <Download className="h-3.5 w-3.5" />
                Download MP4
              </a>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
