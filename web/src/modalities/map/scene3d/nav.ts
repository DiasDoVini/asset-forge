// Where a hero can walk, for the hero camera: a grid with every floor of each cell (ground, island tops, bridges,
// tunnel floors) joined where the step is not too steep, plus jump pads and portals. Finds paths, travel times from a
// point to everywhere, and what can be seen from a place. Pure: no three.js, no React.
import type { Point } from '../types'

export const MAX_CLIMB = 0.9 // rise / run (~42°), the same limit as walking in first person
const STEP = 0.5 // meters climbed without counting as a slope
const EYE = 1.7

export type NavJump = { x: number; y: number; h: number; to: [number, number, number]; portal: boolean }
export type NavInput = {
  w: number
  h: number
  /** Heights of the floors at a point, any order. */
  floors: (x: number, y: number) => number[]
  blockers: [number, number, number, number][] // x, y, radius, height of the base
  jumps?: NavJump[]
  maxCells?: number
}
/** `jump`: this point is reached through the air (or a portal). */
export type Step = { x: number; y: number; h: number; jump?: 'pad' | 'portal' }

export const jumpTime = (d: number, portal: boolean) => (portal ? 0 : Math.max(0.7, d / 28))

/** Smallest-first queue of node numbers. */
class Heap {
  private k: number[] = []
  private v: number[] = []
  get size() { return this.k.length }
  push(key: number, value: number) {
    const { k, v } = this
    let i = k.length
    k.push(key)
    v.push(value)
    while (i) {
      const p = (i - 1) >> 1
      if (k[p] <= key) break
      k[i] = k[p]
      v[i] = v[p]
      i = p
    }
    k[i] = key
    v[i] = value
  }
  pop(): [number, number] {
    const { k, v } = this
    const top: [number, number] = [k[0], v[0]]
    const key = k.pop()!, value = v.pop()!
    const n = k.length
    if (n) {
      let i = 0
      for (;;) {
        let c = i * 2 + 1
        if (c >= n) break
        if (c + 1 < n && k[c + 1] < k[c]) c++
        if (k[c] >= key) break
        k[i] = k[c]
        v[i] = v[c]
        i = c
      }
      k[i] = key
      v[i] = value
    }
    return top
  }
}

export class Nav {
  readonly cell: number
  readonly cols: number
  readonly rows: number
  /** Floors of cell c: nodes head[c] .. head[c + 1] - 1. */
  readonly head: Int32Array
  readonly height: Float32Array
  readonly cellOf: Int32Array
  private links = new Map<number, { to: number; jump: NavJump }[]>()

  constructor(input: NavInput) {
    const { w, h, floors, blockers, jumps = [], maxCells = 160_000 } = input
    this.cell = Math.max(0.6, Math.sqrt((w * h) / maxCells))
    this.cols = Math.max(1, Math.round(w / this.cell))
    this.rows = Math.max(1, Math.round(h / this.cell))
    const taken = new Map<number, number[]>() // cell -> heights of the bases of what blocks it
    for (const [bx, by, r, base] of blockers) {
      const reach = r + 0.3
      const [c0, r0] = this.at(bx - reach, by - reach), [c1, r1] = this.at(bx + reach, by + reach)
      for (let row = r0; row <= r1; row++) {
        for (let col = c0; col <= c1; col++) {
          const [x, y] = this.center(row * this.cols + col)
          if (Math.hypot(x - bx, y - by) > reach) continue
          const c = row * this.cols + col
          const list = taken.get(c)
          if (list) list.push(base)
          else taken.set(c, [base])
        }
      }
    }
    const heights: number[] = [], cells: number[] = []
    this.head = new Int32Array(this.cols * this.rows + 1)
    for (let c = 0; c < this.cols * this.rows; c++) {
      this.head[c] = heights.length
      const [x, y] = this.center(c)
      const no = taken.get(c)
      for (const f of floors(x, y)) {
        if (no?.some((b) => Math.abs(b - f) < 2.5)) continue
        heights.push(f)
        cells.push(c)
      }
    }
    this.head[this.cols * this.rows] = heights.length
    this.height = Float32Array.from(heights)
    this.cellOf = Int32Array.from(cells)
    for (const j of jumps) {
      const from = this.nearest(j.x, j.y, j.h, 3), to = this.nearest(j.to[0], j.to[1], j.to[2], 4)
      if (from < 0 || to < 0) continue
      this.links.set(from, [...(this.links.get(from) ?? []), { to, jump: j }])
    }
  }

