// Floating islands, bridges and tunnels in the 3D view: decodes the server's meshes and answers height questions —
// what an object stands on, and which floor is under someone walking on, over or below the ground. While the user drags
// an island, everything here follows the document at once and the server's new meshes replace it later.
import * as THREE from 'three'
import type { MapDoc, Point, VolumesData } from '../types'
import { islandOutline, pointInPolygon } from '../geometry'

function bytes(b64: string): ArrayBuffer {
  const s = atob(b64)
  const out = new Uint8Array(s.length)
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i)
  return out.buffer
}

export type VolumeMesh = { id: string; kind: 'island' | 'bridge' | 'tunnel' | 'body'; layer: string; parts: { material: string | null; color: string; geometry: THREE.BufferGeometry }[] }
type Grid = { id: string; x0: number; y0: number; cell: number; rows: number; cols: number; altitude: number; bottom: number; top: Float32Array; ring: Point[]; origin: Point }
type Line = { id: string; width: number; line: [number, number, number][] }
type Tube = Line & { height: number; roof: [number, number] | null; s: number[] }

export type Shift = { dx: number; dy: number; dz: number }
const STILL: Shift = { dx: 0, dy: 0, dz: 0 }

/** Closest point of a line of (x, y, height): distance to it, height there and meters along. */
function along(l: Line & { s?: number[] }, x: number, y: number): { d: number; h: number; s: number } {
  let best = { d: Infinity, h: 0, s: 0 }
  for (let i = 0; i < l.line.length - 1; i++) {
    const a = l.line[i], b = l.line[i + 1]
    const dx = b[0] - a[0], dy = b[1] - a[1]
    const t = Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / Math.max(1e-9, dx * dx + dy * dy)))
    const d = Math.hypot(a[0] + dx * t - x, a[1] + dy * t - y)
    if (d < best.d) best = { d, h: a[2] + (b[2] - a[2]) * t, s: l.s ? l.s[i] + (l.s[i + 1] - l.s[i]) * t : 0 }
  }
  return best
}

export class Volumes {
  meshes: VolumeMesh[] = []
  islands = new Map<string, Grid>()
  bridges = new Map<string, Line>()
  tunnels = new Map<string, Tube>()
  holes: [number, number][] = []
  /** Set by the scene on every document change (see `follow`). */
  shifts = new Map<string, Shift>()

