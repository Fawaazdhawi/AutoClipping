import { useEffect, useRef, useState } from 'react'
import { Camera, Crosshair, Image as ImageIcon, Layers, Maximize2, RefreshCw, Sparkles } from 'lucide-react'
import { formatTime } from '../api'
import type { LayoutConfig, RectNorm, SubtitleStyle } from '../types'

interface Props {
  previewImageUrl: string | null
  videoDuration: number
  previewTimestamp: number
  layout: LayoutConfig
  subtitle: SubtitleStyle
  onChangeLayout: (next: LayoutConfig) => void
  onRefreshFrame: (timestamp: number) => Promise<void>
}

type DragTarget = {
  boxKey: 'facecam_box' | 'gameplay_box'
  mode: 'move' | 'nw' | 'ne' | 'sw' | 'se'
  startX: number
  startY: number
  initRect: RectNorm
}

function clampRect(r: RectNorm): RectNorm {
  const w = Math.max(0.08, Math.min(1.0, r.w))
  const h = Math.max(0.08, Math.min(1.0, r.h))
  const x = Math.max(0.0, Math.min(1.0 - w, r.x))
  const y = Math.max(0.0, Math.min(1.0 - h, r.y))
  return {
    x: Number(x.toFixed(4)),
    y: Number(y.toFixed(4)),
    w: Number(w.toFixed(4)),
    h: Number(h.toFixed(4)),
  }
}

function drawCoverImage(
  ctx: CanvasRenderingContext2D,
  img: HTMLImageElement,
  srcRect: RectNorm,
  dx: number,
  dy: number,
  dw: number,
  dh: number
) {
  const sx0 = srcRect.x * img.naturalWidth
  const sy0 = srcRect.y * img.naturalHeight
  const sw0 = srcRect.w * img.naturalWidth
  const sh0 = srcRect.h * img.naturalHeight

  const srcAspect = sw0 / Math.max(sh0, 1)
  const dstAspect = dw / Math.max(dh, 1)

  let sx = sx0
  let sy = sy0
  let sw = sw0
  let sh = sh0

  // Match FFmpeg scale=...:force_original_aspect_ratio=increase,crop=...
  if (srcAspect > dstAspect) {
    const newW = sh0 * dstAspect
    sx = sx0 + (sw0 - newW) / 2
    sw = newW
  } else {
    const newH = sw0 / dstAspect
    sy = sy0 + (sh0 - newH) / 2
    sh = newH
  }

  ctx.drawImage(img, sx, sy, sw, sh, dx, dy, dw, dh)
}