  private at(x: number, y: number): [number, number] {
    return [Math.min(this.cols - 1, Math.max(0, Math.floor(x / this.cell))), Math.min(this.rows - 1, Math.max(0, Math.floor(y / this.cell)))]
  }

  center(c: number): Point {
    return [((c % this.cols) + 0.5) * this.cell, (Math.floor(c / this.cols) + 0.5) * this.cell]
  }

  /** The node closest to a point (height differences count double), or -1. */
  nearest(x: number, y: number, h: number, reach = 6): number {
    const [col, row] = this.at(x, y)
    const k = Math.ceil(reach / this.cell)
    let best = -1, bestD = Infinity
    for (let r = Math.max(0, row - k); r <= Math.min(this.rows - 1, row + k); r++) {
      for (let c = Math.max(0, col - k); c <= Math.min(this.cols - 1, col + k); c++) {
        const i = r * this.cols + c
        const [cx, cy] = this.center(i)
        const flat = Math.hypot(cx - x, cy - y)
        if (flat > reach + this.cell) continue
        for (let n = this.head[i]; n < this.head[i + 1]; n++) {
          const d = flat + Math.abs(this.height[n] - h) * 2
          if (d < bestD) {
            bestD = d
            best = n
          }
        }
      }
    }
    return best
  }

  private climbs(a: number, b: number, d: number): boolean {
    return Math.abs(a - b) <= Math.max(STEP, MAX_CLIMB * d)
  }

  /** The floor of cell `c` someone at height `h` steps onto from `d` meters away, or -1. */
  private step(c: number, h: number, d: number): number {
    let best = -1
    for (let n = this.head[c]; n < this.head[c + 1]; n++) {
      if (this.climbs(this.height[n], h, d) && (best < 0 || Math.abs(this.height[n] - h) < Math.abs(this.height[best] - h))) best = n
    }
    return best
  }

  /** Seconds from `start` to every node (Infinity = cannot get there), stopping early at `goal`. */
  private search(start: number, speed: number, goal = -1): { time: Float32Array; prev: Int32Array; via: Map<number, NavJump> } {
    const N = this.height.length
    const time = new Float32Array(N).fill(Infinity)
    const prev = new Int32Array(N).fill(-1)
    const done = new Uint8Array(N)
    const via = new Map<number, NavJump>() // nodes whose best way in is a jump
    const [gx, gy] = goal >= 0 ? this.center(this.cellOf[goal]) : [0, 0]
    // jumps cover ground faster than walking: with them a straight-line guess could miss the best way
    const guess = goal >= 0 && !this.links.size ? (n: number) => {
      const [x, y] = this.center(this.cellOf[n])
      return Math.hypot(x - gx, y - gy) / speed
    } : () => 0
    const heap = new Heap()
    time[start] = 0
    heap.push(guess(start), start)
    while (heap.size) {
      const n = heap.pop()[1]
      if (done[n]) continue
      done[n] = 1
      if (n === goal) break
      const c = this.cellOf[n], col = c % this.cols, row = Math.floor(c / this.cols), h = this.height[n]
      const relax = (m: number, cost: number, jump?: NavJump) => {
        const t = time[n] + cost
        if (t < time[m] - 1e-6) {
          time[m] = t
          prev[m] = n
          if (jump) via.set(m, jump)
          else via.delete(m)
          heap.push(t + guess(m), m)
        }
      }
      const free: boolean[] = []
      for (const [dc, dr] of [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [-1, 1], [1, -1], [-1, -1]]) {
        const cc = col + dc, rr = row + dr
        if (cc < 0 || rr < 0 || cc >= this.cols || rr >= this.rows) {
          free.push(false)
          continue
        }
        const d = dc && dr ? this.cell * Math.SQRT2 : this.cell
        // no cutting corners between two blocked cells
        if (dc && dr && !(free[dc > 0 ? 0 : 1] && free[dr > 0 ? 2 : 3])) continue
        const m = this.step(rr * this.cols + cc, h, d)
        free.push(m >= 0)
        if (m >= 0) relax(m, Math.hypot(d, this.height[m] - h) / speed)
      }
      for (const l of this.links.get(n) ?? []) relax(l.to, jumpTime(Math.hypot(l.jump.to[0] - l.jump.x, l.jump.to[1] - l.jump.y), l.jump.portal), l.jump)
    }
    return { time, prev, via }
  }

