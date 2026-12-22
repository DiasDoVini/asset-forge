// Context bar (like Aseprite's): only the options that apply to the current tool.
import { FlipHorizontal2, FlipVertical2, Grid2x2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { BRUSH_SHAPES, INKS, type BrushShape, type Ink, type Symmetry } from './paint'
import type { SelMode } from './selection'
import { SELECT_TOOLS, type Tool, type ToolOptions } from './tools'
import type { Algo } from './transform'
import { tr } from '@/core/i18n'

const SEL_MODES: { id: SelMode; title: string; hint: string }[] = [
  { id: 'replace', title: tr('New'), hint: tr('replaces the selection') },
  { id: 'add', title: '+', hint: tr('add (Shift)') },
  { id: 'subtract', title: '−', hint: tr('subtract (Alt)') },
  { id: 'intersect', title: '∩', hint: tr('intersect (Shift+Alt)') },
]

export type FloatState = { x: number; y: number; w: number; h: number; angle: number }

/** Bar shown while transforming a floating selection (pasted or lifted). */
export function TransformBar({ f, algo, setAlgo, onChange, onFlip, onRotate, onApply, onCancel }: {
  f: FloatState
  algo: Algo
  setAlgo: (a: Algo) => void
  onChange: (p: Partial<FloatState>) => void
  onFlip: (axis: 'h' | 'v') => void
  onRotate: (deg: number) => void
  onApply: () => void
  onCancel: () => void
}) {
  const field = (label: string, v: number, k: keyof FloatState, step = 1) => (
    <label className="flex items-center gap-1 text-muted-foreground">
      {label}
      <Input
        key={`${k}${Math.round(v * 100)}`}
        type="number"
        step={step}
        className="h-6 w-16 px-1 text-xs"
        defaultValue={Math.round(v * 100) / 100}
        onBlur={(e) => onChange({ [k]: Number(e.target.value) || 0 })}
        onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
      />
    </label>
  )
  return (
    <div className="flex h-8 items-center gap-1.5 overflow-x-auto border-b bg-primary/5 px-2 text-xs whitespace-nowrap">
      <span className="font-medium">{tr('Transform')}</span>
      {field('X', f.x, 'x')}
      {field('Y', f.y, 'y')}
      {field('L', f.w, 'w')}
      {field('A', f.h, 'h')}
      {field(tr('Angle'), f.angle, 'angle', 1)}
      <select className="h-6 rounded border bg-transparent px-1" value={algo} onChange={(e) => setAlgo(e.target.value as Algo)} title={tr('Rotation/scale algorithm')}>
        <option value="rotsprite">{tr('RotSprite (pixel art)')}</option>
        <option value="nearest">{tr('Nearest neighbor')}</option>
      </select>
      <Button size="icon-xs" variant="ghost" title={tr('Flip horizontally')} onClick={() => onFlip('h')}><FlipHorizontal2 /></Button>
      <Button size="icon-xs" variant="ghost" title={tr('Flip vertically')} onClick={() => onFlip('v')}><FlipVertical2 /></Button>
      <Button size="xs" variant="ghost" title={tr('Rotate 90° counterclockwise')} onClick={() => onRotate(-90)}>↺ 90°</Button>
      <Button size="xs" variant="ghost" title={tr('Rotate 90° clockwise')} onClick={() => onRotate(90)}>↻ 90°</Button>
      <span className="min-w-0 flex-1 truncate text-muted-foreground">{tr('Drag inside to move, on the handles to scale (Shift: proportional), outside the corners to rotate (Shift: 15°)')}</span>
      <Button size="xs" onClick={onApply}>{tr('Apply (Enter)')}</Button>
      <Button size="xs" variant="ghost" onClick={onCancel}>{tr('Cancel (Esc)')}</Button>
    </div>
  )
}

const BRUSH_TOOLS: Tool[] = ['pencil', 'eraser', 'line', 'curve', 'rect', 'ellipse']
const INK_TOOLS: Tool[] = ['pencil', 'line', 'curve', 'rect', 'ellipse', 'polygon', 'contour', 'fill']
const SYM_TOOLS: Tool[] = ['pencil', 'eraser', 'line', 'curve', 'rect', 'ellipse', 'polygon', 'contour', 'fill']

function Sep() {
  return <span className="mx-1 h-4 border-l" />
}

function Toggle({ on, onClick, children, title }: { on: boolean; onClick: () => void; children: React.ReactNode; title?: string }) {
  return (
    <Button size="xs" variant={on ? 'secondary' : 'ghost'} onClick={onClick} title={title}>
      {children}
    </Button>
  )
}

export function ToolOptionsBar({ tool, opts, set, docW, docH }: {
  tool: Tool
  opts: ToolOptions
  set: <K extends keyof ToolOptions>(k: K, v: ToolOptions[K]) => void
  docW: number
  docH: number
}) {
  const shapeOutline = (tool === 'rect' || tool === 'ellipse') && !opts.filled
  const showBrush = BRUSH_TOOLS.includes(tool) && (tool !== 'rect' && tool !== 'ellipse' ? true : shapeOutline)
  const sym = opts.symmetry
  const setSym = (patch: Partial<Symmetry>) => {
    const next = { ...sym, ...patch }
    if (next.mode !== 'none' && sym.mode === 'none' && !sym.x && !sym.y) Object.assign(next, { x: docW / 2, y: docH / 2 })
    set('symmetry', next)
  }
  const num = (v: string, min: number, max: number) => Math.max(min, Math.min(max, Number(v) || 0))

  return (
    <div className="flex h-8 items-center gap-1 overflow-x-auto overflow-y-hidden border-b px-2 text-xs whitespace-nowrap">
      {showBrush && (
        <>
          <select className="h-6 rounded border bg-transparent px-1" value={opts.brush} onChange={(e) => set('brush', e.target.value as BrushShape)} title={tr('Brush shape')}>
            {BRUSH_SHAPES.map((b) => <option key={b.id} value={b.id}>{b.title}</option>)}
          </select>
          <Input type="number" min={1} max={64} className="h-6 w-12 px-1 text-xs" value={opts.size} onChange={(e) => set('size', num(e.target.value, 1, 64))} title={tr('Brush size ([ and ])')} />
          <span className="text-muted-foreground">px</span>
          <Sep />
        </>
      )}

      {INK_TOOLS.includes(tool) && (
        <>
          <span className="text-muted-foreground">{tr('Ink')}</span>
          <select className="h-6 rounded border bg-transparent px-1" value={opts.ink} onChange={(e) => set('ink', e.target.value as Ink)} title={INKS.find((i) => i.id === opts.ink)?.hint}>
            {INKS.map((i) => <option key={i.id} value={i.id} title={i.hint}>{i.title}</option>)}
          </select>
          <Sep />
        </>
      )}

      {(tool === 'pencil' || tool === 'eraser') && (
        <>
          <Toggle on={opts.pixelPerfect} onClick={() => set('pixelPerfect', !opts.pixelPerfect)} title={tr('Removes the L-shaped elbows from 1 px strokes')}>{tr('Pixel-perfect')}</Toggle>
          <span className="text-muted-foreground">{tr('Stabilizer')}</span>
          <Input type="number" min={0} max={64} className="h-6 w-12 px-1 text-xs" value={opts.stabilizer} onChange={(e) => set('stabilizer', num(e.target.value, 0, 64))} title={tr('Distance (screen px/zoom) the mouse moves before the brush follows; 0 = off')} />
          <Sep />
        </>
      )}

      {(tool === 'rect' || tool === 'ellipse') && (
        <>
          <Toggle on={opts.filled} onClick={() => set('filled', !opts.filled)} title={tr('Filled (U/Shift+U again toggles)')}>{tr('Filled')}</Toggle>
          <span className="text-muted-foreground">{tr('Shift: proportional')}</span>
          <Sep />
        </>
      )}

      {SELECT_TOOLS.includes(tool) && (
        <>
          {SEL_MODES.map((m) => (
            <Toggle key={m.id} on={opts.selMode === m.id} onClick={() => set('selMode', m.id)} title={m.hint}>{m.title}</Toggle>
          ))}
          <Sep />
          {(tool === 'wand' || tool === 'sel_color') && (
            <>
              <span className="text-muted-foreground">{tr('Tolerance')}</span>
              <Input type="number" min={0} max={255} className="h-6 w-14 px-1 text-xs" value={opts.tolerance} onChange={(e) => set('tolerance', num(e.target.value, 0, 255))} />
              <Toggle on={opts.sampleAll} onClick={() => set('sampleAll', !opts.sampleAll)} title={tr('Compare on the composite of all layers')}>
                {opts.sampleAll ? tr('All layers') : tr('Current layer')}
              </Toggle>
              <Sep />
            </>
          )}
          <span className="min-w-0 flex-1 truncate text-muted-foreground" title={tr('Ctrl+A all, Ctrl+D none, Ctrl+Shift+I invert, Ctrl+C/X/V, Del deletes, V move/transform')}>
            {tr('Ctrl+A all · Ctrl+D none · Ctrl+Shift+I invert · Ctrl+C/X/V · Del deletes · V transform')}
          </span>
        </>
      )}

      {(tool === 'fill' || tool === 'picker') && (
        <>
          {tool === 'fill' && (
            <>
              <Toggle on={opts.contiguous} onClick={() => set('contiguous', !opts.contiguous)} title={tr('Contiguous: only the connected region. Off: all pixels of that color')}>
                {opts.contiguous ? tr('Contiguous') : 'Global'}
              </Toggle>
              <span className="text-muted-foreground">{tr('Tolerance')}</span>
              <Input type="number" min={0} max={255} className="h-6 w-14 px-1 text-xs" value={opts.tolerance} onChange={(e) => set('tolerance', num(e.target.value, 0, 255))} />
            </>
          )}
          <Toggle on={opts.sampleAll} onClick={() => set('sampleAll', !opts.sampleAll)} title={tr('Compare/pick color on the composite of all layers (off: current layer only)')}>
            {opts.sampleAll ? tr('All layers') : tr('Current layer')}
          </Toggle>
          <Sep />
        </>
      )}

      {tool === 'gradient' && (
        <>
          <select className="h-6 rounded border bg-transparent px-1" value={opts.gradient.kind} onChange={(e) => set('gradient', { ...opts.gradient, kind: e.target.value as 'linear' | 'radial' })}>
            <option value="linear">{tr('Linear')}</option>
            <option value="radial">{tr('Radial')}</option>
          </select>
          <select className="h-6 rounded border bg-transparent px-1" value={opts.gradient.dither} onChange={(e) => set('gradient', { ...opts.gradient, dither: e.target.value as ToolOptions['gradient']['dither'] })} title={tr('Ordered dithering: only the two colors, in a pattern (pixel art)')}>
            <option value="bayer2">{tr('Dither 2×2')}</option>
            <option value="bayer4">{tr('Dither 4×4')}</option>
            <option value="bayer8">{tr('Dither 8×8')}</option>
            <option value="none">{tr('Smooth (no dither)')}</option>
          </select>
          <Toggle on={opts.gradient.onlyOpaque} onClick={() => set('gradient', { ...opts.gradient, onlyOpaque: !opts.gradient.onlyOpaque })} title={tr('Only where the layer already has pixels')}>{tr('Pixels only')}</Toggle>
          <span className="text-muted-foreground">{tr('foreground → background color')}</span>
          <Sep />
        </>
      )}

      {SYM_TOOLS.includes(tool) && (
        <>
          <span className="text-muted-foreground">{tr('Symmetry')}</span>
          <Toggle on={sym.mode === 'h' || sym.mode === 'both'} onClick={() => setSym({ mode: sym.mode === 'h' ? 'none' : sym.mode === 'both' ? 'v' : sym.mode === 'v' ? 'both' : 'h' })} title={tr('Horizontal mirror (vertical axis)')}>
            <FlipHorizontal2 />
          </Toggle>
          <Toggle on={sym.mode === 'v' || sym.mode === 'both'} onClick={() => setSym({ mode: sym.mode === 'v' ? 'none' : sym.mode === 'both' ? 'h' : sym.mode === 'h' ? 'both' : 'v' })} title={tr('Vertical mirror (horizontal axis)')}>
            <FlipVertical2 />
          </Toggle>
          {sym.mode !== 'none' && (
            <>
              {(sym.mode === 'h' || sym.mode === 'both') && (
                <Input type="number" step={0.5} min={0} max={docW} className="h-6 w-14 px-1 text-xs" value={sym.x} onChange={(e) => setSym({ x: num(e.target.value, 0, docW) })} title={tr('Vertical axis position (in px; .5 = middle of a pixel)')} />
              )}
              {(sym.mode === 'v' || sym.mode === 'both') && (
                <Input type="number" step={0.5} min={0} max={docH} className="h-6 w-14 px-1 text-xs" value={sym.y} onChange={(e) => setSym({ y: num(e.target.value, 0, docH) })} title={tr('Horizontal axis position')} />
              )}
              <Button size="icon-xs" variant="ghost" title={tr('Center axes')} onClick={() => setSym({ x: docW / 2, y: docH / 2 })}><Grid2x2 /></Button>
            </>
          )}
        </>
      )}

      {tool === 'curve' && <span className="min-w-0 flex-1 truncate text-muted-foreground" title={tr('Drag from one end to the other; then drag the 1st and 2nd controls. Enter applies, Esc cancels.')}>{tr('Drag from one end to the other; then drag the 1st and 2nd controls. Enter applies, Esc cancels.')}</span>}
      {tool === 'polygon' && <span className="min-w-0 flex-1 truncate text-muted-foreground" title={tr('Click the vertices; double-click, Enter or clicking the 1st point closes. Esc cancels.')}>{tr('Click the vertices; double-click, Enter or clicking the 1st point closes. Esc cancels.')}</span>}
      {tool === 'move' && (
        <>
          <span className="text-muted-foreground">{tr('Rotation/scale')}</span>
          <select className="h-6 rounded border bg-transparent px-1" value={opts.algo} onChange={(e) => set('algo', e.target.value as Algo)}>
            <option value="rotsprite">{tr('RotSprite (pixel art)')}</option>
            <option value="nearest">{tr('Nearest neighbor')}</option>
          </select>
          <span className="min-w-0 flex-1 truncate text-muted-foreground">{tr('With a selection: drag inside it to lift and transform (Ctrl+T). Without a selection: moves the whole cel.')}</span>
        </>
      )}
    </div>
  )
}
