import { useEffect, useRef, useState } from 'react'
import {
  CheckCircle2,
  Cpu,
  Flame,
  Gamepad2,
  KeyRound,
  Link2,
  Loader2,
  Plus,
  RefreshCw,
  Sliders,
  Sparkles,
  Trash2,
  UploadCloud,
  Wand2,
  X,
} from 'lucide-react'
import { api } from '../api'
import type { AnalysisConfig, StyleBlueprint, SystemStatus } from '../types'

interface Props {
  config: AnalysisConfig
  status: SystemStatus | null
  busy: boolean
  hasCachedTranscript: boolean
  onChange: (next: AnalysisConfig) => void
  onStartAnalyze: () => void
  onOpenSettings: () => void
  onRefreshStatus: () => void
}

const QUICK_PROMPTS = [
  { label: 'Clutch 1vX', text: 'clutch 1v2 1v3 1v4 menegangkan' },
  { label: 'Ace / Multi-Kill', text: 'ace atau multi-kill cepat di killfeed' },
  { label: 'Headshot Flick', text: 'headshot one tap atau flick aim gila' },
  { label: 'Momen Ngakak', text: 'momen lucu, ketawa ngakak, komedi tim' },
  { label: 'Panik / Rage', text: 'teriak panik, jumpscare, atau momen rage kocak' },
  { label: 'Fail Lucu', text: 'blunder atau fail kocak yang bikin ketawa' },
]

