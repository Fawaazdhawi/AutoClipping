import { Subtitles } from 'lucide-react'
import type { SubtitleStyle } from '../types'

interface Props {
  subtitle: SubtitleStyle
  onChange: (next: SubtitleStyle) => void
}

const PRESETS: Record<
  SubtitleStyle['preset'],
  { label: string; desc: string; patch: Partial<SubtitleStyle> }
> = {
  tiktok_pop: {
    label: 'TikTok Pop',
    desc: 'Kuning menyala + pop kata',
    patch: {
      preset: 'tiktok_pop',
      primary_color: '#FFFFFF',
      highlight_color: '#FFE600',
      outline_color: '#000000',
      outline_width: 6,
      uppercase: true,
      pop_animation: true,
      font_size: 64,
    },
  },
  neon_gaming: {
    label: 'Neon Gaming',
    desc: 'Hijau/Cyan neon esports',
    patch: {
      preset: 'neon_gaming',
      primary_color: '#FFFFFF',
      highlight_color: '#22FF88',
      outline_color: '#000000',
      outline_width: 7,
      uppercase: true,
      pop_animation: true,
      font_size: 66,
    },
  },
  classic_bold: {
    label: 'Classic Bold',
    desc: 'Putih tebal outline hitam',
    patch: {
      preset: 'classic_bold',
      primary_color: '#FFFFFF',
      highlight_color: '#38BDF8',
      outline_color: '#000000',
      outline_width: 6,
      uppercase: true,
      pop_animation: false,
      font_size: 58,
    },
  },
  minimal: {
    label: 'Minimalis',
    desc: 'Bersih & rapi tanpa pop',
    patch: {
      preset: 'minimal',
      primary_color: '#F8FAFC',
      highlight_color: '#F8FAFC',
      outline_color: '#000000',
      outline_width: 3,
      uppercase: false,
      pop_animation: false,
      font_size: 52,
    },
  },
}

export function SubtitleCustomizer({ subtitle, onChange }: Props) {
  return (
    <div className="rounded-2xl border border-slate-800 bg-[#0e131e] p-5">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 text-sm font-extrabold text-white">
          <Subtitles className="h-4 w-4 text-amber-400" />
          Gaya Subtitle Otomatis (Word-by-Word)
        </h2>

        <label className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-slate-300">
          <input
            type="checkbox"
            checked={subtitle.enabled}
            onChange={(e) => onChange({ ...subtitle, enabled: e.target.checked })}
            className="h-4 w-4 accent-amber-400"
          />
          Aktifkan Subtitle
        </label>
      </div>

      {subtitle.enabled && (
        <div className="mt-4 space-y-4">
          {/* Presets */}
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {(Object.keys(PRESETS) as SubtitleStyle['preset'][]).map((key) => {
              const p = PRESETS[key]
              const active = subtitle.preset === key
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => onChange({ ...subtitle, ...p.patch })}
                  className={`rounded-xl border p-2.5 text-left transition ${
                    active
                      ? 'border-amber-400 bg-amber-500/15 text-white'
                      : 'border-slate-800 bg-slate-950/70 text-slate-400 hover:border-slate-600 hover:text-slate-200'
                  }`}
                >
                  <div className="text-xs font-bold">{p.label}</div>
                  <div className="mt-0.5 text-[10px] opacity-80">{p.desc}</div>
                </button>
              )
            })}
          </div>

          {/* Sliders & Colors */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <div className="mb-1 flex justify-between text-xs text-slate-300">
                <span>Posisi Vertikal</span>
                <span className="font-mono-code text-amber-300">
                  {Math.round(subtitle.position_y * 100)}%
                </span>
              </div>
              <input
                type="range"
                min={0.14}
                max={0.86}
                step={0.01}
                value={subtitle.position_y}
                onChange={(e) => onChange({ ...subtitle, position_y: Number(e.target.value) })}
                className="h-1.5 w-full accent-amber-400"
              />
              <div className="mt-0.5 flex justify-between text-[10px] text-slate-500">
                <span>Atas</span>
                <span>Batas Split</span>
                <span>Bawah</span>
              </div>
            </div>

            <div>
              <div className="mb-1 flex justify-between text-xs text-slate-300">
                <span>Ukuran Font</span>
                <span className="font-mono-code text-amber-300">{subtitle.font_size}px</span>
              </div>
              <input
                type="range"
                min={36}
                max={96}
                step={2}
                value={subtitle.font_size}
                onChange={(e) => onChange({ ...subtitle, font_size: Number(e.target.value) })}
                className="h-1.5 w-full accent-amber-400"
              />
            </div>

            <div>
              <div className="mb-1 flex justify-between text-xs text-slate-300">
                <span>Kata per Baris</span>
                <span className="font-mono-code text-amber-300">{subtitle.words_per_line} kata</span>
              </div>
              <input
                type="range"
                min={1}
                max={6}
                step={1}
                value={subtitle.words_per_line}
                onChange={(e) => onChange({ ...subtitle, words_per_line: Number(e.target.value) })}
                className="h-1.5 w-full accent-amber-400"
              />
            </div>

            <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2">
              <span className="text-xs text-slate-300">Warna Teks</span>
              <input
                type="color"
                value={subtitle.primary_color}
                onChange={(e) => onChange({ ...subtitle, primary_color: e.target.value })}
                className="h-7 w-10 cursor-pointer rounded border border-slate-700 bg-transparent"
              />
            </div>

            <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2">
              <span className="text-xs text-slate-300">Highlight Aktif</span>
              <input
                type="color"
                value={subtitle.highlight_color}
                onChange={(e) => onChange({ ...subtitle, highlight_color: e.target.value })}
                className="h-7 w-10 cursor-pointer rounded border border-slate-700 bg-transparent"
              />
            </div>

            <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs">
              <label className="flex cursor-pointer items-center gap-1.5 text-slate-300">
                <input
                  type="checkbox"
                  checked={subtitle.uppercase}
                  onChange={(e) => onChange({ ...subtitle, uppercase: e.target.checked })}
                  className="accent-amber-400"
                />
                CAPS
              </label>
              <label className="flex cursor-pointer items-center gap-1.5 text-slate-300">
                <input
                  type="checkbox"
                  checked={subtitle.pop_animation}
                  onChange={(e) => onChange({ ...subtitle, pop_animation: e.target.checked })}
                  className="accent-amber-400"
                />
                Pop Kata
              </label>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
