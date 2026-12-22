// Painting engine of the sprite editor (Phase 2): brushes, inks, symmetry, pixel-perfect, shapes (ellipse, curve,
// polygon, outline), contiguous/global bucket with tolerance and gradient with dithering.
//
// Model: a stroke (or shape) becomes a SET of pixels; the ink is applied once per pixel against the image from before
// the stroke (`base`). So passing twice over the same pixel in a stroke with alpha does not darken it (as in Aseprite), and
// pixel-perfect can rewrite the path on every move.
import { linePoints, type Pt } from '@/modalities/pixel/tools'
import type { RGBA } from './raster'
import { tr } from '@/core/i18n'

// ---------------------------------------------------------------- brush

export type BrushShape = 'square' | 'circle' | 'hline' | 'vline'

export const BRUSH_SHAPES: { id: BrushShape; title: string }[] = [
  { id: 'square', title: tr('Square') }, { id: 'circle', title: tr('Circle') },
  { id: 'hline', title: tr('Horizontal line') }, { id: 'vline', title: tr('Vertical line') },
]

/** Brush offsets around the point (even size pulls up/left, as in Aseprite). */
export function brushOffsets(shape: BrushShape, size: number): Pt[] {
  if (size <= 1) return [[0, 0]]
  const r0 = -Math.floor((size - 1) / 2)
  const out: Pt[] = []
  if (shape === 'hline') {
    for (let i = 0; i < size; i++) out.push([r0 + i, 0])
    return out
  }
  if (shape === 'vline') {
    for (let i = 0; i < size; i++) out.push([0, r0 + i])
    return out
  }
  const c = (size - 1) / 2
  const rr = (size / 2) ** 2
  for (let dy = 0; dy < size; dy++)
    for (let dx = 0; dx < size; dx++) {
      if (shape === 'circle' && (dx - c) ** 2 + (dy - c) ** 2 > rr - 0.25 * (size > 3 ? 1 : 0)) continue
      out.push([r0 + dx, r0 + dy])
    }
  return out
}

// ---------------------------------------------------------------- symmetry

export type Symmetry = { mode: 'none' | 'h' | 'v' | 'both'; x: number; y: number } // x/y: axis in edge coordinates (8 = between px 7 and 8)

/** Mirrors the points: 'h' mirrors horizontally (vertical axis at x), 'v' vertically (horizontal axis at y). */
export function mirror(pts: Pt[], s: Symmetry): Pt[] {
  if (s.mode === 'none') return pts
  const out = [...pts]
  const mx = (p: Pt): Pt => [Math.round(2 * s.x - p[0] - 1), p[1]]
  const my = (p: Pt): Pt => [p[0], Math.round(2 * s.y - p[1] - 1)]
  for (const p of pts) {
    if (s.mode === 'h' || s.mode === 'both') out.push(mx(p))
    if (s.mode === 'v' || s.mode === 'both') out.push(my(p))
    if (s.mode === 'both') out.push(my(mx(p)))
  }
  return out
}

// ---------------------------------------------------------------- path

/** Connects the mouse points with continuous lines (no gaps). */
export function polyline(points: Pt[]): Pt[] {
  if (points.length === 0) return []
  const out: Pt[] = [points[0]]
  for (let i = 1; i < points.length; i++) {
    const seg = linePoints(points[i - 1][0], points[i - 1][1], points[i][0], points[i][1])
    for (let k = 1; k < seg.length; k++) out.push(seg[k])
  }
  return out
}

/** Pixel-perfect: removes the L-shaped "elbows" from 1 px strokes (the middle pixel when the neighbors touch diagonally). */
export function pixelPerfect(path: Pt[]): Pt[] {
  const out: Pt[] = []
  for (const p of path) {
    const last = out[out.length - 1]
    if (last && last[0] === p[0] && last[1] === p[1]) continue
    out.push(p)
    while (out.length >= 3) {
      const [a, b, c] = out.slice(-3)
      const ortho = (a[0] === b[0] || a[1] === b[1]) && (b[0] === c[0] || b[1] === c[1])
      const diag = Math.abs(a[0] - c[0]) === 1 && Math.abs(a[1] - c[1]) === 1
      if (ortho && diag) out.splice(out.length - 2, 1)
      else break
    }
  }
  return out
}

/** Stabilizer ("rope"): the brush only moves when the mouse gets farther than `dist` px from it. */
export function stabilize(prev: [number, number], target: [number, number], dist: number): [number, number] {
  if (dist <= 0) return target
  const dx = target[0] - prev[0]
  const dy = target[1] - prev[1]
  const d = Math.hypot(dx, dy)
  if (d <= dist) return prev
  const k = (d - dist) / d
  return [prev[0] + dx * k, prev[1] + dy * k]
}

