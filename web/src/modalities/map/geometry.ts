// Pure geometry of the map editor: view transform, curves, hit testing, symmetric editing and document edits.
// Map frame: meters, origin top-left, x right, y down; rotation in degrees clockwise seen from above, 0 = facing +y.
import type { MapDoc, MapObject, Point } from './types'

export type View = { scale: number; ox: number; oy: number } // screen = world * scale + offset

export const toScreen = (v: View, x: number, y: number): Point => [x * v.scale + v.ox, y * v.scale + v.oy]
export const toWorld = (v: View, sx: number, sy: number): Point => [(sx - v.ox) / v.scale, (sy - v.oy) / v.scale]

/** Fits a W×H meter map in a w×h pixel box with a margin. */
export function fitView(w: number, h: number, mapW: number, mapH: number, margin = 16): View {
  const scale = Math.max(0.01, Math.min((w - 2 * margin) / mapW, (h - 2 * margin) / mapH))
  return { scale, ox: (w - mapW * scale) / 2, oy: (h - mapH * scale) / 2 }
}

/** Zooms by `factor` keeping the world point under (sx, sy) fixed. */
export function zoomAt(v: View, factor: number, sx: number, sy: number, min = 0.05, max = 200): View {
  const scale = Math.min(max, Math.max(min, v.scale * factor))
  const k = scale / v.scale
  return { scale, ox: sx - (sx - v.ox) * k, oy: sy - (sy - v.oy) * k }
}

/** Unit vector the object faces for a rotation in degrees (0 = +y, clockwise seen from above). */
export function heading(rotation: number): Point {
  const r = (rotation * Math.PI) / 180
  return [-Math.sin(r), Math.cos(r)]
}

/** Rotation (degrees, 0..360) that faces from (x0, y0) toward (x1, y1). */
export function rotationToward(x0: number, y0: number, x1: number, y1: number): number {
  const deg = (Math.atan2(-(x1 - x0), y1 - y0) * 180) / Math.PI
  return (deg + 360) % 360
}

/** Catmull-Rom spline through the points, sampled every ~step meters (same as the Python side). */
export function catmullRom(pts: Point[], closed = false, step = 1.5): Point[] {
  if (pts.length < 3) return pts.slice()
  const P = closed ? [pts[pts.length - 1], ...pts, pts[0], pts[1]] : [pts[0], ...pts, pts[pts.length - 1]]
  const out: Point[] = []
  for (let i = 1; i < P.length - 2; i++) {
    const [p0, p1, p2, p3] = [P[i - 1], P[i], P[i + 1], P[i + 2]]
    const seg = Math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    const n = Math.max(1, Math.ceil(seg / step))
    for (let j = 0; j < n; j++) {
      const t = j / n
      const t2 = t * t
      const t3 = t2 * t
      const f = (a: number, b: number, c: number, d: number) => 0.5 * (2 * b + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t2 + (-a + 3 * b - 3 * c + d) * t3)
      out.push([f(p0[0], p1[0], p2[0], p3[0]), f(p0[1], p1[1], p2[1], p3[1])])
    }
  }
  out.push(closed ? pts[0] : pts[pts.length - 1])
  return out
}

export function distToSegment(px: number, py: number, a: Point, b: Point): number {
  const dx = b[0] - a[0]
  const dy = b[1] - a[1]
  const len2 = dx * dx + dy * dy
  const t = len2 > 0 ? Math.max(0, Math.min(1, ((px - a[0]) * dx + (py - a[1]) * dy) / len2)) : 0
  return Math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))
}

export function distToPolyline(px: number, py: number, pts: Point[], closed = false): number {
  if (pts.length === 0) return Infinity
  if (pts.length === 1) return Math.hypot(px - pts[0][0], py - pts[0][1])
  let d = Infinity
  for (let i = 0; i < pts.length - 1; i++) d = Math.min(d, distToSegment(px, py, pts[i], pts[i + 1]))
  if (closed) d = Math.min(d, distToSegment(px, py, pts[pts.length - 1], pts[0]))
  return d
}

export function pointInPolygon(x: number, y: number, poly: Point[]): boolean {
  let inside = false
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i]
    const [xj, yj] = poly[j]
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside
  }
  return inside
}

export function polygonArea(poly: Point[]): number {
  let a = 0
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) a += (poly[j][0] + poly[i][0]) * (poly[j][1] - poly[i][1])
  return Math.abs(a / 2)
}

export type Hit =
  | { type: 'object'; id: string }
  | { type: 'path'; id: string; vertex: number | null }
  | { type: 'region'; id: string; vertex: number | null }

