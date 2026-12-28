// The shape tool of the 2D map editor: moves the points of the map's outline, draws pieces and holes freehand or point by
// point. A map that is not a drawing yet becomes the first line drawn, or has its own line turned into points.
import { useMemo, useRef, useState } from 'react'
import { PenLine, Spline, SquareMousePointer, Trash2, Waypoints } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { tr } from '@/core/i18n'
import { clampToMap } from './geometry'
import type { History } from './history'
import { Check } from './panels'
import { addPoint, hitRing, movePoint, moveRing, outlineFor, removeFromRing, SQUARE, strokeRing, toDrawing, withRings } from './shape'
import type { MapDoc, Outline, Point } from './types'

type Mode = 'edit' | 'freehand' | 'points'
type Grab = { ring: number; point: number | null; at: Point; outline: Outline }

export function useShapeTool(doc: MapDoc, hist: History<MapDoc>, active: boolean) {
  const [mode, setModeState] = useState<Mode>('edit')
  const [smooth, setSmooth] = useState(true)
  const [chosen, setChosen] = useState<{ ring: number; point: number | null } | null>(null)
  const [draft, setDraft] = useState<Point[] | null>(null)
  const grab = useRef<Grab | null>(null)
  const stroke = useRef<Point[] | null>(null)
  const outline = doc.outline ?? SQUARE
  const custom = outline.shape === 'custom'
  const sel = custom && chosen && chosen.ring < outline.rings.length ? chosen : null

  const save = (o: Outline) => hist.commit({ ...doc, outline: o.shape === 'custom' && !o.rings.length ? null : o })
  const add = (pts: Point[], tolerance: number) => {
    const ring = strokeRing(pts.map((p) => clampToMap(p, doc.size)), doc.size, smooth, tolerance)
    if (!ring) return
    const rings = custom ? [...outline.rings, ring] : [ring]
    save(custom ? withRings(outline, rings) : outlineFor('custom', { rings }))
    setChosen({ ring: rings.length - 1, point: null })
  }
  const finish = () => {
    if (mode === 'points' && draft && draft.length >= 3) add(draft, 0)
    setDraft(null)
  }
  const remove = () => {
    if (!sel) return
    save(removeFromRing(outline, sel.ring, sel.point))
    setChosen(sel.point === null || outline.rings[sel.ring].points.length <= 3 ? null : { ring: sel.ring, point: null })
  }

  const handles = useMemo(() => ({
    points: active && custom ? outline.rings.map((r) => r.points.map(([x, y]) => [x * doc.size[0], y * doc.size[1]] as Point)) : null,
    chosen: sel?.ring ?? null,
  }), [active, custom, outline, doc.size, sel?.ring])

  return {
    mode, smooth, custom, draft, handles, sel, setSmooth,
    /** The next point follows the pointer. */
    pointing: mode === 'points' && !!draft,
    ringSmooth: sel ? outline.rings[sel.ring].smooth : null,
    setMode: (m: Mode) => { setModeState(m); setDraft(null) },
    toPoints: () => { save(toDrawing(outline)); setModeState('edit') },
    setRingSmooth: (v: boolean) => sel && save(withRings(outline, outline.rings.map((r, i) => (i === sel.ring ? { ...r, smooth: v } : r)))),
    remove,
    down: (p: Point, reach: number, alt: boolean) => {
      if (mode === 'freehand') {
        stroke.current = [p]
        setDraft([p])
      } else if (mode === 'points') {
        const q = clampToMap(p, doc.size)
        if (draft && draft.length >= 3 && Math.hypot(q[0] - draft[0][0], q[1] - draft[0][1]) <= reach * 1.5) finish()
        else setDraft([...(draft ?? []), q])
      } else if (custom) {
        const hit = hitRing(outline, doc.size, p[0], p[1], reach * 1.3, sel?.ring ?? null)
        setChosen(hit)
        if (!hit) return
        if (alt && hit.point !== null) {
          save(removeFromRing(outline, hit.ring, hit.point))
          setChosen(null)
          return
        }
        hist.checkpoint()
        grab.current = { ...hit, at: p, outline }
      }
    },
    move: (p: Point) => {
      const g = grab.current
      if (stroke.current) {
        stroke.current.push(p)
        setDraft([...stroke.current])
      } else if (g) {
        const [x, y] = clampToMap(p, doc.size)
        hist.live({ ...doc, outline: g.point === null ? moveRing(g.outline, g.ring, p[0] - g.at[0], p[1] - g.at[1], doc.size) : movePoint(g.outline, g.ring, g.point, x, y, doc.size) })
      }
    },
    up: (reach: number) => {
      grab.current = null
      if (!stroke.current) return
      const pts = stroke.current
      stroke.current = null
      setDraft(null)
      add(pts, reach * (smooth ? 0.4 : 0.25))
    },
    double: (p: Point, reach: number) => {
      if (mode === 'points') return finish()
      if (mode !== 'edit' || !custom) return
      const hit = sel ?? hitRing(outline, doc.size, p[0], p[1], reach * 2, null)
      const next = hit && addPoint(outline, hit.ring, p[0], p[1], doc.size, reach * 3)
      if (next) save(next)
    },
    /** True when the key was for this tool. */
    key: (k: string): boolean => {
      if (k === 'Enter' && draft) finish()
      else if (k === 'Escape' && draft) { stroke.current = null; setDraft(null) }
      else if ((k === 'Delete' || k === 'Backspace') && sel) remove()
      else return false
      return true
    },
  }
}

export function ShapeToolbar({ shape: s }: { shape: ReturnType<typeof useShapeTool> }) {
  const modes = [
    { id: 'edit', icon: SquareMousePointer, label: tr('Points') },
    { id: 'freehand', icon: PenLine, label: tr('Freehand') },
    { id: 'points', icon: Waypoints, label: tr('Point by point') },
  ] as const
  return (
    <>
      <div className="flex rounded-md border p-0.5" role="group" aria-label={tr('How to draw')}>
        {modes.map((m) => (
          <Button key={m.id} size="xs" variant={s.mode === m.id ? 'secondary' : 'ghost'} aria-pressed={s.mode === m.id} onClick={() => s.setMode(m.id)}><m.icon />{' '}{m.label}</Button>
        ))}
      </div>
      {s.mode !== 'edit' ? <Check label={tr('smooth')} value={s.smooth} onChange={s.setSmooth} />
        : !s.custom ? <Button size="xs" variant="outline" onClick={s.toPoints}><Spline />{' '}{tr('Turn this shape into points')}</Button>
          : s.sel && (
            <>
              <Check label={tr('smooth')} value={!!s.ringSmooth} onChange={s.setRingSmooth} />
              <Button size="xs" variant="ghost" onClick={s.remove}><Trash2 />{' '}{s.sel.point === null ? tr('Delete the line') : tr('Delete the point')}</Button>
            </>
          )}
      <span className="text-xs text-muted-foreground">
        {s.mode === 'edit' ? (s.custom ? tr('drag points or a line · double-click adds a point · Alt+click removes one') : tr('or draw: the drawing becomes the map'))
          : !s.custom ? tr('the drawing becomes the map')
            : tr('inside the map it makes a hole, outside another piece')}
      </span>
    </>
  )
}