export function SplitLayoutEditor({
  previewImageUrl,
  videoDuration,
  previewTimestamp,
  layout,
  subtitle,
  onChangeLayout,
  onRefreshFrame,
}: Props) {
  const stageRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [imgObj, setImgObj] = useState<HTMLImageElement | null>(null)
  const [drag, setDrag] = useState<DragTarget | null>(null)
  const [scrubTs, setScrubTs] = useState(previewTimestamp)
  const [refreshing, setRefreshing] = useState(false)
  const [sampleActiveIdx, setSampleActiveIdx] = useState(1)

  useEffect(() => {
    setScrubTs(previewTimestamp)
  }, [previewTimestamp])

  // Animate sample active word on the 9:16 live preview so user sees the CapCut pop-up effect!
  useEffect(() => {
    const timer = window.setInterval(() => {
      setSampleActiveIdx((i) => (i + 1) % 3)
    }, 650)
    return () => window.clearInterval(timer)
  }, [])

  // Load preview image into HTMLImageElement for pixel-accurate 9:16 canvas rendering
  useEffect(() => {
    if (!previewImageUrl) {
      setImgObj(null)
      return
    }
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => setImgObj(img)
    img.src = previewImageUrl
  }, [previewImageUrl])

  // Render live 9:16 WYSIWYG canvas preview (matches FFmpeg render output!)
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const W = 270
    const H = 480
    canvas.width = W
    canvas.height = H

    ctx.fillStyle = '#090d16'
    ctx.fillRect(0, 0, W, H)

    if (imgObj) {
      if (layout.mode === 'split') {
        const topH = Math.round(H * layout.split_ratio)
        const botH = H - topH
        drawCoverImage(ctx, imgObj, layout.facecam_box, 0, 0, W, topH)
        drawCoverImage(ctx, imgObj, layout.gameplay_box, 0, topH, W, botH)

        if (layout.divider_enabled && layout.divider_thickness > 0) {
          const scaledThick = Math.max(1, Math.round((layout.divider_thickness / 1920) * H))
          ctx.fillStyle = layout.divider_color || '#22d3ee'
          ctx.fillRect(0, topH - Math.floor(scaledThick / 2), W, scaledThick)
        }
      } else if (layout.mode === 'blur') {
        ctx.save()
        ctx.filter = 'blur(12px)'
        drawCoverImage(ctx, imgObj, { x: 0, y: 0, w: 1, h: 1 }, -12, -12, W + 24, H + 24)
        ctx.restore()
        const g = layout.gameplay_box
        const srcW = g.w * imgObj.naturalWidth
        const srcH = g.h * imgObj.naturalHeight
        const drawH = Math.min(H, W / Math.max(srcW / Math.max(srcH, 1), 0.1))
        const drawY = (H - drawH) / 2
        ctx.drawImage(
          imgObj,
          g.x * imgObj.naturalWidth,
          g.y * imgObj.naturalHeight,
          srcW,
          srcH,
          0,
          drawY,
          W,
          drawH
        )
      } else {
        drawCoverImage(ctx, imgObj, layout.gameplay_box, 0, 0, W, H)
      }
    } else {
      ctx.fillStyle = '#1e293b'
      ctx.font = 'bold 12px Inter, sans-serif'
      ctx.textAlign = 'center'
      ctx.fillText('Preview 9:16', W / 2, H / 2)
    }

    // Watermark preview
    if (layout.watermark_text.trim()) {
      ctx.save()
      ctx.font = 'bold 11px Inter, sans-serif'
      ctx.fillStyle = 'rgba(255,255,255,0.75)'
      ctx.strokeStyle = 'rgba(0,0,0,0.8)'
      ctx.lineWidth = 2.5
      let wx = W - 10
      let wy = 20
      ctx.textAlign = 'right'
      if (layout.watermark_position === 'top_left') {
        wx = 10
        ctx.textAlign = 'left'
      } else if (layout.watermark_position === 'bottom_center') {
        wx = W / 2
        wy = H - 14
        ctx.textAlign = 'center'
      }
      ctx.strokeText(layout.watermark_text.trim(), wx, wy)
      ctx.fillText(layout.watermark_text.trim(), wx, wy)
      ctx.restore()
    }
  }, [imgObj, layout])

  // Pointer drag / resize handling
  useEffect(() => {
    if (!drag) return

    const onMove = (e: PointerEvent) => {
      const stage = stageRef.current
      if (!stage) return
      const rect = stage.getBoundingClientRect()
      const dx = (e.clientX - drag.startX) / rect.width
      const dy = (e.clientY - drag.startY) / rect.height
      const r = { ...drag.initRect }

      if (drag.mode === 'move') {
        r.x += dx
        r.y += dy
      } else if (drag.mode === 'se') {
        r.w += dx
        r.h += dy
      } else if (drag.mode === 'sw') {
        const nextX = Math.min(r.x + r.w - 0.08, Math.max(0, r.x + dx))
        r.w += r.x - nextX
        r.x = nextX
        r.h += dy
      } else if (drag.mode === 'ne') {
        const nextY = Math.min(r.y + r.h - 0.08, Math.max(0, r.y + dy))
        r.h += r.y - nextY
        r.y = nextY
        r.w += dx
      } else if (drag.mode === 'nw') {
        const nextX = Math.min(r.x + r.w - 0.08, Math.max(0, r.x + dx))
        const nextY = Math.min(r.y + r.h - 0.08, Math.max(0, r.y + dy))
        r.w += r.x - nextX
        r.x = nextX
        r.h += r.y - nextY
        r.y = nextY
      }

      onChangeLayout({
        ...layout,
        [drag.boxKey]: clampRect(r),
      })
    }

    const onUp = () => setDrag(null)
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
  }, [drag, layout, onChangeLayout])

  const beginDrag = (
    e: React.PointerEvent,
    boxKey: 'facecam_box' | 'gameplay_box',
    mode: DragTarget['mode']
  ) => {
    e.stopPropagation()
    e.preventDefault()
    setDrag({
      boxKey,
      mode,
      startX: e.clientX,
      startY: e.clientY,
      initRect: { ...layout[boxKey] },
    })
  }

  const applyFacecamPreset = (pos: 'bl' | 'br' | 'tl' | 'tr') => {
    const map: Record<string, RectNorm> = {
      bl: { x: 0.015, y: 0.62, w: 0.25, h: 0.35 },
      br: { x: 0.735, y: 0.62, w: 0.25, h: 0.35 },
      tl: { x: 0.015, y: 0.04, w: 0.25, h: 0.35 },
      tr: { x: 0.735, y: 0.04, w: 0.25, h: 0.35 },
    }
    onChangeLayout({ ...layout, mode: 'split', facecam_box: map[pos] })
  }

  const handleScrubRefresh = async () => {
    setRefreshing(true)
    try {
      await onRefreshFrame(scrubTs)
    } finally {
      setRefreshing(false)
    }
  }

  const sampleWords = ['CLUTCH', 'GILA', 'BANGET!']

  return (
    <div className="rounded-2xl border border-slate-800 bg-[#0e131e] p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-extrabold text-white">
            <Layers className="h-4 w-4 text-cyan-400" />
            Editor Layout 9:16 (Facecam Atas + Gameplay Bawah)
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Geser & ubah ukuran kotak <span className="font-semibold text-fuchsia-300">Facecam</span> dan{' '}
            <span className="font-semibold text-emerald-300">Gameplay</span> langsung di atas frame video.
          </p>
        </div>

        {/* Layout Mode Pills */}
        <div className="inline-flex rounded-xl border border-slate-800 bg-slate-950 p-1 text-xs">
          {[
            { id: 'split', label: 'Split Facecam + Game' },
            { id: 'blur', label: 'Blur Background' },
            { id: 'full', label: 'Full Crop' },
          ].map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => onChangeLayout({ ...layout, mode: m.id as LayoutConfig['mode'] })}
              className={`rounded-lg px-3 py-1.5 font-bold transition ${
                layout.mode === m.id
                  ? 'bg-cyan-500 text-slate-950'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>
      </div>

      {/* Interactive 16:9 Source Canvas + Live 9:16 Output Preview */}
      <div className="mt-4 grid gap-5 lg:grid-cols-[1fr_240px]">
        {/* Left: 16:9 Interactive Crop Stage */}
        <div className="space-y-3">
          <div
            ref={stageRef}
            className="relative aspect-video w-full select-none overflow-hidden rounded-xl border border-slate-700/80 bg-slate-950"
          >
            {previewImageUrl ? (
              <img
                src={previewImageUrl}
                alt="Source video preview frame"
                draggable={false}
                className="h-full w-full object-fill"
              />
            ) : (
              <div className="flex h-full items-center justify-center text-slate-500">
                <ImageIcon className="mr-2 h-5 w-5" /> Memuat frame video...
              </div>
            )}

            {/* Gameplay Box */}
            <div
              onPointerDown={(e) => beginDrag(e, 'gameplay_box', 'move')}
              style={{
                left: `${layout.gameplay_box.x * 100}%`,
                top: `${layout.gameplay_box.y * 100}%`,
                width: `${layout.gameplay_box.w * 100}%`,
                height: `${layout.gameplay_box.h * 100}%`,
              }}
              className="absolute cursor-move border-2 border-emerald-400 bg-emerald-400/12 shadow-[0_0_0_1px_rgba(0,0,0,0.6)]"
            >
              <span className="pointer-events-none absolute left-1.5 top-1.5 inline-flex items-center gap-1 rounded bg-emerald-500 px-1.5 py-0.5 text-[10px] font-extrabold text-slate-950">
                <Crosshair className="h-3 w-3" /> GAMEPLAY
              </span>
              {(['nw', 'ne', 'sw', 'se'] as const).map((corner) => (
                <div
                  key={corner}
                  onPointerDown={(e) => beginDrag(e, 'gameplay_box', corner)}
                  className={`absolute h-3.5 w-3.5 rounded-full border-2 border-slate-950 bg-emerald-400 ${
                    corner === 'nw'
                      ? '-left-1.5 -top-1.5 cursor-nwse-resize'
                      : corner === 'ne'
                        ? '-right-1.5 -top-1.5 cursor-nesw-resize'
                        : corner === 'sw'
                          ? '-bottom-1.5 -left-1.5 cursor-nesw-resize'
                          : '-bottom-1.5 -right-1.5 cursor-nwse-resize'
                  }`}
                />
              ))}
            </div>

            {/* Facecam Box (visible in split mode) */}
            {layout.mode === 'split' && (
              <div
                onPointerDown={(e) => beginDrag(e, 'facecam_box', 'move')}
                style={{
                  left: `${layout.facecam_box.x * 100}%`,
                  top: `${layout.facecam_box.y * 100}%`,
                  width: `${layout.facecam_box.w * 100}%`,
                  height: `${layout.facecam_box.h * 100}%`,
                }}
                className="absolute cursor-move border-2 border-fuchsia-400 bg-fuchsia-500/20 shadow-[0_0_0_1px_rgba(0,0,0,0.6)]"
              >
                <span className="pointer-events-none absolute left-1.5 top-1.5 inline-flex items-center gap-1 rounded bg-fuchsia-500 px-1.5 py-0.5 text-[10px] font-extrabold text-white">
                  <Camera className="h-3 w-3" /> FACECAM
                </span>
                {(['nw', 'ne', 'sw', 'se'] as const).map((corner) => (
                  <div
                    key={corner}
                    onPointerDown={(e) => beginDrag(e, 'facecam_box', corner)}
                    className={`absolute h-3.5 w-3.5 rounded-full border-2 border-slate-950 bg-fuchsia-400 ${
                      corner === 'nw'
                        ? '-left-1.5 -top-1.5 cursor-nwse-resize'
                        : corner === 'ne'
                          ? '-right-1.5 -top-1.5 cursor-nesw-resize'
                          : corner === 'sw'
                            ? '-bottom-1.5 -left-1.5 cursor-nesw-resize'
                            : '-bottom-1.5 -right-1.5 cursor-nwse-resize'
                    }`}
                  />
                ))}
              </div>
            )}
          </div>

          {/* Frame Timestamp Scrubber */}
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-950/70 px-3.5 py-2.5">
            <span className="text-[11px] font-semibold text-slate-400">Preview Frame:</span>
            <input
              type="range"
              min={0}
              max={Math.max(1, Math.floor(videoDuration))}
              step={1}
              value={Math.min(Math.floor(videoDuration), Math.floor(scrubTs))}
              onChange={(e) => setScrubTs(Number(e.target.value))}
              className="h-1.5 flex-1 accent-cyan-400"
            />
            <span className="font-mono-code text-xs text-cyan-300">{formatTime(scrubTs)}</span>
            <button
              type="button"
              onClick={handleScrubRefresh}
              disabled={refreshing}
              className="flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
            >
              <RefreshCw className={`h-3 w-3 ${refreshing ? 'animate-spin' : ''}`} />
              Ambil Frame
            </button>
          </div>

          {/* Quick Controls */}
          <div className="grid gap-3 sm:grid-cols-2">
            {layout.mode === 'split' && (
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                <div className="mb-2 flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-300">Posisi Cepat Facecam</span>
                </div>
                <div className="grid grid-cols-2 gap-1.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() => applyFacecamPreset('tl')}
                    className="rounded-lg border border-slate-700 bg-slate-900 py-1.5 font-medium text-slate-300 hover:border-fuchsia-400 hover:text-white"
                  >
                    Kiri Atas
                  </button>
                  <button
                    type="button"
                    onClick={() => applyFacecamPreset('tr')}
                    className="rounded-lg border border-slate-700 bg-slate-900 py-1.5 font-medium text-slate-300 hover:border-fuchsia-400 hover:text-white"
                  >
                    Kanan Atas
                  </button>
                  <button
                    type="button"
                    onClick={() => applyFacecamPreset('bl')}
                    className="rounded-lg border border-slate-700 bg-slate-900 py-1.5 font-medium text-slate-300 hover:border-fuchsia-400 hover:text-white"
                  >
                    Kiri Bawah
                  </button>
                  <button
                    type="button"
                    onClick={() => applyFacecamPreset('br')}
                    className="rounded-lg border border-slate-700 bg-slate-900 py-1.5 font-medium text-slate-300 hover:border-fuchsia-400 hover:text-white"
                  >
                    Kanan Bawah
                  </button>
                </div>
              </div>
            )}

            {layout.mode === 'split' && (
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-300">Rasio Facecam / Gameplay</span>
                  <span className="font-mono-code font-bold text-cyan-300">
                    {Math.round(layout.split_ratio * 100)}% / {Math.round((1 - layout.split_ratio) * 100)}%
                  </span>
                </div>
                <input
                  type="range"
                  min={0.25}
                  max={0.55}
                  step={0.01}
                  value={layout.split_ratio}
                  onChange={(e) =>
                    onChangeLayout({ ...layout, split_ratio: Number(e.target.value) })
                  }
                  className="mt-2 h-1.5 w-full accent-fuchsia-400"
                />
                <div className="mt-2 flex gap-1.5 text-[10px]">
                  {[0.3, 0.35, 0.4, 0.45].map((r) => (
                    <button
                      key={r}
                      type="button"
                      onClick={() => onChangeLayout({ ...layout, split_ratio: r })}
                      className={`flex-1 rounded py-1 font-bold ${
                        Math.abs(layout.split_ratio - r) < 0.01
                          ? 'bg-fuchsia-500 text-white'
                          : 'bg-slate-900 text-slate-400 hover:text-white'
                      }`}
                    >
                      {Math.round(r * 100)}/{Math.round((1 - r) * 100)}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Divider & Watermark */}
            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
              <div className="grid gap-3 sm:grid-cols-2">
                {layout.mode === 'split' && (
                  <div className="flex items-center justify-between gap-2">
                    <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-300">
                      <input
                        type="checkbox"
                        checked={layout.divider_enabled}
                        onChange={(e) =>
                          onChangeLayout({ ...layout, divider_enabled: e.target.checked })
                        }
                        className="h-4 w-4 accent-cyan-400"
                      />
                      Garis Pemisah
                    </label>
                    {layout.divider_enabled && (
                      <div className="flex items-center gap-2">
                        <input
                          type="color"
                          value={layout.divider_color}
                          onChange={(e) =>
                            onChangeLayout({ ...layout, divider_color: e.target.value })
                          }
                          className="h-6 w-8 cursor-pointer rounded border border-slate-700 bg-transparent"
                        />
                        <input
                          type="range"
                          min={2}
                          max={12}
                          value={layout.divider_thickness}
                          onChange={(e) =>
                            onChangeLayout({ ...layout, divider_thickness: Number(e.target.value) })
                          }
                          className="w-20 accent-cyan-400"
                        />
                      </div>
                    )}
                  </div>
                )}

                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={layout.watermark_text}
                    onChange={(e) =>
                      onChangeLayout({ ...layout, watermark_text: e.target.value })
                    }
                    placeholder="Watermark channel (opsional, misal @namamu)"
                    className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-cyan-400"
                  />
                  <select
                    value={layout.watermark_position}
                    onChange={(e) =>
                      onChangeLayout({
                        ...layout,
                        watermark_position: e.target.value as LayoutConfig['watermark_position'],
                      })
                    }
                    className="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-[11px] text-slate-200 outline-none"
                  >
                    <option value="top_right">Kanan Atas</option>
                    <option value="top_left">Kiri Atas</option>
                    <option value="bottom_center">Bawah Tengah</option>
                  </select>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Right: Live 9:16 TikTok/Shorts Output Preview */}
        <div className="flex flex-col items-center">
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-cyan-300">
            <Maximize2 className="h-3.5 w-3.5" /> Live Preview 9:16
          </div>

          <div className="relative aspect-[9/16] w-[225px] overflow-hidden rounded-[22px] border-[3px] border-slate-700 bg-black shadow-2xl shadow-cyan-500/10">
            <canvas ref={canvasRef} className="h-full w-full" />

            {/* Live Simulated Word-by-Word CapCut Subtitle Overlay */}
            {subtitle.enabled && (
              <div
                style={{
                  top: `${subtitle.position_y * 100}%`,
                  fontSize: `${Math.max(11, Math.round(subtitle.font_size * 0.25))}px`,
                }}
                className="font-caption caption-stroke pointer-events-none absolute inset-x-2 -translate-y-1/2 text-center font-black leading-tight tracking-tight"
              >
                {sampleWords.map((w, idx) => {
                  const isActive =
                    idx === sampleActiveIdx &&
                    (subtitle.preset === 'tiktok_pop' ||
                      subtitle.preset === 'neon_gaming' ||
                      subtitle.pop_animation)
                  const txt = subtitle.uppercase ? w : w.toLowerCase()
                  return (
                    <span
                      key={idx}
                      style={{
                        color: isActive ? subtitle.highlight_color : subtitle.primary_color,
                        transform: isActive && subtitle.pop_animation ? 'scale(1.12)' : 'scale(1)',
                      }}
                      className="mx-0.5 inline-block transition-transform duration-100"
                    >
                      {txt}
                    </span>
                  )
                })}
              </div>
            )}

            {/* Safe-zone TikTok right sidebar hint */}
            <div className="pointer-events-none absolute bottom-12 right-2 flex flex-col items-center gap-2 opacity-40">
              <div className="h-5 w-5 rounded-full bg-white/80" />
              <div className="h-4 w-4 rounded-full bg-white/70" />
              <div className="h-4 w-4 rounded-full bg-white/70" />
            </div>
          </div>

          <p className="mt-2 text-center text-[11px] text-slate-500">
            <Sparkles className="mr-1 inline h-3 w-3 text-amber-400" />
            Output final: 1080×1920 MP4
          </p>
        </div>
      </div>
    </div>
  )
}
