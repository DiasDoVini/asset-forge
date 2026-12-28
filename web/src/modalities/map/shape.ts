// The shape of a map seen from above: the client side of packages/forge_map/src/forge_map/outline.py. Points are shares
// (0..1) of the map's width and length, so a new size scales the shape. Lines are even-odd: one inside another is a hole.
import { catmullRom, distToPolyline, insertVertex, pointInPolygon, polygonArea } from './geometry'
import type { MapDoc, Outline, OutlineRing, OutlineShape, Point } from './types'

export const SQUARE: Outline = { shape: 'rectangle', sides: 6, angle: 0, hole: 0.5, rings: [], source: '' }
export const outlineFor = (shape: OutlineShape, more: Partial<Outline> = {}): Outline => ({ ...SQUARE, shape, ...more })

const round5 = (v: number) => Math.round(v * 1e5) / 1e5

/** Corners of a regular polygon on the unit circle, the first at the top, clockwise on screen. */
function unit(n: number, angle: number): Point[] {
  return Array.from({ length: n }, (_, i) => {
    const a = ((i * 360) / n - 90 + angle) * (Math.PI / 180)
    return [Math.cos(a), Math.sin(a)] as Point
  })
}

const box = (pts: Point[]) => {
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity]
  for (const [x, y] of pts) {
    x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y)
  }
  return { x0, y0, w: x1 - x0, h: y1 - y0 }
}

/** Width divided by length that keeps the shape regular. */
export function naturalRatio(o: Outline): number {
  if (o.shape !== 'triangle' && o.shape !== 'polygon') return 1
  const b = box(unit(o.shape === 'triangle' ? 3 : o.sides, o.angle))
  return b.w / b.h
}

/** (width, length) in meters with `size` as the longest side. */
export function sizeFor(size: number, ratio: number): [number, number] {
  const r1 = (v: number) => Math.max(4, Math.round(v * 10) / 10)
  return ratio >= 1 ? [r1(size), r1(size / ratio)] : [r1(size * ratio), r1(size)]
}

const curved = new WeakMap<OutlineRing, Point[]>()

/** A closed line as it is built: a curve through the points when `smooth`. */
export function ringLine(r: OutlineRing): Point[] {
  if (!r.smooth || r.points.length < 3) return r.points
  let c = curved.get(r)
  if (!c) {
    const b = box(r.points)
    const step = Math.max(1, (Math.max(b.w, b.h) * 1000) / 256)
    c = catmullRom(r.points.map(([x, y]) => [x * 1000, y * 1000] as Point), true, step).slice(0, -1).map(([x, y]) => [x / 1000, y / 1000] as Point)
    curved.set(r, c)
  }
  return c
}

/** The closed lines of a shape, in shares of the map size. */
export function shares(o: Outline, points = 128): Point[][] {
  switch (o.shape) {
    case 'rectangle': return [[[0, 0], [1, 0], [1, 1], [0, 1]]]
    case 'circle':
    case 'ring': {
      const c = unit(points, 0)
      const at = (k: number) => c.map(([x, y]) => [0.5 + (x * k) / 2, 0.5 + (y * k) / 2] as Point)
      return o.shape === 'circle' ? [at(1)] : [at(1), at(o.hole)]
    }
    case 'triangle':
    case 'polygon': {
      const p = unit(o.shape === 'triangle' ? 3 : o.sides, o.angle)
      const b = box(p)
      return [p.map(([x, y]) => [(x - b.x0) / b.w, (y - b.y0) / b.h] as Point)]
    }
    default: return o.rings.map(ringLine).filter((r) => r.length >= 3)
  }
}

let last: { outline: Outline; w: number; h: number; lines: Point[][] } | null = null

/** The closed lines of the map in meters, or null for a map that fills its rectangle. */
export function outlineLines(doc: Pick<MapDoc, 'outline' | 'size'>): Point[][] | null {
  const o = doc.outline
  if (!o || o.shape === 'rectangle') return null
  const [w, h] = doc.size
  if (last && last.outline === o && last.w === w && last.h === h) return last.lines
  last = { outline: o, w, h, lines: shares(o, 256).map((r) => r.map(([x, y]) => [x * w, y * h] as Point)) }
  return last.lines
}

/** The map is more than a plain sheet: its sea and its sides are meshes of their own. */
export const isShaped = (doc: Pick<MapDoc, 'outline' | 'body'>) => !!doc.outline || !!doc.body

export const insideLines = (lines: Point[][], x: number, y: number) => lines.reduce((n, r) => n + (pointInPolygon(x, y, r) ? 1 : 0), 0) % 2 === 1

export function onMap(doc: Pick<MapDoc, 'outline' | 'size'>, x: number, y: number): boolean {
  const [w, h] = doc.size
  if (x < 0 || y < 0 || x > w || y > h) return false
  const lines = outlineLines(doc)
  return !lines || insideLines(lines, x, y)
}

/** Square meters of ground: areas of the lines, minus the holes. */
export function area(o: Outline | null | undefined, size: [number, number]): number {
  if (!o || o.shape === 'rectangle') return size[0] * size[1]
  const lines = shares(o, 256)
  const total = lines.reduce((sum, r, i) => {
    const depth = lines.reduce((n, q, j) => n + (j !== i && pointInPolygon(r[0][0], r[0][1], q) ? 1 : 0), 0)
    return sum + (depth % 2 ? -1 : 1) * polygonArea(r)
  }, 0)
  return Math.max(0, total) * size[0] * size[1]
}