  constructor(data?: VolumesData, doc?: MapDoc) {
    if (!data || !doc) return
    this.meshes = data.volumes.map((v) => ({
      id: v.id, kind: v.kind, layer: v.layer,
      parts: v.parts.map((p) => {
        const g = new THREE.BufferGeometry()
        g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(bytes(p.position)), 3))
        g.setAttribute('normal', new THREE.BufferAttribute(new Float32Array(bytes(p.normal)), 3))
        g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(bytes(p.uv)), 2))
        g.setIndex(new THREE.BufferAttribute(new Uint32Array(bytes(p.index)), 1))
        g.computeBoundingSphere()
        g.computeBoundingBox()
        return { material: p.material, color: p.color, geometry: g }
      }),
    }))
    for (const i of data.islands) {
      const src = doc.islands?.find((x) => x.id === i.id)
      if (src) this.islands.set(i.id, { ...i, top: new Float32Array(bytes(i.top)), ring: islandOutline(src), origin: src.polygon[0] })
    }
    for (const b of data.bridges) this.bridges.set(b.id, b)
    for (const t of data.tunnels) this.tunnels.set(t.id, t)
    this.holes = data.holes
  }

  dispose() {
    for (const m of this.meshes) for (const p of m.parts) p.geometry.dispose()
  }

  /** How far each island of the document is from where its mesh was built. */
  follow(doc: MapDoc) {
    this.shifts = new Map()
    for (const i of doc.islands ?? []) {
      const g = this.islands.get(i.id)
      if (!g || !i.polygon.length) continue
      this.shifts.set(i.id, { dx: i.polygon[0][0] - g.origin[0], dy: i.polygon[0][1] - g.origin[1], dz: i.altitude != null ? i.altitude - g.altitude : 0 })
    }
  }

  shift(id: string): Shift {
    return this.shifts.get(id) ?? STILL
  }

  private top(g: Grid, x: number, y: number): number {
    const s = this.shift(g.id)
    const fx = Math.min(g.cols - 1, Math.max(0, (x - s.dx - g.x0) / g.cell)), fy = Math.min(g.rows - 1, Math.max(0, (y - s.dy - g.y0) / g.cell))
    const c = Math.min(g.cols - 2, Math.floor(fx)), r = Math.min(g.rows - 2, Math.floor(fy))
    const tx = fx - c, ty = fy - r
    const at = (rr: number, cc: number) => g.top[rr * g.cols + cc]
    return (at(r, c) * (1 - tx) + at(r, c + 1) * tx) * (1 - ty) + (at(r + 1, c) * (1 - tx) + at(r + 1, c + 1) * tx) * ty + s.dz
  }

  /** Meters at (x, y) on the island, bridge or tunnel `id`; null = there is no such thing (use the ground). */
  height(id: string | null | undefined, x: number, y: number): number | null {
    if (!id) return null
    const g = this.islands.get(id)
    if (g) return this.top(g, x, y)
    const l = this.bridges.get(id) ?? this.tunnels.get(id)
    return l ? along(l, x, y).h : null
  }

  /** The highest island over (x, y). */
  islandAt(x: number, y: number): string | null {
    let best: Grid | null = null
    for (const g of this.islands.values()) {
      const s = this.shift(g.id)
      if (pointInPolygon(x - s.dx, y - s.dy, g.ring) && (!best || g.altitude + s.dz > best.altitude + this.shift(best.id).dz)) best = g
    }
    return best?.id ?? null
  }

  /** The tunnel someone at (x, y) with the feet at `feet` is inside of. `reach` extends it past its roofed stretch. */
  tunnelAt(x: number, y: number, feet: number, reach: number): Tube | null {
    for (const t of this.tunnels.values()) {
      if (!t.roof) continue
      const a = along(t, x, y)
      if (a.d <= t.width / 2 && a.s >= t.roof[0] - reach && a.s <= t.roof[1] + reach && feet < a.h + t.height && feet > a.h - 2) return t
    }
    return null
  }

  /** Every floor at (x, y): the ground (unless a tunnel is dug there), island tops, bridges and tunnel floors. */
  floorsAt(x: number, y: number, ground: number, cell: number): number[] {
    const out: number[] = []
    let dug = false
    for (const t of this.tunnels.values()) {
      if (!t.roof) continue
      const a = along(t, x, y)
      if (a.d > t.width / 2 || a.s < t.roof[0] - cell * 2 || a.s > t.roof[1] + cell * 2) continue
      out.push(a.h)
      if (ground < a.h + t.height && ground > a.h - 2) dug = true
    }
    if (!dug) out.push(ground)
    for (const g of this.islands.values()) {
      const s = this.shift(g.id)
      if (pointInPolygon(x - s.dx, y - s.dy, g.ring)) out.push(this.top(g, x, y))
    }
    for (const b of this.bridges.values()) {
      const a = along(b, x, y)
      if (a.d <= b.width / 2) out.push(a.h)
    }
    return out
  }

  /** The highest floor at (x, y) that feet at the height `feet` can stand on or fall to: the ground, an island top, a
   * bridge or a tunnel floor. Null = a wall is in the way (the earth around a tunnel). */
  floor(x: number, y: number, feet: number, ground: number, cell: number, step = 0.7): number | null {
    const inside = this.tunnelAt(x, y, feet, cell * 2)
    if (inside) return along(inside, x, y).h
    let best: number | null = ground <= feet + step ? ground : null
    const offer = (h: number) => { if (h <= feet + step && (best === null || h > best)) best = h }
    for (const g of this.islands.values()) {
      const s = this.shift(g.id)
      if (pointInPolygon(x - s.dx, y - s.dy, g.ring)) offer(this.top(g, x, y))
    }
    for (const b of this.bridges.values()) {
      const a = along(b, x, y)
      if (a.d <= b.width / 2) offer(a.h)
    }
    return best
  }
}
