import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import {
  Bookmark, ChevronLeft, ChevronRight, Film, Image as ImageIcon, Music, Pause, Play, Repeat, Save, Scissors,
  Sparkles, Trash2, Wand2, X,
} from 'lucide-react'
import { api } from '@/core/api'
import type { ViewerProps } from '@/core/registry'
import { AssetPicker } from '@/core/components/AssetPicker'
import { useJobNav } from '@/core/useJobNav'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { tr } from '@/core/i18n'

export type Marker = { t: number; label: string; color: string }
type Sel = { a: number; b: number } | null

const COLORS = ['#f59e0b', '#22c55e', '#3b82f6', '#ef4444', '#a855f7', '#ec4899']
const fmt = (s: number) => `${Math.floor(s / 60)}:${(s % 60).toFixed(2).padStart(5, '0')}`
const ref = (a: { slug: string; version: number }) => `${a.slug}@v${String(a.version).padStart(3, '0')}`

const QUICK: { label: string; params: Record<string, unknown>; sep?: boolean }[] = [
  { label: tr('Reverse'), params: { reverse: true } },
  { label: tr('Boomerang (back and forth)'), params: { pingpong: true } },
  { label: tr('Repeat 2×'), params: { loop: 2 } },
  { label: tr('2× faster'), params: { speed: 2 }, sep: true },
  { label: tr('0.5× slow motion'), params: { speed: 0.5 } },
  { label: tr('Smooth 24 fps (interpolate)'), params: { fps: 24, smooth_fps: true } },
  { label: tr('Fade in and out'), params: { fade_in: 0.5, fade_out: 0.5 }, sep: true },
  { label: tr('Remove audio'), params: { mute: true } },
  { label: tr('Downscale to 720 px wide'), params: { width: 720 } },
]

