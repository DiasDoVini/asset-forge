// Where the shape of a map can come from besides the ready ones: drawn by hand, traced from a picture or an SVG (a file
// or an asset of the project), or a country from the optional ready outlines. Shows the result live.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { Loader2, Trash2, Undo2, Upload } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { Slider } from '@/components/ui/slider'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { tr } from '@/core/i18n'
import { cn } from '@/lib/utils'
import { AssetRefPicker } from './AssetRefPicker'
import { Check, Row } from './panels'
import { fitDrawing, pathData, ringLine, strokeRing } from './shape'
import { mapApi, type Outline, type OutlineRing, type Point, type Traced, type TraceOptions, type TraceSource } from './types'

export type Drawn = { outline: Outline; ratio: number }

/** A shape as a picture, in its own proportions. */
export function ShapePreview({ outline, ratio, className }: { outline: Outline; ratio: number; className?: string }) {
  const [w, h] = ratio >= 1 ? [100, 100 / ratio] : [100 * ratio, 100]
  const d = useMemo(() => pathData(outline, w, h), [outline, w, h])
  return (
    <svg viewBox={`-2 -2 ${w + 4} ${h + 4}`} className={cn('text-primary', className)} role="img" aria-label={tr('Shape of the map')}>
      <path d={d} fill="currentColor" fillOpacity={0.35} fillRule="evenodd" stroke="currentColor" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

const PAD = 1000

function DrawPad({ rings, onChange }: { rings: OutlineRing[]; onChange: (r: OutlineRing[]) => void }) {
  const svg = useRef<SVGSVGElement>(null)
  const [stroke, setStroke] = useState<Point[] | null>(null)
  const [points, setPoints] = useState<Point[] | null>(null)
  const [freehand, setFreehand] = useState(true)
  const [smooth, setSmooth] = useState(true)
  const at = (e: React.PointerEvent): Point => {
    const r = svg.current!.getBoundingClientRect()
    const c = (v: number) => Math.max(0, Math.min(PAD, v))
    return [c(((e.clientX - r.left) / r.width) * PAD), c(((e.clientY - r.top) / r.height) * PAD)]
  }
  const add = (pts: Point[], tolerance: number) => {
    const ring = strokeRing(pts, [PAD, PAD], smooth, tolerance)
    if (ring) onChange([...rings, ring])
  }
  const d = rings.map((r) => `M${ringLine(r).map(([x, y]) => `${x * PAD} ${y * PAD}`).join('L')}Z`).join('')
  const live = stroke ?? points
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex rounded-md border p-0.5" role="group" aria-label={tr('How to draw')}>
          <Button size="xs" variant={freehand ? 'secondary' : 'ghost'} aria-pressed={freehand} onClick={() => { setFreehand(true); setPoints(null) }}>{tr('Freehand')}</Button>
          <Button size="xs" variant={!freehand ? 'secondary' : 'ghost'} aria-pressed={!freehand} onClick={() => setFreehand(false)}>{tr('Point by point')}</Button>
        </div>
        <Check label={tr('smooth')} value={smooth} onChange={setSmooth} />
        <span className="ml-auto" />
        <Button size="xs" variant="ghost" disabled={!rings.length} onClick={() => onChange(rings.slice(0, -1))}><Undo2 />{' '}{tr('Undo the last line')}</Button>
        <Button size="xs" variant="ghost" disabled={!rings.length} onClick={() => onChange([])}><Trash2 />{' '}{tr('Clear')}</Button>
      </div>
      <svg ref={svg} viewBox={`0 0 ${PAD} ${PAD}`} className="mx-auto aspect-square h-[46vh] max-w-full cursor-crosshair touch-none rounded-md border bg-muted/40 text-primary" role="application" aria-label={tr('Drawing area')}
        onPointerDown={(e) => {
          if (e.button !== 0) return
          const p = at(e)
          if (freehand) {
            svg.current!.setPointerCapture(e.pointerId)
            setStroke([p])
          } else if (points && points.length >= 3 && Math.hypot(p[0] - points[0][0], p[1] - points[0][1]) < 25) {
            add(points, 0)
            setPoints(null)
          } else setPoints([...(points ?? []), p])
        }}
        onPointerMove={(e) => { if (stroke) setStroke([...stroke, at(e)]) }}
        onPointerUp={() => { if (stroke) add(stroke, smooth ? 3 : 2); setStroke(null) }}
        onDoubleClick={() => { if (points && points.length >= 3) add(points, 0); setPoints(null) }}>
        <path d={d} fill="currentColor" fillOpacity={0.35} fillRule="evenodd" stroke="currentColor" strokeWidth={2} vectorEffect="non-scaling-stroke" />
        {live && <polyline points={live.map((p) => p.join(',')).join(' ')} fill="none" stroke="currentColor" strokeWidth={2} strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />}
        {points?.map((p, i) => <circle key={i} cx={p[0]} cy={p[1]} r={i ? 6 : 11} fill="currentColor" />)}
      </svg>
      <p className="text-xs text-muted-foreground">
        {freehand ? tr('Draw the edge of the map with the mouse; the line closes by itself.') : tr('Click the corners; click the first one again, or double-click, to close.')}{' '}
        {tr('A line inside another makes a hole, one outside makes another piece.')}
      </p>
    </div>
  )
}

const readFile = (f: File) => new Promise<string>((ok, no) => {
  const r = new FileReader()
  r.onload = () => ok(String(r.result))
  r.onerror = () => no(r.error)
  r.readAsDataURL(f)
})

type Tab = 'draw' | 'file' | 'asset' | 'ready'

export function ShapeDialog({ project, onClose, onPick }: { project: string; onClose: () => void; onPick: (d: Drawn) => void }) {
  const [tab, setTab] = useState<Tab>('draw')
  const [rings, setRings] = useState<OutlineRing[]>([])
  const [file, setFile] = useState<{ data: string; name: string } | null>(null)
  const [asset, setAsset] = useState<string | null>(null)
  const [country, setCountry] = useState('')
  const [q, setQ] = useState('')
  const [opts, setOpts] = useState<TraceOptions>({ mode: 'auto', tolerance: 0.5, detail: 0.002, smooth: false, holes: false, min_piece: 0.001 })
  const [traced, setTraced] = useState<{ tab: Tab; key: string; result: Traced } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const ready = useQuery({ queryKey: ['map-ready-outlines', project], queryFn: () => mapApi.readyOutlines(project), enabled: tab === 'ready' })
  const picker = useRef<HTMLInputElement>(null)

  const source: TraceSource | null = tab === 'file' ? file : tab === 'asset' ? (asset ? { asset } : null) : tab === 'ready' ? (country ? { ready: country } : null) : null
  const key = source ? JSON.stringify([tab, file?.name, file?.data.length, asset, country, opts]) : ''
  useEffect(() => {
    setError(null)
    if (!source) return
    const ctl = new AbortController()
    const t = setTimeout(() => {
      setBusy(true)
      mapApi.trace(project, source, opts, ctl.signal)
        .then((result) => { setTraced({ tab, key, result }); setBusy(false) })
        .catch((e: unknown) => { if (!ctl.signal.aborted) { setError(String(e instanceof Error ? e.message : e)); setBusy(false) } })
    }, 200)
    return () => { clearTimeout(t); ctl.abort(); setBusy(false) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, project])

  const drawn = useMemo(() => fitDrawing(rings), [rings])
  // while a slider moves the last result stays on screen, but only the current one can be used
  const shown = source && traced && traced.tab === tab && !error ? traced.result : null
  const result: Drawn | null = tab === 'draw' ? drawn : traced?.key === key && !error ? traced.result : null
  const set = <K extends keyof TraceOptions>(k: K, v: TraceOptions[K]) => setOpts((o) => ({ ...o, [k]: v }))
  const svgFile = tab === 'file' && !!file && /\.svg$/i.test(file.name)
  const found = (ready.data?.entries ?? []).filter((e) => `${e.title} ${e.group} ${e.id}`.toLowerCase().includes(q.trim().toLowerCase()))

  const slider = (k: 'tolerance' | 'detail' | 'min_piece', min: number, max: number, step: number) => (
    <Slider min={min} max={max} step={step} value={[opts[k]]} onValueChange={(v) => set(k, Array.isArray(v) ? v[0] : (v as number))} />
  )
  const options = (
    <div className="space-y-2">
      {tab !== 'ready' && !svgFile && (
        <>
          <Row label={tr('What is the map')}>
            <NativeSelect size="sm" wrapperClassName="w-full" value={opts.mode} onChange={(e) => set('mode', e.target.value as TraceOptions['mode'])}>
              <option value="auto">{tr('automatic')}</option>
              <option value="alpha">{tr('what is not transparent')}</option>
              <option value="background">{tr('what differs from the background')}</option>
              <option value="dark">{tr('the dark parts')}</option>
              <option value="light">{tr('the light parts')}</option>
            </NativeSelect>
          </Row>
          <Row label={tr('Tolerance')}>{slider('tolerance', 0.02, 0.98, 0.02)}</Row>
        </>
      )}
      <Row label={tr('Simplify')} hint={tr('Fewer points: lighter, and easier to edit')}>{slider('detail', 0, 0.03, 0.0005)}</Row>
      {tab !== 'ready' && <Row label={tr('Ignore small pieces')}>{slider('min_piece', 0, 0.1, 0.001)}</Row>}
      {tab !== 'ready' && <Check label={tr('keep the holes')} value={opts.holes} onChange={(v) => set('holes', v)} />}
      {tab !== 'ready' && <Check label={tr('smooth')} value={opts.smooth} onChange={(v) => set('smooth', v)} />}
      {shown && <p className="text-xs text-muted-foreground">{tr('{points} points · {pieces} pieces · {holes} holes', { points: shown.points, pieces: shown.pieces, holes: shown.holes })}</p>}
      {busy && <p className="flex items-center gap-1 text-xs text-muted-foreground"><Loader2 className="size-3 animate-spin" />{tr('Tracing…')}</p>}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  )
  const preview = (
    <div className="flex h-[46vh] items-center justify-center rounded-md border bg-muted/40 p-3">
      {shown ? <ShapePreview outline={shown.outline} ratio={shown.ratio} className="size-full" />
        : <span className="text-xs text-muted-foreground">{tr('The shape shows here.')}</span>}
    </div>
  )

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{tr('Shape of the map')}</DialogTitle>
          <DialogDescription>{tr('Draw it, or take it from a picture: an island, a logo, a country. You set the size in meters afterwards.')}</DialogDescription>
        </DialogHeader>
        <Tabs value={tab} onValueChange={(v) => setTab(v as Tab)}>
          <TabsList>
            {/* the highlight changes at once with what is shown, without the fade of the other tabs */}
            <TabsTrigger className="transition-none" value="draw">{tr('Draw')}</TabsTrigger>
            <TabsTrigger className="transition-none" value="file">{tr('Picture or SVG')}</TabsTrigger>
            <TabsTrigger className="transition-none" value="asset">{tr('Project asset')}</TabsTrigger>
            <TabsTrigger className="transition-none" value="ready">{tr('Countries')}</TabsTrigger>
          </TabsList>
          <TabsContent value="draw"><DrawPad rings={rings} onChange={setRings} /></TabsContent>
          <TabsContent value="file" className="grid gap-3 sm:grid-cols-[1fr_16rem]">
            {preview}
            <div className="space-y-3">
              <input ref={picker} type="file" className="hidden" accept="image/*,.svg" aria-label={tr('Picture or SVG')} onChange={async (e) => {
                const f = e.target.files?.[0]
                e.target.value = ''
                if (f) setFile({ data: await readFile(f), name: f.name })
              }} />
              <Button size="sm" variant="outline" className="w-full" onClick={() => picker.current?.click()}><Upload />{' '}{tr('Choose a file')}</Button>
              {file && <p className="truncate font-mono text-[11px] text-muted-foreground">{file.name}</p>}
              {options}
            </div>
          </TabsContent>
          <TabsContent value="asset" className="grid gap-3 sm:grid-cols-[1fr_16rem]">
            {preview}
            <div className="space-y-3">
              <AssetRefPicker project={project} value={asset} onChange={setAsset} empty={tr('choose a 2D asset')} />
              {options}
            </div>
          </TabsContent>
          <TabsContent value="ready" className="grid gap-3 sm:grid-cols-[1fr_16rem]">
            {preview}
            {ready.data && !ready.data.installed ? (
              <div className="space-y-2 text-xs text-muted-foreground">
                <p>{tr('Outlines of countries and states are an optional download ({size} MB, {license}).', { size: (ready.data.size / 1e6).toFixed(1), license: ready.data.license })}</p>
                <Button size="sm" variant="outline" nativeButton={false} render={<Link to="/setup" />}>{tr('Open Setup')}</Button>
                <p>{tr('Without it, a picture or an SVG of the country does the same.')}</p>
              </div>
            ) : (
              <div className="space-y-3">
                <Input className="h-8 text-xs" value={q} placeholder={tr('Search')} onChange={(e) => setQ(e.target.value)} />
                <div className="max-h-48 overflow-y-auto rounded-md border">
                  {found.slice(0, 300).map((e) => (
                    <button key={e.id} type="button" className={cn('block w-full truncate px-2 py-1 text-left text-xs hover:bg-muted', country === e.id && 'bg-muted font-medium')} onClick={() => setCountry(e.id)}>
                      {e.title}{e.group && <span className="text-muted-foreground"> · {e.group}</span>}
                    </button>
                  ))}
                </div>
                {options}
              </div>
            )}
          </TabsContent>
        </Tabs>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{tr('Cancel')}</Button>
          <Button disabled={!result} onClick={() => { onPick({ outline: result!.outline, ratio: result!.ratio }); onClose() }}>{tr('Use this shape')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