  times(x: number, y: number, h: number, speed: number): Float32Array {
    const from = this.nearest(x, y, h)
    return from < 0 ? new Float32Array(this.height.length).fill(Infinity) : this.search(from, speed).time
  }

  /** Can someone walk in a straight line between two nodes? */
  private straight(a: number, b: number): boolean {
    const [ax, ay] = this.center(this.cellOf[a]), [bx, by] = this.center(this.cellOf[b])
    const len = Math.hypot(bx - ax, by - ay)
    const k = Math.max(1, Math.ceil(len / (this.cell * 0.4)))
    let h = this.height[a], last = this.cellOf[a]
    for (let i = 1; i <= k; i++) {
      const [c, r] = this.at(ax + ((bx - ax) * i) / k, ay + ((by - ay) * i) / k)
      const cell = r * this.cols + c
      if (cell === last) continue
      const n = this.step(cell, h, this.cell)
      if (n < 0) return false
      h = this.height[n]
      last = cell
    }
    return Math.abs(h - this.height[b]) < STEP
  }

  /** Way between two points, with the straight stretches joined; null = there is none. */
  path(from: [number, number, number], to: [number, number, number], speed = 6): { steps: Step[]; seconds: number } | null {
    const a = this.nearest(...from), b = this.nearest(...to)
    if (a < 0 || b < 0) return null
    const { time, prev, via } = this.search(a, speed, b)
    if (!Number.isFinite(time[b])) return null
    const nodes: number[] = []
    for (let n = b; n >= 0; n = prev[n]) nodes.push(n)
    nodes.reverse()
    const point = (n: number): Step => {
      const [x, y] = this.center(this.cellOf[n])
      return { x, y, h: this.height[n] }
    }
    const steps: Step[] = []
    for (let i = 0; i < nodes.length - 1;) {
      const j = via.get(nodes[i + 1])
      if (j) {
        steps.push({ x: j.x, y: j.y, h: j.h }, { x: j.to[0], y: j.to[1], h: j.to[2], jump: j.portal ? 'portal' : 'pad' })
        i++
        continue
      }
      // as far ahead as a straight walk reaches, without skipping a jump
      let end = i + 1
      let limit = i + 1
      while (limit < nodes.length - 1 && limit - i < 200 && !via.has(nodes[limit + 1])) limit++
      for (let lo = i + 1, hi = limit; lo <= hi;) {
        const mid = (lo + hi) >> 1
        if (this.straight(nodes[i], nodes[mid])) {
          end = mid
          lo = mid + 1
        } else hi = mid - 1
      }
      steps.push(point(nodes[end]))
      i = end
    }
    return { steps, seconds: time[b] }
  }
}

/** How far one sees from (x, y, feet) in `rays` directions: the first place hidden by the relief or by something tall. */
export function vision(opts: { x: number; y: number; feet: number; radius: number; rays?: number; size?: [number, number]; ground: (x: number, y: number) => number; tall?: [number, number, number, number, number][] }): Float32Array {
  const { x, y, feet, radius, rays = 120, size, ground, tall = [] } = opts // tall: x, y, radius, base, height
  const eye = feet + EYE
  const out = new Float32Array(rays)
  const near = tall.filter(([tx, ty, r, base, top]) => {
    const d = Math.hypot(tx - x, ty - y)
    return d < radius + r && d > r && base + top > eye && base < eye + 1
  })
  for (let i = 0; i < rays; i++) {
    const a = (i / rays) * Math.PI * 2, dx = Math.cos(a), dy = Math.sin(a)
    let reach = radius
    if (size) { // nothing to see past the edge of the map
      if (dx) reach = Math.min(reach, Math.max(0, ((dx > 0 ? size[0] : 0) - x) / dx))
      if (dy) reach = Math.min(reach, Math.max(0, ((dy > 0 ? size[1] : 0) - y) / dy))
    }
    for (const [tx, ty, r] of near) {
      const along = (tx - x) * dx + (ty - y) * dy
      if (along <= 0) continue
      const off = Math.abs((tx - x) * dy - (ty - y) * dx)
      if (off < r) reach = Math.min(reach, along)
    }
    let top = -Infinity
    for (let d = 1; d <= reach; d += 0.75) {
      const g = ground(x + dx * d, y + dy * d)
      // someone standing there is seen from the knees up
      if ((g + 0.6 - eye) / d < top) {
        reach = d
        break
      }
      top = Math.max(top, (g - eye) / d)
    }
    out[i] = reach
  }
  return out
}