// ---------------------------------------------------------------- shapes

export function rectPoints(a: Pt, b: Pt, filled: boolean): Pt[] {
  const x0 = Math.min(a[0], b[0]), x1 = Math.max(a[0], b[0])
  const y0 = Math.min(a[1], b[1]), y1 = Math.max(a[1], b[1])
  const pts: Pt[] = []
  for (let y = y0; y <= y1; y++)
    for (let x = x0; x <= x1; x++) if (filled || y === y0 || y === y1 || x === x0 || x === x1) pts.push([x, y])
  return pts
}

/** Ellipse inscribed in rectangle a–b (midpoint algorithm, symmetric on both axes, no double pixels). */
export function ellipsePoints(a: Pt, b: Pt, filled: boolean): Pt[] {
  const x0 = Math.min(a[0], b[0]), x1 = Math.max(a[0], b[0])
  const y0 = Math.min(a[1], b[1]), y1 = Math.max(a[1], b[1])
  const w = x1 - x0, h = y1 - y0
  if (w < 2 || h < 2) return rectPoints(a, b, true)
  const cx = (x0 + x1) / 2
  const cy = (y0 + y1) / 2
  const rx = w / 2
  const ry = h / 2
  // per row: the interval [xl, xr] that lies inside the ellipse
  const span = (y: number): [number, number] | null => {
    const dy = (y - cy) / (ry + 0.5)
    if (Math.abs(dy) > 1) return null
    const dx = (rx + 0.5) * Math.sqrt(1 - dy * dy)
    const xl = Math.ceil(cx - dx - 1e-9)
    const xr = Math.floor(cx + dx + 1e-9)
    return xl <= xr ? [Math.max(x0, xl), Math.min(x1, xr)] : null
  }
  const rows: ([number, number] | null)[] = []
  for (let y = y0; y <= y1; y++) rows.push(span(y))
  const pts: Pt[] = []
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i]
    if (!r) continue
    const y = y0 + i
    if (filled) {
      for (let x = r[0]; x <= r[1]; x++) pts.push([x, y])
      continue
    }
    // outline: row pixels not covered by the neighboring rows (closes the sides with no gaps in the steps)
    const up = rows[i - 1]
    const dn = rows[i + 1]
    for (let x = r[0]; x <= r[1]; x++) {
      const inUp = up && x >= up[0] && x <= up[1]
      const inDn = dn && x >= dn[0] && x <= dn[1]
      if (x === r[0] || x === r[1] || !inUp || !inDn) pts.push([x, y])
    }
  }
  return pts
}