/** Video editor: player, timeline with markers and selection, manual and AI editing. */
export function VideoViewer({ url, asset, project }: ViewerProps) {
  const v = useRef<HTMLVideoElement>(null)
  const bar = useRef<HTMLDivElement>(null)
  const nav = useNavigate()
  const info = (asset.extra?.video ?? {}) as { fps?: number; duration?: number; width?: number; height?: number; has_audio?: boolean }
  const [dur, setDur] = useState(info.duration ?? 0)
  const [t, setT] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [loop, setLoop] = useState(true)
  const [rate, setRate] = useState(1)
  const [sel, setSel] = useState<Sel>(null)
  const [markers, setMarkers] = useState<Marker[]>(((asset.extra?.markers as Marker[]) ?? []).map((m) => ({ ...m })))
  const [aiPrompt, setAiPrompt] = useState('')
  const [audio, setAudio] = useState<string | undefined>()
  const drag = useRef<number | null>(null)
  const { submit, busy } = useJobNav(project, tr('Processing video…'))
  const fps = info.fps || 24
  const dirtyMarkers = JSON.stringify(markers) !== JSON.stringify(asset.extra?.markers ?? [])

  useEffect(() => {
    setMarkers(((asset.extra?.markers as Marker[]) ?? []).map((m) => ({ ...m })))
    setSel(null)
  }, [asset.slug, asset.version, asset.extra?.markers])

  useEffect(() => {
    const el = v.current
    if (!el) return
    let raf = 0
    const tick = () => {
      setT(el.currentTime)
      if (sel && loop && !el.paused && el.currentTime >= sel.b) el.currentTime = sel.a
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [sel, loop])

  const seek = (x: number) => {
    if (v.current) v.current.currentTime = Math.max(0, Math.min(dur, x))
  }
  const toggle = () => {
    const el = v.current
    if (!el) return
    if (el.paused) {
      if (sel && (el.currentTime < sel.a || el.currentTime >= sel.b)) el.currentTime = sel.a
      void el.play()
    } else el.pause()
  }
  const step = (n: number) => {
    v.current?.pause()
    seek(t + n / fps)
  }
  const addMarker = () => {
    const label = `m${markers.length + 1}`
    setMarkers([...markers, { t: Number(t.toFixed(3)), label, color: COLORS[markers.length % COLORS.length] }].sort((a, b) => a.t - b.t))
  }
  const setIn = () => setSel({ a: t, b: Math.max(t + 0.1, sel?.b ?? dur) })
  const setOut = () => setSel({ a: Math.min(sel?.a ?? 0, t - 0.1), b: t })

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return
      if (e.code === 'Space') { e.preventDefault(); toggle() }
      else if (e.key === 'ArrowLeft') step(e.shiftKey ? -10 : -1)
      else if (e.key === 'ArrowRight') step(e.shiftKey ? 10 : 1)
      else if (e.key === 'm') addMarker()
      else if (e.key === 'i') setIn()
      else if (e.key === 'o') setOut()
      else if (e.key === 'Escape') setSel(null)
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  })

  const timeAt = (e: React.PointerEvent) => {
    const r = bar.current!.getBoundingClientRect()
    return Math.max(0, Math.min(dur, ((e.clientX - r.left) / r.width) * dur))
  }
  const pct = (x: number) => `${(x / Math.max(dur, 0.001)) * 100}%`
  const run = (pipeline: string, params: Record<string, unknown>, msg?: string) =>
    submit(pipeline, { input_asset: ref(asset), ...params }, undefined, msg)

  const saveFrame = async () => {
    const el = v.current
    if (!el) return
    const c = document.createElement('canvas')
    c.width = el.videoWidth
    c.height = el.videoHeight
    c.getContext('2d')!.drawImage(el, 0, 0)
    const blob = await new Promise<Blob>((res) => c.toBlob((b) => res(b!), 'image/png'))
    const av = await api.uploadAsset(project.slug, blob, { modality: '2d', kind: 'image', filename: `${asset.slug}-frame.png`, name: `${asset.slug} @ ${fmt(t)}`, parent: ref(asset) })
    toast.success(tr('Frame saved as {slug}', { slug: av.slug }), { action: { label: tr('Open'), onClick: () => nav(`/p/${project.slug}/a/${av.slug}/${av.version}`) } })
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto p-3">
      <div className="relative flex min-h-[220px] flex-1 items-center justify-center rounded-md bg-black">
        <video
          ref={v}
          src={url}
          className="max-h-full max-w-full"
          loop={loop && !sel}
          playsInline
          onLoadedMetadata={(e) => setDur(e.currentTarget.duration)}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onClick={toggle}
          crossOrigin="anonymous"
        />
      </div>

      {/* timeline */}
      <div className="select-none">
        <div
          ref={bar}
          className="relative h-10 cursor-pointer touch-none rounded bg-muted"
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId)
            drag.current = timeAt(e)
            seek(drag.current)
          }}
          onPointerMove={(e) => {
            if (drag.current === null) return
            const x = timeAt(e)
            if (Math.abs(x - drag.current) > dur / 150) setSel({ a: Math.min(x, drag.current), b: Math.max(x, drag.current) })
            seek(x)
          }}
          onPointerUp={() => (drag.current = null)}
        >
          {sel && <div className="absolute inset-y-0 bg-sky-500/25 ring-1 ring-sky-400" style={{ left: pct(sel.a), width: pct(sel.b - sel.a) }} />}
          {markers.map((m, i) => (
            <div key={i} className="absolute inset-y-0 w-0.5" style={{ left: pct(m.t), background: m.color }} title={`${m.label} — ${fmt(m.t)}`}>
              <span className="absolute -top-0.5 left-1 text-[10px] font-medium whitespace-nowrap" style={{ color: m.color }}>{m.label}</span>
            </div>
          ))}
          <div className="absolute inset-y-0 w-0.5 bg-white" style={{ left: pct(t) }} />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        <Button size="sm" onClick={toggle}>{playing ? <Pause /> : <Play />}</Button>
        <Button size="sm" variant="outline" onClick={() => step(-1)} title={tr('previous frame (←)')}><ChevronLeft /></Button>
        <Button size="sm" variant="outline" onClick={() => step(1)} title={tr('next frame (→)')}><ChevronRight /></Button>
        <Button size="sm" variant={loop ? 'default' : 'outline'} onClick={() => setLoop(!loop)} title={tr('loop')}><Repeat /></Button>
        <select value={rate} onChange={(e) => { const r = Number(e.target.value); setRate(r); if (v.current) v.current.playbackRate = r }} className="h-7 rounded border bg-background px-1 text-xs">
          {[0.25, 0.5, 1, 1.5, 2].map((r) => <option key={r} value={r}>{r}×</option>)}
        </select>
        <span className="font-mono text-xs text-muted-foreground">
          {tr('{fmt} / {fmt2} · frame {round}', { fmt: fmt(t), fmt2: fmt(dur), round: Math.round(t * fps) })}
          {sel && tr(' · section {fmt}–{fmt2} ({b} s)', { fmt: fmt(sel.a), fmt2: fmt(sel.b), b: (sel.b - sel.a).toFixed(2) })}
        </span>
        <div className="ml-auto flex flex-wrap gap-1.5">
          <Button size="sm" variant="outline" onClick={setIn} title={tr('start of range (i)')}>{tr('[ in')}</Button>
          <Button size="sm" variant="outline" onClick={setOut} title={tr('end of range (o)')}>{tr('out ]')}</Button>
          {sel && <Button size="sm" variant="ghost" onClick={() => setSel(null)}><X /></Button>}
          <Button size="sm" variant="outline" onClick={addMarker} title={tr('marker at the current time (m)')}><Bookmark />{' '}{tr('Mark')}</Button>
          <Button size="sm" variant="outline" onClick={saveFrame} title={tr('saves the current frame as a 2D image')}><ImageIcon />{' '}{tr('Frame')}</Button>
        </div>
      </div>

      {/* manual editing */}
      <div className="flex flex-wrap items-center gap-1.5 border-t pt-2">
        <Film className="size-4 text-muted-foreground" />
        <Button size="sm" variant="outline" disabled={!sel || busy} onClick={() => sel && run('video.edit', { trim_start: sel.a, trim_end: sel.b })}>
          <Scissors />{' '}{tr('Keep range')}
        </Button>
        <Button size="sm" variant="outline" disabled={!sel || busy} onClick={() => sel && run('video.edit', { ops: [{ op: 'cut', start: sel.a, end: sel.b }] })}>
          <Trash2 />{' '}{tr('Remove range')}
        </Button>
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button size="sm" variant="outline" disabled={busy}><Wand2 />{' '}{tr('Effects')}</Button>} />
          <DropdownMenuContent className="w-60">
            {QUICK.map((q) => [
              q.sep ? <DropdownMenuSeparator key={q.label + 's'} /> : null,
              <DropdownMenuItem key={q.label} onClick={() => run('video.edit', q.params)}>{q.label}</DropdownMenuItem>,
            ])}
          </DropdownMenuContent>
        </DropdownMenu>
        <div className="flex items-center gap-1">
          <Music className="size-4 text-muted-foreground" />
          <div className="w-44"><AssetPicker project={project.slug} value={audio} onChange={setAudio} modality="audio" placeholder={tr('Audio track…')} /></div>
          <Button size="sm" variant="outline" disabled={!audio || busy} onClick={() => run('video.edit', { audio_asset: audio, audio_mode: info.has_audio ? 'mix' : 'replace', audio_offset: sel?.a ?? 0 })}>
            {tr('Apply')}
          </Button>
        </div>
      </div>

      {/* AI */}
      <div className="flex flex-wrap items-center gap-1.5 border-t pt-2">
        <Sparkles className="size-4 text-muted-foreground" />
        <Input value={aiPrompt} onChange={(e) => setAiPrompt(e.target.value)} placeholder={sel ? tr('what should happen in the selected range…') : tr('what happens next… (or select a range)')} className="h-8 min-w-60 flex-1" />
        <Button size="sm" disabled={!sel || !aiPrompt.trim() || busy} title={tr('regenerates the range with AI keeping the end frames (Wan 14B)')}
          onClick={() => sel && run('video.regen_segment', { start: sel.a, end: sel.b, prompt: aiPrompt }, tr('Regenerating section…'))}>
          {tr('Regenerate range')}
        </Button>
        <Button size="sm" variant="outline" disabled={busy} onClick={() => run('video.extend', { prompt: aiPrompt, seconds: 4 }, tr('Extending…'))}>
          {tr('Extend +4 s')}
        </Button>
      </div>

      {/* markers */}
      {markers.length > 0 && (
        <div className="grid gap-1 border-t pt-2">
          {markers.map((m, i) => (
            <div key={i} className="flex items-center gap-2 text-xs">
              <input type="color" value={m.color} onChange={(e) => setMarkers(markers.map((x, j) => (j === i ? { ...x, color: e.target.value } : x)))} className="h-5 w-6 cursor-pointer rounded border bg-transparent" />
              <button className="font-mono text-muted-foreground hover:text-foreground" onClick={() => seek(m.t)}>{fmt(m.t)}</button>
              <Input value={m.label} onChange={(e) => setMarkers(markers.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))} className="h-6 max-w-48 text-xs" />
              <Button size="xs" variant="ghost" onClick={() => setMarkers(markers.map((x, j) => (j === i ? { ...x, t: Number(t.toFixed(3)) } : x)).sort((a, b) => a.t - b.t))} title={tr('move to the current time')}>{tr('↦ now')}</Button>
              <Button size="xs" variant="ghost" onClick={() => { const n = markers[i + 1]; setSel({ a: m.t, b: n ? n.t : dur }) }} title={tr('select up to the next marker')}>{tr('section')}</Button>
              <Button size="xs" variant="ghost" onClick={() => setMarkers(markers.filter((_, j) => j !== i))}><X /></Button>
            </div>
          ))}
        </div>
      )}
      {dirtyMarkers && (
        <Button size="sm" className="self-start" disabled={busy} onClick={() => run('video.edit', { markers })}>
          <Save />{' '}{tr('Save markers')}
        </Button>
      )}
      <p className={cn('text-xs text-muted-foreground')}>
        {tr('Space plays · ←/→ frame by frame (Shift = 10) · drag on the timeline or use i/o to select · m marks. Each edit creates a new version.')}
      </p>
    </div>
  )
}
