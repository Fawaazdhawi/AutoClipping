import { useEffect, useState } from 'react'
import { CheckCircle2, Cpu, Eye, EyeOff, RefreshCw, Save, Sparkles, X, XCircle } from 'lucide-react'
import { api } from '../api'
import type { SystemStatus } from '../types'

interface Props {
  open: boolean
  status: SystemStatus | null
  onClose: () => void
  onSaved: () => Promise<void>
}

const FALLBACK_GEMINI_MODELS = [
  'gemini-3.8-flash',
  'gemini-3.8-pro',
  'gemini-3.5-flash',
  'gemini-3.5-pro',
  'gemini-2.5-flash',
]

export function SettingsModal({ open, status, onClose, onSaved }: Props) {
  const [geminiKey, setGeminiKey] = useState('')
  const [showKey, setShowKey] = useState(false)
  const [geminiModel, setGeminiModel] = useState('gemini-3.8-flash')
  const [geminiModels, setGeminiModels] = useState<string[]>(FALLBACK_GEMINI_MODELS)
  const [loadingGeminiModels, setLoadingGeminiModels] = useState(false)
  const [ollamaUrl, setOllamaUrl] = useState('http://127.0.0.1:11434')
  const [ollamaModel, setOllamaModel] = useState('qwen2.5:7b')
  const [whisperModel, setWhisperModel] = useState('small')
  const [encoder, setEncoder] = useState<'auto' | 'h264_nvenc' | 'libx264'>('auto')
  const [fps, setFps] = useState(30)
  const [watermark, setWatermark] = useState('')

  const [testingGemini, setTestingGemini] = useState(false)
  const [geminiTestRes, setGeminiTestRes] = useState<{ ok: boolean; message: string } | null>(null)
  const [ollamaInfo, setOllamaInfo] = useState<SystemStatus['ollama'] | null>(null)
  const [refreshingOllama, setRefreshingOllama] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)

  useEffect(() => {
    if (open && status) {
      setGeminiKey(status.settings.gemini_api_key_masked || '')
      const savedModel = status.settings.gemini_model || 'gemini-3.8-flash'
      setGeminiModel(savedModel)
      setGeminiModels((prev) =>
        prev.includes(savedModel) ? prev : [savedModel, ...FALLBACK_GEMINI_MODELS]
      )
      setOllamaUrl(status.settings.ollama_url || 'http://127.0.0.1:11434')
      setOllamaModel(status.settings.ollama_model || 'qwen2.5:7b')
      setWhisperModel(status.settings.whisper_model || 'small')
      setEncoder(status.settings.preferred_encoder || 'auto')
      setFps(status.settings.output_fps || 30)
      setWatermark(status.settings.watermark_default || '')
      setOllamaInfo(status.ollama)
      setGeminiTestRes(null)
      setSaveError(null)
    }
  }, [open, status])

  if (!open) return null

  const handleRefreshOllama = async () => {
    setRefreshingOllama(true)
    try {
      const info = await api.getOllamaModels(ollamaUrl)
      setOllamaInfo(info)
      if (info.models.length > 0 && !info.models.some((m) => m.name === ollamaModel)) {
        setOllamaModel(info.models[0].name)
      }
    } finally {
      setRefreshingOllama(false)
    }
  }

  const handleFetchGeminiModels = async () => {
    setLoadingGeminiModels(true)
    setGeminiTestRes(null)
    try {
      const res = await api.listGeminiModels(geminiKey)
      if (res.models && res.models.length > 0) {
        setGeminiModels(res.models)
        if (!res.models.includes(geminiModel)) {
          setGeminiModel(res.models[0])
        }
        setGeminiTestRes({ ok: true, message: res.message })
      } else {
        setGeminiTestRes({ ok: false, message: res.message })
      }
    } catch (e: any) {
      setGeminiTestRes({ ok: false, message: e.message || 'Gagal memuat daftar model Gemini.' })
    } finally {
      setLoadingGeminiModels(false)
    }
  }

  const handleTestGemini = async () => {
    setTestingGemini(true)
    setGeminiTestRes(null)
    try {
      const res = await api.testGemini(geminiKey, geminiModel)
      if (res.available_models && res.available_models.length > 0) {
        setGeminiModels(res.available_models)
      }
      if (res.resolved_model) {
        setGeminiModel(res.resolved_model)
      }
      setGeminiTestRes({ ok: res.ok, message: res.message })
    } catch (e: any) {
      setGeminiTestRes({ ok: false, message: e.message || 'Gagal menghubungi Gemini API' })
    } finally {
      setTestingGemini(false)
    }
  }

  const handleSave = async () => {
    setSaving(true)
    setSaveError(null)
    try {
      await api.updateSettings({
        gemini_api_key: geminiKey,
        gemini_model: geminiModel,
        ollama_url: ollamaUrl,
        ollama_model: ollamaModel,
        whisper_model: whisperModel,
        preferred_encoder: encoder,
        output_fps: fps,
        watermark_default: watermark,
      })
      await onSaved()
      onClose()
    } catch (e: any) {
      setSaveError(e.message || 'Gagal menyimpan pengaturan.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-[#0e131e] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4">
          <div>
            <h2 className="text-base font-bold text-white">Pengaturan AI & Rendering</h2>
            <p className="text-xs text-slate-400">
              Konfigurasi Gemini API Key, Ollama Lokal, Whisper GPU, dan NVENC
            </p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="space-y-6 overflow-y-auto px-6 py-5">
          {/* Gemini API Section */}
          <section className="rounded-xl border border-violet-500/25 bg-violet-950/15 p-4">
            <div className="mb-3 flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-violet-400" />
              <h3 className="text-sm font-bold text-violet-200">Gemini API (Cloud Multimodal)</h3>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Gemini API Key (disimpan lokal di PC kamu)
                </label>
                <div className="flex gap-2">
                  <div className="relative flex-1">
                    <input
                      type={showKey ? 'text' : 'password'}
                      value={geminiKey}
                      onChange={(e) => setGeminiKey(e.target.value)}
                      placeholder="AIzaSy... atau AQ...."
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 pr-9 text-xs text-white outline-none focus:border-violet-400"
                    />
                    <button
                      type="button"
                      onClick={() => setShowKey((v) => !v)}
                      className="absolute right-2.5 top-2.5 text-slate-400 hover:text-white"
                    >
                      {showKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={handleTestGemini}
                    disabled={testingGemini}
                    className="rounded-lg bg-violet-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-violet-500 disabled:opacity-50"
                  >
                    {testingGemini ? 'Testing...' : 'Tes Koneksi'}
                  </button>
                </div>
                {geminiTestRes && (
                  <div
                    className={`mt-2 flex items-center gap-1.5 text-xs ${
                      geminiTestRes.ok ? 'text-emerald-400' : 'text-rose-400'
                    }`}
                  >
                    {geminiTestRes.ok ? (
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                    ) : (
                      <XCircle className="h-3.5 w-3.5 shrink-0" />
                    )}
                    <span>{geminiTestRes.message}</span>
                  </div>
                )}
              </div>

              <div className="sm:col-span-2">
                <div className="mb-1 flex items-center justify-between">
                  <label className="block text-xs font-medium text-slate-300">
                    Model Gemini Default
                  </label>
                  <button
                    type="button"
                    onClick={handleFetchGeminiModels}
                    disabled={loadingGeminiModels}
                    className="flex items-center gap-1 rounded-md border border-violet-500/30 bg-violet-500/10 px-2 py-0.5 text-[10px] font-semibold text-violet-300 hover:bg-violet-500/20 disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3 w-3 ${loadingGeminiModels ? 'animate-spin' : ''}`} />
                    Cek Model Aktif
                  </button>
                </div>
                <select
                  value={geminiModel}
                  onChange={(e) => setGeminiModel(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white outline-none focus:border-violet-400"
                >
                  {geminiModels.map((m) => (
                    <option key={m} value={m}>
                      {m}
                      {m === 'gemini-3.8-flash' ? ' (Direkomendasikan — cepat & multimodal)' : ''}
                    </option>
                  ))}
                </select>
                {saveError && <p className="mt-2 text-xs text-rose-400">{saveError}</p>}
              </div>
            </div>
          </section>

          {/* Local AI (Ollama) Section */}
          <section className="rounded-xl border border-cyan-500/25 bg-cyan-950/15 p-4">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Cpu className="h-4 w-4 text-cyan-400" />
                <h3 className="text-sm font-bold text-cyan-200">AI Lokal (Ollama)</h3>
              </div>
              <button
                type="button"
                onClick={handleRefreshOllama}
                disabled={refreshingOllama}
                className="flex items-center gap-1 rounded-md border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 text-[11px] font-semibold text-cyan-300 hover:bg-cyan-500/20"
              >
                <RefreshCw className={`h-3 w-3 ${refreshingOllama ? 'animate-spin' : ''}`} />
                Cek Model
              </button>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Ollama Endpoint URL
                </label>
                <input
                  type="text"
                  value={ollamaUrl}
                  onChange={(e) => setOllamaUrl(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white outline-none focus:border-cyan-400"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Model Ollama Default
                </label>
                {ollamaInfo?.models && ollamaInfo.models.length > 0 ? (
                  <select
                    value={ollamaModel}
                    onChange={(e) => setOllamaModel(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white outline-none focus:border-cyan-400"
                  >
                    {ollamaInfo.models.map((m) => (
                      <option key={m.name} value={m.name}>
                        {m.name} ({m.size_gb} GB{m.vision ? ' • VISION' : ''})
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    value={ollamaModel}
                    onChange={(e) => setOllamaModel(e.target.value)}
                    placeholder="contoh: qwen2.5:7b atau gemma3:4b"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white outline-none focus:border-cyan-400"
                  />
                )}
              </div>
            </div>

            {ollamaInfo && !ollamaInfo.online && (
              <p className="mt-2 text-[11px] text-amber-300/90">
                Ollama sedang tidak aktif. Jalankan Ollama terlebih dahulu, lalu pull model seperti{' '}
                <code className="font-mono-code rounded bg-slate-900 px-1 py-0.5">ollama pull qwen2.5:7b</code>{' '}
                atau model vision <code className="font-mono-code rounded bg-slate-900 px-1 py-0.5">ollama pull gemma3:4b</code>.
              </p>
            )}
          </section>

          {/* Hardware & Output Defaults */}
          <section className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
            <h3 className="mb-3 text-sm font-bold text-slate-200">Hardware, Whisper & Output Default</h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Model Whisper (Transkrip Lokal)
                </label>
                <select
                  value={whisperModel}
                  onChange={(e) => setWhisperModel(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white outline-none focus:border-cyan-400"
                >
                  <option value="base">base (Sangat cepat, ringan)</option>
                  <option value="small">small (Seimbang — rekomendasi cepat)</option>
                  <option value="medium">medium (Sangat akurat untuk Bahasa Indonesia)</option>
                  <option value="large-v3-turbo">large-v3-turbo (Terbaik di RTX 4070)</option>
                </select>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Video Encoder
                </label>
                <select
                  value={encoder}
                  onChange={(e) => setEncoder(e.target.value as any)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white outline-none focus:border-cyan-400"
                >
                  <option value="auto">Otomatis (NVENC GPU jika tersedia)</option>
                  <option value="h264_nvenc">NVIDIA NVENC (RTX 4070 — Tercepat)</option>
                  <option value="libx264">CPU x264 (Kompatibilitas universal)</option>
                </select>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Frame Rate Output (FPS)
                </label>
                <select
                  value={fps}
                  onChange={(e) => setFps(Number(e.target.value))}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white outline-none focus:border-cyan-400"
                >
                  <option value={30}>30 FPS (Standar TikTok/Reels, file hemat)</option>
                  <option value={60}>60 FPS (Super mulus khusus gameplay FPS)</option>
                </select>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Watermark Default (opsional)
                </label>
                <input
                  type="text"
                  value={watermark}
                  onChange={(e) => setWatermark(e.target.value)}
                  placeholder="contoh: @channelkamu"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white outline-none focus:border-cyan-400"
                />
              </div>
            </div>
          </section>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 border-t border-slate-800 px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg px-4 py-2 text-xs font-semibold text-slate-300 hover:bg-slate-800"
          >
            Batal
          </button>
          <button
            onClick={handleSave}
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-cyan-500 to-emerald-500 px-5 py-2 text-xs font-bold text-slate-950 transition hover:brightness-110 disabled:opacity-50"
          >
            <Save className="h-4 w-4" />
            {saving ? 'Menyimpan...' : 'Simpan Pengaturan'}
          </button>
        </div>
      </div>
    </div>
  )
}