/** Cubic Bézier curve a → b with controls c1, c2, densely sampled and joined with lines. */
export function bezierPoints(a: Pt, c1: Pt, c2: Pt, b: Pt): Pt[] {
  const len = Math.hypot(c1[0] - a[0], c1[1] - a[1]) + Math.hypot(c2[0] - c1[0], c2[1] - c1[1]) + Math.hypot(b[0] - c2[0], b[1] - c2[1])
  const n = Math.max(2, Math.ceil(len * 2))
  const raw: Pt[] = []
  for (let i = 0; i <= n; i++) {
    const t = i / n
    const u = 1 - t
    const x = u * u * u * a[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t * t * t * b[0]
    const y = u * u * u * a[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t * t * t * b[1]
    const p: Pt = [Math.round(x), Math.round(y)]
    const last = raw[raw.length - 1]
    if (!last || last[0] !== p[0] || last[1] !== p[1]) raw.push(p)
  }
  return pixelPerfect(polyline(raw))
}

/** Filled polygon (even-odd rule over pixel centers) + the outline, so thin tips are not lost. */
export function polygonPoints(vertices: Pt[]): Pt[] {
  if (vertices.length === 0) return []
  if (vertices.length < 3) return polyline(vertices)
  const ys = vertices.map((v) => v[1])
  const out: Pt[] = []
  for (let y = Math.min(...ys); y <= Math.max(...ys); y++) {
    const cyy = y + 0.5
    const xs: number[] = []
    for (let i = 0; i < vertices.length; i++) {
      const [ax, ay] = vertices[i].map((v) => v + 0.5)
      const [bx, by] = vertices[(i + 1) % vertices.length].map((v) => v + 0.5)
      if ((ay <= cyy && by > cyy) || (by <= cyy && ay > cyy)) xs.push(ax + ((cyy - ay) * (bx - ax)) / (by - ay))
    }
    xs.sort((p, q) => p - q)
    for (let k = 0; k + 1 < xs.length; k += 2)
      for (let x = Math.ceil(xs[k] - 0.5); x <= Math.floor(xs[k + 1] - 0.5); x++) out.push([x, y])
  }
  return [...out, ...polyline([...vertices, vertices[0]])]
}

// ---------------------------------------------------------------- inks

export type Ink = 'simple' | 'alpha' | 'copy' | 'lock_alpha' | 'shading'

export const INKS: { id: Ink; title: string; hint: string }[] = [
  { id: 'simple', title: tr('Simple'), hint: tr('opaque color replaces; with alpha, blends; alpha 0 erases') },
  { id: 'alpha', title: tr('Alpha compositing'), hint: tr('always blends by the color\'s transparency') },
  { id: 'copy', title: tr('Copy alpha+color'), hint: tr('replaces the pixel with the exact color, alpha included') },
  { id: 'lock_alpha', title: tr('Lock alpha'), hint: tr('only changes the color where there is already a pixel; keeps the transparency') },
  { id: 'shading', title: tr('Shading'), hint: tr('swaps each color for its neighbor on the palette ramp (left: next, right: previous)') },
]

export type InkOpts = {
  ink: Ink
  color: RGBA | null // null = erase
  ramp?: RGBA[] // shading: colors in order (dark → light, or as in the palette)
  rampStep?: 1 | -1
}

function blendOver(dst: Uint8ClampedArray, i: number, c: RGBA) {
  const sa = c[3] / 255
  const da = dst[i + 3] / 255
  const ra = sa + da * (1 - sa)
  if (ra <= 0) {
    dst[i] = dst[i + 1] = dst[i + 2] = dst[i + 3] = 0
    return
  }
  for (let k = 0; k < 3; k++) dst[i + k] = Math.round((c[k] * sa + dst[i + k] * da * (1 - sa)) / ra)
  dst[i + 3] = Math.round(ra * 255)
}

/** Applies the ink to the pixels (indices y*w+x) reading from `base` and writing to `out` (which starts as a copy of base). */
export function applyInk(base: Uint8ClampedArray, out: Uint8ClampedArray, pixels: Iterable<number>, o: InkOpts) {
  const ramp = o.ramp ?? []
  for (const p of pixels) {
    const i = p * 4
    out[i] = base[i]
    out[i + 1] = base[i + 1]
    out[i + 2] = base[i + 2]
    out[i + 3] = base[i + 3]
    const c = o.color
    if (o.ink === 'shading') {
      if (!base[i + 3]) continue
      const k = ramp.findIndex((r) => r[0] === base[i] && r[1] === base[i + 1] && r[2] === base[i + 2])
      if (k < 0) continue
      const j = Math.max(0, Math.min(ramp.length - 1, k + (o.rampStep ?? 1)))
      out[i] = ramp[j][0]
      out[i + 1] = ramp[j][1]
      out[i + 2] = ramp[j][2]
      continue
    }
    if (c === null || (o.ink === 'simple' && c[3] === 0)) {
      out[i] = out[i + 1] = out[i + 2] = out[i + 3] = 0
      continue
    }
    switch (o.ink) {
      case 'copy':
        out.set(c, i)
        break
      case 'lock_alpha':
        if (base[i + 3]) {
          out[i] = c[0]
          out[i + 1] = c[1]
          out[i + 2] = c[2]
        }
        break
      case 'alpha':
        blendOver(out, i, c)
        break
      default: // simple
        if (c[3] === 255) out.set(c, i)
        else blendOver(out, i, c)
    }
  }
}

// ---------------------------------------------------------------- stroke → pixels

export type StrokeOpts = {
  w: number; h: number; brush: BrushShape; size: number; symmetry: Symmetry
  /** tiled mode: a stroke leaving through one edge comes back through the other */
  wrap?: 'none' | 'x' | 'y' | 'both'
}

/** Path points → pixel indices (brush + symmetry + clipping to the canvas). */
export function coverage(path: Pt[], o: StrokeOpts, useBrush = true): Set<number> {
  const offs = useBrush ? brushOffsets(o.brush, o.size) : ([[0, 0]] as Pt[])
  const stamped: Pt[] = []
  for (const [x, y] of path) for (const [dx, dy] of offs) stamped.push([x + dx, y + dy])
  const set = new Set<number>()
  const wx = o.wrap === 'x' || o.wrap === 'both'
  const wy = o.wrap === 'y' || o.wrap === 'both'
  for (let [x, y] of mirror(stamped, o.symmetry)) {
    if (wx) x = ((x % o.w) + o.w) % o.w
    if (wy) y = ((y % o.h) + o.h) % o.h
    if (x >= 0 && y >= 0 && x < o.w && y < o.h) set.add(y * o.w + x)
  }
  return set
}

// ---------------------------------------------------------------- bucket

export type FillOpts = { contiguous: boolean; tolerance: number; diagonal?: boolean }

const dist = (d: Uint8ClampedArray, i: number, r: number, g: number, b: number, a: number) => {
  // transparent counts as a single color (ignores the hidden RGB)
  if (d[i + 3] === 0 && a === 0) return 0
  return Math.max(Math.abs(d[i] - r), Math.abs(d[i + 1] - g), Math.abs(d[i + 2] - b), Math.abs(d[i + 3] - a))
}

/** Pixels to be painted by the bucket. `sample` is where the color is compared (the layer or the composite of all). */
export function fillRegion(sample: Uint8ClampedArray, w: number, h: number, x: number, y: number, o: FillOpts): Set<number> {
  const out = new Set<number>()
  if (x < 0 || y < 0 || x >= w || y >= h) return out
  const s = (y * w + x) * 4
  const [r, g, b, a] = [sample[s], sample[s + 1], sample[s + 2], sample[s + 3]]
  const match = (p: number) => dist(sample, p * 4, r, g, b, a) <= o.tolerance
  if (!o.contiguous) {
    for (let p = 0; p < w * h; p++) if (match(p)) out.add(p)
    return out
  }
  const seen = new Uint8Array(w * h)
  const stack = [y * w + x]
  seen[stack[0]] = 1
  while (stack.length) {
    const p = stack.pop()!
    if (!match(p)) continue
    out.add(p)
    const px = p % w
    const py = (p / w) | 0
    const nb: [number, number][] = [[px - 1, py], [px + 1, py], [px, py - 1], [px, py + 1]]
    if (o.diagonal) nb.push([px - 1, py - 1], [px + 1, py - 1], [px - 1, py + 1], [px + 1, py + 1])
    for (const [nx, ny] of nb) {
      if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue
      const q = ny * w + nx
      if (!seen[q]) {
        seen[q] = 1
        stack.push(q)
      }
    }
  }
  return out
}

// ---------------------------------------------------------------- gradient

export type GradientOpts = { kind: 'linear' | 'radial'; dither: 'none' | 'bayer2' | 'bayer4' | 'bayer8'; from: RGBA; to: RGBA }

const BAYER: Record<string, number[][]> = {
  bayer2: [[0, 2], [3, 1]],
  bayer4: [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]],
  bayer8: (() => {
    const m: number[][] = []
    const b4 = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]
    for (let y = 0; y < 8; y++) {
      m.push([])
      for (let x = 0; x < 8; x++) m[y].push(4 * b4[y % 4][x % 4] + [[0, 2], [3, 1]][(y / 4) | 0][(x / 4) | 0])
    }
    return m
  })(),
}