export function ClipControlPanel({
  config,
  status,
  busy,
  hasCachedTranscript,
  onChange,
  onStartAnalyze,
  onOpenSettings,
  onRefreshStatus,
}: Props) {
  const ollamaModels = status?.ollama.models || []
  const geminiReady = Boolean(status?.settings.gemini_api_key_set)

  // TikTok Style Reference Blueprints state
  const [styles, setStyles] = useState<StyleBlueprint[]>([])
  const [showStyleUpload, setShowStyleUpload] = useState(false)
  const [styleInputMode, setStyleInputMode] = useState<'link' | 'upload'>('link')
  const [refName, setRefName] = useState('')
  const [refUrlsText, setRefUrlsText] = useState('')
  const [refFiles, setRefFiles] = useState<File[]>([])
  const [learningStyle, setLearningStyle] = useState(false)
  const [styleError, setStyleError] = useState<string | null>(null)
  const refInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    api
      .listStyles()
      .then((res) => setStyles(res.styles || []))
      .catch(() => {})
  }, [])

  const activeStyle = styles.find((s) => s.id === config.style_reference_id) || null

  const parsedRefUrls = refUrlsText
    .split(/[\n,]+/)
    .map((u) => u.trim())
    .filter((u) => u.startsWith('http://') || u.startsWith('https://'))
    .slice(0, 3)

  const handleLearnStyle = async () => {
    const targetName = refName.trim() || `Standar TikTok #${styles.length + 1}`
    if (styleInputMode === 'link' && parsedRefUrls.length === 0) {
      setStyleError('Masukkan minimal 1 link TikTok / YouTube Shorts yang valid (diawali https://).')
      return
    }
    if (styleInputMode === 'upload' && refFiles.length === 0) return

    setStyleError(null)
    setLearningStyle(true)
    try {
      const res =
        styleInputMode === 'link'
          ? await api.analyzeStyleUrls(targetName, parsedRefUrls)
          : await api.analyzeStyleReference(targetName, refFiles)
      const created = res.style
      setStyles((prev) => [created, ...prev])
      onChange({
        ...config,
        style_reference_id: created.id,
        min_duration: created.recommended_min_duration || config.min_duration,
        max_duration: created.recommended_max_duration || config.max_duration,
      })
      setRefName('')
      setRefUrlsText('')
      setRefFiles([])
      setShowStyleUpload(false)
    } catch (e: any) {
      setStyleError(e.message || 'Gagal mempelajari video referensi.')
    } finally {
      setLearningStyle(false)
    }
  }

  const handleDeleteStyle = async (id: string) => {
    try {
      await api.deleteStyle(id)
      setStyles((prev) => prev.filter((s) => s.id !== id))
      if (config.style_reference_id === id) {
        onChange({ ...config, style_reference_id: null })
      }
    } catch {}
  }

  const appendChip = (phrase: string) => {
    const cur = config.prompt.trim()
    if (cur.toLowerCase().includes(phrase.toLowerCase())) return
    onChange({
      ...config,
      prompt: cur ? `${cur}, ${phrase}` : `Cari momen ${phrase}`,
    })
  }

  return (
    <div className="space-y-4 rounded-2xl border border-slate-800 bg-[#0e131e] p-5">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 text-sm font-extrabold text-white">
          <Sliders className="h-4 w-4 text-emerald-400" />
          Panel Kontrol AI & Pencarian Klip
        </h2>
      </div>

      {/* Dual AI Engine Selector */}
      <div className="space-y-2.5">
        <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-400">
          Pilih Mesin AI Pemotong
        </label>
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={() =>
              onChange({
                ...config,
                ai_provider: 'local',
                model_name:
                  ollamaModels[0]?.name || status?.settings.ollama_model || 'qwen2.5:7b',
              })
            }
            className={`flex flex-col items-start rounded-xl border p-3 text-left transition ${
              config.ai_provider === 'local'
                ? 'border-cyan-400 bg-cyan-500/15 text-white shadow-sm shadow-cyan-500/15'
                : 'border-slate-800 bg-slate-950/70 text-slate-400 hover:border-slate-600'
            }`}
          >
            <div className="flex w-full items-center justify-between">
              <Cpu className="h-4 w-4 text-cyan-400" />
              <span
                className={`h-2 w-2 rounded-full ${
                  status?.ollama.online ? 'bg-emerald-400' : 'bg-slate-600'
                }`}
              />
            </div>
            <span className="mt-2 text-xs font-bold">AI Lokal (Ollama)</span>
            <span className="text-[10px] opacity-80">Gratis • 100% Offline PC</span>
          </button>

          <button
            type="button"
            onClick={() =>
              onChange({
                ...config,
                ai_provider: 'gemini',
                model_name: status?.settings.gemini_model || 'gemini-3.8-flash',
              })
            }
            className={`flex flex-col items-start rounded-xl border p-3 text-left transition ${
              config.ai_provider === 'gemini'
                ? 'border-violet-400 bg-violet-500/15 text-white shadow-sm shadow-violet-500/15'
                : 'border-slate-800 bg-slate-950/70 text-slate-400 hover:border-slate-600'
            }`}
          >
            <div className="flex w-full items-center justify-between">
              <Sparkles className="h-4 w-4 text-violet-400" />
              <span
                className={`h-2 w-2 rounded-full ${
                  geminiReady ? 'bg-emerald-400' : 'bg-amber-400'
                }`}
              />
            </div>
            <span className="mt-2 text-xs font-bold">Gemini API</span>
            <span className="text-[10px] opacity-80">Multimodal • Lihat Frame</span>
          </button>
        </div>

        {/* Engine-specific Model Selector */}
        {config.ai_provider === 'local' ? (
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[11px] font-semibold text-slate-300">Model Ollama</span>
              <button
                type="button"
                onClick={onRefreshStatus}
                className="flex items-center gap-1 text-[10px] font-semibold text-cyan-400 hover:text-cyan-300"
              >
                <RefreshCw className="h-3 w-3" /> Refresh
              </button>
            </div>
            {ollamaModels.length > 0 ? (
              <select
                value={config.model_name}
                onChange={(e) => onChange({ ...config, model_name: e.target.value })}
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs text-white outline-none focus:border-cyan-400"
              >
                {ollamaModels.map((m) => (
                  <option key={m.name} value={m.name}>
                    {m.name} ({m.size_gb} GB{m.vision ? ' • VISION' : ''})
                  </option>
                ))}
              </select>
            ) : (
              <div className="space-y-1.5">
                <input
                  type="text"
                  value={config.model_name}
                  onChange={(e) => onChange({ ...config, model_name: e.target.value })}
                  placeholder="misal: qwen2.5:7b atau gemma3:4b"
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs text-white outline-none focus:border-cyan-400"
                />
                <p className="text-[10px] text-amber-300/90">
                  {status?.ollama.online
                    ? 'Belum ada model terpasang. Jalankan "ollama pull qwen2.5:7b" di terminal.'
                    : 'Ollama sedang offline. Buka aplikasi Ollama di Windows terlebih dahulu.'}
                </p>
              </div>
            )}
          </div>
        ) : (
          <div className="rounded-xl border border-violet-500/25 bg-violet-950/15 p-3">
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[11px] font-semibold text-violet-200">Model Gemini</span>
              <button
                type="button"
                onClick={onOpenSettings}
                className="flex items-center gap-1 text-[10px] font-bold text-violet-300 hover:text-white"
              >
                <KeyRound className="h-3 w-3" />
                {geminiReady ? 'Ubah API Key' : 'Isi API Key'}
              </button>
            </div>
            <select
              value={config.model_name || status?.settings.gemini_model || 'gemini-3.8-flash'}
              onChange={(e) => onChange({ ...config, model_name: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs text-white outline-none focus:border-violet-400"
            >
              {Array.from(
                new Set([
                  status?.settings.gemini_model || 'gemini-3.8-flash',
                  'gemini-3.8-flash',
                  'gemini-3.8-pro',
                  'gemini-3.5-flash',
                  'gemini-3.5-pro',
                ])
              ).map((m) => (
                <option key={m} value={m}>
                  {m}
                  {m === 'gemini-3.8-flash' ? ' (Direkomendasikan — Cepat + Multimodal)' : ''}
                </option>
              ))}
            </select>
            {!geminiReady && (
              <p className="mt-1.5 text-[10px] text-amber-300">
                API Key Gemini belum diatur — klik <strong>Isi API Key</strong> di atas.
              </p>
            )}
          </div>
        )}
      </div>

      {/* Game Preset */}
      <div>
        <label className="mb-1.5 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-400">
          <Gamepad2 className="h-3.5 w-3.5 text-cyan-400" />
          Jenis Game
        </label>
        <div className="grid grid-cols-2 gap-1.5 text-xs">
          {[
            { id: 'valorant', label: 'Valorant' },
            { id: 'cs2', label: 'CS2 / CS:GO' },
            { id: 'apex', label: 'Apex Legends' },
            { id: 'general', label: 'Gaming Umum' },
          ].map((g) => (
            <button
              key={g.id}
              type="button"
              onClick={() => onChange({ ...config, game: g.id as AnalysisConfig['game'] })}
              className={`rounded-lg border px-2.5 py-2 font-bold transition ${
                config.game === g.id
                  ? 'border-emerald-400 bg-emerald-500/15 text-emerald-200'
                  : 'border-slate-800 bg-slate-950 text-slate-400 hover:border-slate-600 hover:text-white'
              }`}
            >
              {g.label}
            </button>
          ))}
        </div>
      </div>

      {/* TikTok Style Reference Benchmark */}
      <div className="space-y-2.5 rounded-xl border border-amber-500/25 bg-amber-950/10 p-3.5">
        <div className="flex items-center justify-between gap-2">
          <label className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-amber-300">
            <Sparkles className="h-3.5 w-3.5 text-amber-400" />
            Standar Referensi TikTok
          </label>
          <button
            type="button"
            onClick={() => {
              setShowStyleUpload((v) => !v)
              setStyleError(null)
            }}
            className="flex items-center gap-1 rounded-lg border border-amber-400/40 bg-amber-500/15 px-2 py-1 text-[10px] font-bold text-amber-200 transition hover:bg-amber-500/25"
          >
            {showStyleUpload ? <X className="h-3 w-3" /> : <Plus className="h-3 w-3" />}
            {showStyleUpload ? 'Tutup' : 'Tambah Standar'}
          </button>
        </div>

        <p className="text-[10px] leading-relaxed text-slate-400">
          Tempel 1–3 link TikTok/Shorts atau upload video favoritmu agar AI menonton & meniru standar pacing, timing cut, dan tipe momennya.
        </p>

        {/* Active style selector */}
        <div className="flex items-center gap-1.5">
          <select
            value={config.style_reference_id || ''}
            onChange={(e) => {
              const id = e.target.value || null
              const found = styles.find((s) => s.id === id)
              onChange({
                ...config,
                style_reference_id: id,
                ...(found
                  ? {
                      min_duration: found.recommended_min_duration || config.min_duration,
                      max_duration: found.recommended_max_duration || config.max_duration,
                    }
                  : {}),
              })
            }}
            className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs text-white outline-none focus:border-amber-400"
          >
            <option value="">Standar Bawaan Gaming Pro (Anti-Spectate)</option>
            {styles.map((s) => (
              <option key={s.id} value={s.id}>
                ★ {s.name} ({s.target_clip_duration})
              </option>
            ))}
          </select>
          {activeStyle && (
            <button
              type="button"
              onClick={() => handleDeleteStyle(activeStyle.id)}
              title="Hapus preset standar ini"
              className="rounded-lg border border-slate-700 bg-slate-900 p-2 text-slate-400 transition hover:border-rose-500/60 hover:text-rose-400"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        {/* Link / Uploader drawer */}
        {showStyleUpload && (
          <div className="space-y-2.5 rounded-xl border border-amber-500/30 bg-slate-950/80 p-3">
            {/* Mode Switcher: Link vs Upload */}
            <div className="grid grid-cols-2 gap-1.5 rounded-lg bg-slate-900 p-1 text-[11px]">
              <button
                type="button"
                onClick={() => {
                  setStyleInputMode('link')
                  setStyleError(null)
                }}
                className={`flex items-center justify-center gap-1.5 rounded-md py-1.5 font-bold transition ${
                  styleInputMode === 'link'
                    ? 'bg-amber-400 text-slate-950'
                    : 'text-slate-400 hover:text-white'
                }`}
              >
                <Link2 className="h-3.5 w-3.5" />
                Pakai Link
              </button>
              <button
                type="button"
                onClick={() => {
                  setStyleInputMode('upload')
                  setStyleError(null)
                }}
                className={`flex items-center justify-center gap-1.5 rounded-md py-1.5 font-bold transition ${
                  styleInputMode === 'upload'
                    ? 'bg-amber-400 text-slate-950'
                    : 'text-slate-400 hover:text-white'
                }`}
              >
                <UploadCloud className="h-3.5 w-3.5" />
                Upload File
              </button>
            </div>

            <input
              type="text"
              value={refName}
              onChange={(e) => setRefName(e.target.value)}
              placeholder="Nama Standar (misal: Standar Valorant TikTok Gue)"
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-amber-400"
            />

            {styleInputMode === 'link' ? (
              <div className="space-y-1">
                <textarea
                  rows={3}
                  value={refUrlsText}
                  onChange={(e) => {
                    setRefUrlsText(e.target.value)
                    setStyleError(null)
                  }}
                  disabled={learningStyle}
                  placeholder={`Tempel 1–3 link TikTok / YouTube Shorts / Reels (1 link per baris):\nhttps://vt.tiktok.com/...\nhttps://www.tiktok.com/@.../video/...`}
                  className="w-full resize-none rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 text-[11px] leading-relaxed text-white placeholder-slate-500 outline-none focus:border-amber-400"
                />
                <p className="text-[10px] text-slate-400">
                  Terdeteksi: <strong className="text-amber-300">{parsedRefUrls.length}/3</strong> link valid (TikTok, YT Shorts, Reels).
                </p>
              </div>
            ) : (
              <>
                <input
                  ref={refInputRef}
                  type="file"
                  multiple
                  accept="video/*,.mp4,.mov,.mkv,.webm"
                  className="hidden"
                  onChange={(e) => {
                    const list = Array.from(e.target.files || []).slice(0, 3)
                    setRefFiles(list)
                    setStyleError(null)
                  }}
                />
                <button
                  type="button"
                  onClick={() => refInputRef.current?.click()}
                  disabled={learningStyle}
                  className="flex w-full items-center justify-center gap-2 rounded-lg border border-dashed border-slate-600 bg-slate-900/80 px-3 py-2.5 text-xs font-semibold text-slate-200 transition hover:border-amber-400 hover:text-amber-200"
                >
                  <UploadCloud className="h-4 w-4 text-amber-400" />
                  {refFiles.length > 0
                    ? `${refFiles.length} video dipilih: ${refFiles.map((f) => f.name).join(', ').slice(0, 42)}`
                    : 'Pilih 1–3 Video Contoh Klip TikTok (.mp4/.mov)'}
                </button>
              </>
            )}

            {styleError && <p className="text-[11px] text-rose-400">{styleError}</p>}

            <button
              type="button"
              onClick={handleLearnStyle}
              disabled={
                learningStyle ||
                !geminiReady ||
                (styleInputMode === 'link' ? parsedRefUrls.length === 0 : refFiles.length === 0)
              }
              className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-gradient-to-r from-amber-400 to-orange-500 px-3 py-2 text-xs font-extrabold text-slate-950 transition hover:brightness-110 disabled:opacity-40"
            >
              {learningStyle ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>
                    {styleInputMode === 'link'
                      ? 'Mengunduh link & Gemini mempelajari standar...'
                      : 'Gemini sedang menonton & mempelajari standar...'}
                  </span>
                </>
              ) : (
                <>
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>Pelajari & Simpan Standar TikTok</span>
                </>
              )}
            </button>
            {!geminiReady && (
              <p className="text-[10px] text-amber-300">
                *Butuh Gemini API Key di Pengaturan AI agar AI bisa menonton video referensi.
              </p>
            )}
          </div>
        )}

        {/* Active Blueprint Preview */}
        {activeStyle && !showStyleUpload && (
          <div className="space-y-1.5 rounded-lg border border-amber-500/20 bg-slate-950/70 p-2.5 text-[10px] text-slate-300">
            <div className="flex items-center gap-1 font-bold text-amber-300">
              <CheckCircle2 className="h-3 w-3 shrink-0" />
              <span>Aktif: {activeStyle.name}</span>
            </div>
            <p className="text-slate-400">{activeStyle.summary}</p>
            {activeStyle.pacing_rules && (
              <p className="text-slate-300">
                <strong className="text-amber-200">Pacing:</strong> {activeStyle.pacing_rules}
              </p>
            )}
            {activeStyle.moment_criteria.length > 0 && (
              <div className="flex flex-wrap gap-1 pt-0.5">
                {activeStyle.moment_criteria.slice(0, 3).map((c, idx) => (
                  <span
                    key={idx}
                    className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[9px] text-amber-200"
                  >
                    ✓ {c}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Moment Reference Prompt */}
      <div>
        <label className="mb-1.5 block text-[11px] font-bold uppercase tracking-wider text-slate-400">
          Referensi Momen yang Dicari
        </label>
        <textarea
          rows={3}
          value={config.prompt}
          onChange={(e) => onChange({ ...config, prompt: e.target.value })}
          placeholder="Ketik momen spesifik yang ingin dicari, misal: clutch 1v3, headshot flick, atau momen ketawa ngakak bareng teman..."
          className="w-full resize-none rounded-xl border border-slate-700 bg-slate-950 p-3 text-xs leading-relaxed text-white placeholder-slate-500 outline-none focus:border-cyan-400"
        />
        <div className="mt-2 flex flex-wrap gap-1.5">
          {QUICK_PROMPTS.map((chip) => (
            <button
              key={chip.label}
              type="button"
              onClick={() => appendChip(chip.text)}
              className="rounded-full border border-slate-700/90 bg-slate-900 px-2.5 py-1 text-[10px] font-semibold text-slate-300 transition hover:border-cyan-400 hover:text-cyan-200"
            >
              + {chip.label}
            </button>
          ))}
        </div>
      </div>

      {/* Clip Count, Multi-Clip Compilation & Duration Controls */}
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
        {/* Clips per 1 Video selector (Hook + Highlights) */}
        <div>
          <div className="mb-1.5 flex items-center justify-between text-xs">
            <span className="font-semibold text-slate-200">Jumlah Klip dalam 1 Video</span>
            <span className="font-mono-code rounded bg-fuchsia-500/15 px-2 py-0.5 font-bold text-fuchsia-300">
              {config.clips_per_video === 1
                ? '1 klip (Single)'
                : `${config.clips_per_video} klip / video`}
            </span>
          </div>

          <div className="grid grid-cols-5 gap-1 text-[11px]">
            {[
              { n: 1, label: '1 Single' },
              { n: 2, label: '2 Klip' },
              { n: 3, label: '3 (1+2)' },
              { n: 4, label: '4 (1+3)' },
              { n: 5, label: '5 (1+4)' },
            ].map((opt) => (
              <button
                key={opt.n}
                type="button"
                onClick={() => onChange({ ...config, clips_per_video: opt.n })}
                className={`rounded-lg border py-1.5 font-bold transition ${
                  config.clips_per_video === opt.n
                    ? 'border-fuchsia-400 bg-fuchsia-500/20 text-fuchsia-200'
                    : 'border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-600 hover:text-white'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <input
            type="range"
            min={1}
            max={8}
            step={1}
            value={config.clips_per_video}
            onChange={(e) => onChange({ ...config, clips_per_video: Number(e.target.value) })}
            className="mt-2 h-1.5 w-full accent-fuchsia-400"
          />
        </div>

        {/* Multi-Clip Structure & Transition Options (shown when clips_per_video > 1) */}
        {config.clips_per_video > 1 && (
          <div className="space-y-2.5 rounded-xl border border-fuchsia-500/25 bg-fuchsia-950/15 p-3">
            <div>
              <label className="mb-1 block text-[10px] font-bold uppercase tracking-wider text-fuchsia-300">
                Struktur Alur Video
              </label>
              <select
                value={config.compilation_structure}
                onChange={(e) =>
                  onChange({
                    ...config,
                    compilation_structure: e.target
                      .value as AnalysisConfig['compilation_structure'],
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-white outline-none focus:border-fuchsia-400"
              >
                <option value="hook_then_highlights">
                  Hook Lucu/Heboh → {config.clips_per_video - 1} Klip Keren (Clutch/Flick/Kill)
                </option>
                <option value="highlights_only">
                  Semua {config.clips_per_video} Klip Keren (Montage Murni)
                </option>
                <option value="funny_compilation">
                  Kompilasi {config.clips_per_video} Momen Lucu / Rage / Kocak
                </option>
              </select>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="mb-1 block text-[10px] font-bold uppercase text-slate-400">
                  Transisi Antar Klip
                </label>
                <select
                  value={config.transition}
                  onChange={(e) =>
                    onChange({
                      ...config,
                      transition: e.target.value as AnalysisConfig['transition'],
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-white outline-none focus:border-fuchsia-400"
                >
                  <option value="cut">Hard Cut (Cepat Ala TikTok)</option>
                  <option value="fade">Fade Hitam (0.25s)</option>
                  <option value="flash">Flash Putih (0.25s)</option>
                  <option value="slide">Slide Cepat (0.25s)</option>
                </select>
              </div>

              <div>
                <div className="mb-1 flex justify-between text-[10px] font-bold uppercase text-slate-400">
                  <span>Maks Hook</span>
                  <span className="font-mono-code text-amber-300">{config.hook_max_duration}d</span>
                </div>
                <input
                  type="range"
                  min={4}
                  max={18}
                  step={1}
                  value={config.hook_max_duration}
                  onChange={(e) =>
                    onChange({ ...config, hook_max_duration: Number(e.target.value) })
                  }
                  className="mt-1.5 h-1.5 w-full accent-amber-400"
                />
              </div>
            </div>

            <p className="text-[11px] leading-snug text-fuchsia-200/90">
              Output: <strong>{config.clip_count} video</strong>, tiap video berisi{' '}
              {config.compilation_structure === 'hook_then_highlights' ? (
                <>
                  <strong>1 Hook lucu/heboh</strong> +{' '}
                  <strong>{config.clips_per_video - 1} klip keren</strong>
                </>
              ) : (
                <strong>{config.clips_per_video} klip disambung</strong>
              )}
              .
            </p>
          </div>
        )}

        <div>
          <div className="mb-1 flex items-center justify-between text-xs">
            <span className="font-semibold text-slate-300">Jumlah Video Output</span>
            <span className="font-mono-code rounded bg-cyan-500/15 px-2 py-0.5 font-bold text-cyan-300">
              {config.clip_count} video
            </span>
          </div>
          <input
            type="range"
            min={1}
            max={15}
            step={1}
            value={config.clip_count}
            onChange={(e) => onChange({ ...config, clip_count: Number(e.target.value) })}
            className="h-1.5 w-full accent-cyan-400"
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <div className="mb-1 flex justify-between text-[11px] text-slate-300">
              <span>Total Durasi Min</span>
              <span className="font-mono-code font-bold text-emerald-300">
                {config.min_duration}d
              </span>
            </div>
            <input
              type="range"
              min={5}
              max={90}
              step={5}
              value={config.min_duration}
              onChange={(e) => {
                const v = Number(e.target.value)
                onChange({
                  ...config,
                  min_duration: v,
                  max_duration: Math.max(v + 5, config.max_duration),
                })
              }}
              className="h-1.5 w-full accent-emerald-400"
            />
          </div>

          <div>
            <div className="mb-1 flex justify-between text-[11px] text-slate-300">
              <span>Total Durasi Maks</span>
              <span className="font-mono-code font-bold text-emerald-300">
                {config.max_duration}d
              </span>
            </div>
            <input
              type="range"
              min={10}
              max={150}
              step={5}
              value={config.max_duration}
              onChange={(e) => {
                const v = Number(e.target.value)
                onChange({
                  ...config,
                  max_duration: v,
                  min_duration: Math.min(config.min_duration, Math.max(5, v - 5)),
                })
              }}
              className="h-1.5 w-full accent-emerald-400"
            />
          </div>
        </div>
      </div>

      {/* Hybrid Signal & Whisper Settings */}
      <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
        <div className="grid grid-cols-2 gap-2.5">
          <div>
            <label className="mb-1 block text-[10px] font-bold uppercase text-slate-400">
              Whisper Model
            </label>
            <select
              value={config.whisper_model}
              onChange={(e) =>
                onChange({
                  ...config,
                  whisper_model: e.target.value as AnalysisConfig['whisper_model'],
                })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-white outline-none"
            >
              <option value="base">base (Tercepat)</option>
              <option value="small">small (Seimbang)</option>
              <option value="medium">medium (Akurat ID)</option>
              <option value="large-v3-turbo">large-v3-turbo</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[10px] font-bold uppercase text-slate-400">
              Bahasa Audio
            </label>
            <select
              value={config.language}
              onChange={(e) =>
                onChange({
                  ...config,
                  language: e.target.value as AnalysisConfig['language'],
                })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-white outline-none"
            >
              <option value="auto">Otomatis (ID / EN)</option>
              <option value="id">Indonesia</option>
              <option value="en">English</option>
            </select>
          </div>
        </div>

        <div className="flex flex-wrap gap-x-4 gap-y-1.5 pt-1 text-[11px] text-slate-300">
          <label className="flex cursor-pointer items-center gap-1.5">
            <input
              type="checkbox"
              checked={config.use_audio_hype}
              onChange={(e) => onChange({ ...config, use_audio_hype: e.target.checked })}
              className="accent-cyan-400"
            />
            Lonjakan Audio
          </label>
          <label className="flex cursor-pointer items-center gap-1.5">
            <input
              type="checkbox"
              checked={config.use_visual_analysis}
              onChange={(e) => onChange({ ...config, use_visual_analysis: e.target.checked })}
              className="accent-cyan-400"
            />
            Visual & Killfeed
          </label>
          {hasCachedTranscript && (
            <label className="flex cursor-pointer items-center gap-1.5 text-amber-300">
              <input
                type="checkbox"
                checked={config.force_retranscribe}
                onChange={(e) =>
                  onChange({ ...config, force_retranscribe: e.target.checked })
                }
                className="accent-amber-400"
              />
              Transkrip Ulang
            </label>
          )}
        </div>
      </div>

      {/* Primary Analyze CTA */}
      <button
        type="button"
        onClick={onStartAnalyze}
        disabled={busy}
        className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 via-teal-400 to-emerald-500 px-4 py-3.5 text-sm font-extrabold text-slate-950 shadow-lg shadow-cyan-500/20 transition hover:brightness-110 disabled:opacity-50"
      >
        {busy ? (
          <>
            <Flame className="h-4 w-4 animate-pulse" />
            Sedang Menganalisis...
          </>
        ) : (
          <>
            <Wand2 className="h-4 w-4" />
            Cari Momen & Buat Kandidat Klip
          </>
        )}
      </button>
    </div>
  )
}