export type HitOptions = { radiusOf: (o: MapObject) => number; tolerance: number; hidden?: Set<string>; locked?: Set<string> }

/** What is under the world point (x, y): objects first, then path/region vertices, path lines, region interiors
 * (smallest area first). Hidden or locked layers are skipped. */
export function hitTest(doc: MapDoc, x: number, y: number, o: HitOptions): Hit | null {
  const skip = (layer: string) => o.hidden?.has(layer) || o.locked?.has(layer)
  let best: { d: number; id: string } | null = null
  for (const ob of doc.objects) {
    if (skip(ob.layer)) continue
    const d = Math.hypot(x - ob.x, y - ob.y)
    if (d <= Math.max(o.radiusOf(ob), o.tolerance) && (!best || d < best.d)) best = { d, id: ob.id }
  }
  if (best) return { type: 'object', id: best.id }
  for (const p of doc.paths) {
    if (skip(p.layer)) continue
    const v = p.points.findIndex((q) => Math.hypot(x - q[0], y - q[1]) <= o.tolerance)
    if (v >= 0) return { type: 'path', id: p.id, vertex: v }
  }
  for (const r of doc.regions) {
    if (skip(r.layer)) continue
    const v = r.polygon.findIndex((q) => Math.hypot(x - q[0], y - q[1]) <= o.tolerance)
    if (v >= 0) return { type: 'region', id: r.id, vertex: v }
  }
  for (const p of doc.paths) {
    if (skip(p.layer)) continue
    const line = p.smooth ? catmullRom(p.points, p.closed) : p.points
    if (distToPolyline(x, y, line, p.closed) <= Math.max(p.width / 2, o.tolerance)) return { type: 'path', id: p.id, vertex: null }
  }
  const regions = doc.regions.filter((r) => !skip(r.layer) && pointInPolygon(x, y, r.polygon)).sort((a, b) => polygonArea(a.polygon) - polygonArea(b.polygon))
  return regions.length ? { type: 'region', id: regions[0].id, vertex: null } : null
}

export type Symmetry = 'none' | 'point' | 'mirror_x' | 'mirror_y' | 'diagonal'

/** The symmetric counterpart of a point for symmetric editing (MOBA maps are point-symmetric through the center). */
export function mirrorPoint(p: Point, size: [number, number], sym: Symmetry): Point | null {
  const [W, H] = size
  switch (sym) {
    case 'point': return [W - p[0], H - p[1]]
    case 'mirror_x': return [W - p[0], p[1]]
    case 'mirror_y': return [p[0], H - p[1]]
    case 'diagonal': return [(H - p[1]) * (W / H), (W - p[0]) * (H / W)]
    default: return null
  }
}

/** Rotation of the mirrored counterpart. */
export function mirrorRotation(rotation: number, sym: Symmetry): number {
  switch (sym) {
    case 'point': return (rotation + 180) % 360
    case 'mirror_x': return (360 - rotation) % 360
    case 'mirror_y': return (540 - rotation) % 360
    case 'diagonal': return (450 - rotation) % 360
    default: return rotation
  }
}

/** The other team of a two-team map (for the mirrored copy of a team object). */
export function otherTeam(doc: MapDoc, team: string | null): string | null {
  if (!team || doc.teams.length !== 2) return team
  return doc.teams.find((t) => t.id !== team)?.id ?? team
}

/** Where a jump pad throws the hero (props.target), or null when it is not set. */
export function objectTarget(o: { props: Record<string, unknown> }): Point | null {
  const t = o.props.target
  return Array.isArray(t) && t.length === 2 && t.every((v) => typeof v === 'number' && Number.isFinite(v)) ? [t[0], t[1]] : null
}

export function newId(prefix: string): string {
  return `${prefix}${Math.random().toString(16).slice(2, 10)}`
}

/** Simplifies a freehand stroke: drops points closer than minDist to the last kept one. */
export function thinStroke(pts: Point[], minDist: number): Point[] {
  const out: Point[] = []
  for (const p of pts) {
    const last = out[out.length - 1]
    if (!last || Math.hypot(p[0] - last[0], p[1] - last[1]) >= minDist) out.push(p)
  }
  const end = pts[pts.length - 1]
  if (end && out[out.length - 1] !== end) out.push(end)
  return out
}

export const clampToMap = (p: Point, size: [number, number]): Point => [Math.max(0, Math.min(size[0], p[0])), Math.max(0, Math.min(size[1], p[1]))]
export const snap = (v: number, step: number) => (step > 0 ? Math.round(v / step) * step : v)
export const round2 = (v: number) => Math.round(v * 100) / 100