/** Gradient from a to b over the given pixels. With dithering, each pixel gets only one of the two colors (pixel art). */
export function gradientInto(out: Uint8ClampedArray, base: Uint8ClampedArray, w: number, pixels: Iterable<number>, a: Pt, b: Pt, o: GradientOpts) {
  const vx = b[0] - a[0]
  const vy = b[1] - a[1]
  const len2 = vx * vx + vy * vy || 1
  const len = Math.sqrt(len2)
  const m = o.dither !== 'none' ? BAYER[o.dither] : null
  const n = m ? m.length * m.length : 1
  for (const p of pixels) {
    const x = p % w
    const y = (p / w) | 0
    const dx = x - a[0]
    const dy = y - a[1]
    let t = o.kind === 'linear' ? (dx * vx + dy * vy) / len2 : Math.hypot(dx, dy) / len
    t = Math.max(0, Math.min(1, t))
    let c: RGBA
    if (m) {
      const threshold = (m[y % m.length][x % m.length] + 0.5) / n
      c = t > threshold ? o.to : o.from
    } else
      c = [0, 1, 2, 3].map((k) => Math.round(o.from[k] + (o.to[k] - o.from[k]) * t)) as RGBA
    const i = p * 4
    out[i] = base[i]
    out[i + 1] = base[i + 1]
    out[i + 2] = base[i + 2]
    out[i + 3] = base[i + 3]
    if (c[3] === 255) out.set(c, i)
    else blendOver(out, i, c)
  }
}

export function allPixels(w: number, h: number): number[] {
  return Array.from({ length: w * h }, (_, i) => i)
}