/** SVG path of a shape in a w×h box (fill it with fill-rule evenodd). */
export function pathData(o: Outline, w: number, h: number): string {
  return shares(o).map((r) => `M${r.map(([x, y]) => `${(x * w).toFixed(2)} ${(y * h).toFixed(2)}`).join('L')}Z`).join('')
}

// ---------------------------------------------------------------- drawing

/** Douglas-Peucker for a closed line. */
export function simplifyRing(pts: Point[], tolerance: number): Point[] {
  if (pts.length <= 4 || tolerance <= 0) return pts
  let far = 0
  let best = -1
  pts.forEach((p, i) => {
    const d = Math.hypot(p[0] - pts[0][0], p[1] - pts[0][1])
    if (d > best) { best = d; far = i }
  })
  const line = [...pts, pts[0]]
  const keep = new Uint8Array(line.length)
  keep[0] = keep[far] = keep[line.length - 1] = 1
  const todo: [number, number][] = [[0, far], [far, line.length - 1]]
  while (todo.length) {
    const [i, j] = todo.pop()!
    let k = -1
    let d = tolerance
    for (let q = i + 1; q < j; q++) {
      const e = distToPolyline(line[q][0], line[q][1], [line[i], line[j]])
      if (e > d) { d = e; k = q }
    }
    if (k > 0) {
      keep[k] = 1
      todo.push([i, k], [k, j])
    }
  }
  const out = line.slice(0, -1).filter((_, i) => keep[i])
  return out.length >= 3 ? out : pts
}

/** The same shape as points that can be edited. */
export function toDrawing(o: Outline): Outline {
  if (o.shape === 'custom') return o
  const smooth = o.shape === 'circle' || o.shape === 'ring'
  return outlineFor('custom', { rings: shares(o, 24).map((r) => ({ points: r.map(([x, y]) => [round5(x), round5(y)] as Point), smooth })) })
}

/** A freehand stroke (meters) closed into a line of the shape. Null when it is too small to be one. */
export function strokeRing(stroke: Point[], size: [number, number], smooth: boolean, tolerance: number): OutlineRing | null {
  const pts = simplifyRing(stroke, tolerance)
  if (pts.length < 3 || polygonArea(pts) < size[0] * size[1] * 1e-5) return null
  return { points: pts.map(([x, y]) => [round5(x / size[0]), round5(y / size[1])] as Point), smooth }
}

export const withRings = (o: Outline, rings: OutlineRing[]): Outline => ({ ...o, shape: 'custom', rings })

const inMeters = (r: OutlineRing, [w, h]: [number, number]) => r.points.map(([x, y]) => [x * w, y * h] as Point)

export type RingHit = { ring: number; point: number | null }

/** The point or line of a drawing near (x, y) meters: points first, those of the chosen line before the others. */
export function hitRing(o: Outline, size: [number, number], x: number, y: number, reach: number, chosen: number | null): RingHit | null {
  let best: RingHit | null = null
  let d = reach
  const order = o.rings.map((_, i) => i).sort((a, b) => Number(b === chosen) - Number(a === chosen))
  for (const i of order) {
    inMeters(o.rings[i], size).forEach((p, k) => {
      const e = Math.hypot(p[0] - x, p[1] - y)
      if (e < d) { d = e; best = { ring: i, point: k } }
    })
    if (best) return best
  }
  for (const i of order) {
    const line = ringLine(o.rings[i]).map(([a, b]) => [a * size[0], b * size[1]] as Point)
    if (distToPolyline(x, y, line, true) <= reach) return { ring: i, point: null }
  }
  return null
}

export const movePoint = (o: Outline, ring: number, point: number, x: number, y: number, size: [number, number]): Outline =>
  withRings(o, o.rings.map((r, i) => (i === ring ? { ...r, points: r.points.map((p, k) => (k === point ? [round5(x / size[0]), round5(y / size[1])] : p)) } : r)))

export const moveRing = (o: Outline, ring: number, dx: number, dy: number, size: [number, number]): Outline =>
  withRings(o, o.rings.map((r, i) => (i === ring ? { ...r, points: r.points.map(([x, y]) => [round5(x + dx / size[0]), round5(y + dy / size[1])]) } : r)))

export function addPoint(o: Outline, ring: number, x: number, y: number, size: [number, number], reach: number): Outline | null {
  const next = insertVertex(inMeters(o.rings[ring], size), x, y, true, reach)
  return next && withRings(o, o.rings.map((r, i) => (i === ring ? { ...r, points: next.map(([a, b]) => [round5(a / size[0]), round5(b / size[1])]) } : r)))
}

/** Without a point, or without the whole line when it has only three left or none is given. */
export function removeFromRing(o: Outline, ring: number, point: number | null): Outline {
  if (point === null || o.rings[ring].points.length <= 3) return withRings(o, o.rings.filter((_, i) => i !== ring))
  return withRings(o, o.rings.map((r, i) => (i === ring ? { ...r, points: r.points.filter((_, k) => k !== point) } : r)))
}

/** A drawing whose own box fills the map, and its width divided by its length. */
export function fitDrawing(rings: OutlineRing[], ratio = 1): { outline: Outline; ratio: number } | null {
  const lines = rings.map(ringLine).filter((r) => r.length >= 3)
  if (!lines.length) return null
  const b = box(lines.flat())
  if (b.w <= 0 || b.h <= 0) return null
  return {
    outline: outlineFor('custom', { rings: rings.filter((r) => r.points.length >= 3).map((r) => ({ ...r, points: r.points.map(([x, y]) => [round5((x - b.x0) / b.w), round5((y - b.y0) / b.h)] as Point) })) }),
    ratio: (b.w / b.h) * ratio,
  }
}
