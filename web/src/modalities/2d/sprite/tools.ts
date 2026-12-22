// Sprite editor tools: definition, options (with preference saved in the browser) and the pure computation of the result
// of each stroke/shape from the previous image (`base`).
import { useEffect, useState } from 'react'
import { linePoints, type Pt } from '@/modalities/pixel/tools'
import {
  allPixels, applyInk, bezierPoints, coverage, ellipsePoints, gradientInto, pixelPerfect, polygonPoints, polyline, rectPoints,
  type BrushShape, type GradientOpts, type Ink, type Symmetry,
} from './paint'
import type { RGBA } from './raster'
import type { SelMode } from './selection'
import type { Algo } from './transform'
import { tr } from '@/core/i18n'

export type Tool =
  | 'pencil' | 'eraser' | 'fill' | 'gradient' | 'picker' | 'line' | 'curve' | 'rect' | 'ellipse' | 'polygon' | 'contour' | 'move'
  | 'sel_rect' | 'sel_ellipse' | 'lasso' | 'poly_lasso' | 'wand' | 'sel_color' | 'slice' | 'text'

export const SELECT_TOOLS: Tool[] = ['sel_rect', 'sel_ellipse', 'lasso', 'poly_lasso', 'wand', 'sel_color']

export type ToolDef = { id: Tool; label: string; key: string; shift?: boolean }

export const TOOL_DEFS: ToolDef[] = [
  { id: 'pencil', label: tr('Pencil'), key: 'b' },
  { id: 'eraser', label: tr('Eraser'), key: 'e' },
  { id: 'fill', label: tr('Paint bucket'), key: 'g' },
  { id: 'gradient', label: tr('Gradient'), key: 'g', shift: true },
  { id: 'picker', label: tr('Eyedropper'), key: 'i' },
  { id: 'line', label: tr('Line'), key: 'l' },
  { id: 'curve', label: tr('Curve (drag the endpoints, then the 2 controls)'), key: 'l', shift: true },
  { id: 'rect', label: tr('Rectangle'), key: 'u' },
  { id: 'ellipse', label: tr('Ellipse'), key: 'u', shift: true },
  { id: 'polygon', label: tr('Polygon (click the vertices; double-click or Enter closes)'), key: 'd', shift: true },
  { id: 'contour', label: tr('Contour (draw by hand; fills on release)'), key: 'd' },
  { id: 'move', label: tr('Move / transform (with a selection: moves, scales and rotates the selection)'), key: 'v' },
  { id: 'sel_rect', label: tr('Rectangular selection'), key: 'm' },
  { id: 'sel_ellipse', label: tr('Elliptical selection'), key: 'm', shift: true },
  { id: 'lasso', label: tr('Lasso'), key: 'q' },
  { id: 'poly_lasso', label: tr('Polygonal lasso (clicks; Enter closes)'), key: 'q', shift: true },
  { id: 'wand', label: tr('Magic wand'), key: 'w' },
  { id: 'sel_color', label: tr('Select by color (across the whole cel)'), key: 'w', shift: true },
  { id: 'slice', label: tr('Slice (drag to create; click to select and drag to move)'), key: 'c', shift: true },
  { id: 'text', label: tr('Text (click where it starts)'), key: 't' },
]

export type ToolOptions = {
  brush: BrushShape
  size: number
  ink: Ink
  pixelPerfect: boolean
  stabilizer: number // px of "rope"; 0 = off
  symmetry: Symmetry
  filled: boolean // rectangle, ellipse
  contiguous: boolean // bucket
  tolerance: number // bucket 0..255
  sampleAll: boolean // bucket/eyedropper: compares on the composite of all layers
  gradient: { kind: GradientOpts['kind']; dither: GradientOpts['dither']; onlyOpaque: boolean }
  selMode: SelMode // selection: replace, add (Shift), subtract (Alt), intersect (Shift+Alt)
  algo: Algo // transformation: RotSprite or nearest neighbor
}

export const DEFAULT_OPTIONS: ToolOptions = {
  brush: 'square', size: 1, ink: 'simple', pixelPerfect: true, stabilizer: 0,
  symmetry: { mode: 'none', x: 0, y: 0 },
  filled: false, contiguous: true, tolerance: 0, sampleAll: false,
  gradient: { kind: 'linear', dither: 'bayer4', onlyOpaque: false },
  selMode: 'replace', algo: 'rotsprite',
}

const STORE = 'asset-forge.sprite-tools'

/** Tool options, remembered between sessions (only in this browser; fails silently without storage). */
export function useToolOptions() {
  const [opts, setOpts] = useState<ToolOptions>(() => {
    try {
      const raw = localStorage.getItem(STORE)
      if (raw) return { ...DEFAULT_OPTIONS, ...JSON.parse(raw), symmetry: DEFAULT_OPTIONS.symmetry }
    } catch {
      /* no storage */
    }
    return DEFAULT_OPTIONS
  })
  useEffect(() => {
    try {
      const { symmetry: _s, ...keep } = opts
      localStorage.setItem(STORE, JSON.stringify(keep))
    } catch {
      /* no storage */
    }
  }, [opts])
  const set = <K extends keyof ToolOptions>(k: K, v: ToolOptions[K]) => setOpts((o) => ({ ...o, [k]: v }))
  return { opts, set, setOpts }
}

// ---------------------------------------------------------------- strokes

export type StrokeState = {
  tool: Tool
  base: Uint8ClampedArray
  points: Pt[] // mouse points (freehand) or [start, current] for shapes
  color: RGBA | null
  step: 1 | -1 // shading: left +1, right -1
  shift: boolean // proportional shape (square/circle)
}

/** End point with Shift: same width and height (square, circle, 45° line). */
export function constrain(a: Pt, b: Pt, square: boolean): Pt {
  if (!square) return b
  const dx = b[0] - a[0]
  const dy = b[1] - a[1]
  const d = Math.max(Math.abs(dx), Math.abs(dy))
  return [a[0] + Math.sign(dx || 1) * d, a[1] + Math.sign(dy || 1) * d]
}

export type Ctx = { w: number; h: number; opts: ToolOptions; ramp: RGBA[]; wrap?: 'none' | 'x' | 'y' | 'both' }

/** Result of the stroke/shape: the cel's new image. */
export function strokeResult(s: StrokeState, c: Ctx, extra?: { curve?: [Pt, Pt, Pt, Pt]; polygon?: Pt[]; gradTo?: RGBA }): Uint8ClampedArray {
  const { w, h, opts } = c
  const so = { w, h, brush: opts.brush, size: opts.size, symmetry: opts.symmetry, wrap: c.wrap }
  const out = s.base.slice()
  const ink = (pixels: Iterable<number>, color = s.color) =>
    applyInk(s.base, out, pixels, { ink: s.tool === 'eraser' ? 'simple' : opts.ink, color: s.tool === 'eraser' ? null : color, ramp: c.ramp, rampStep: s.step })
  const a = s.points[0]
  const b = s.points[s.points.length - 1]
  switch (s.tool) {
    case 'pencil':
    case 'eraser': {
      let path = polyline(s.points)
      if (opts.pixelPerfect && opts.size === 1) path = pixelPerfect(path)
      ink(coverage(path, so))
      break
    }
    case 'line': {
      const e = constrain(a, b, s.shift)
      ink(coverage(linePoints(a[0], a[1], e[0], e[1]), so))
      break
    }
    case 'rect':
    case 'ellipse': {
      const e = constrain(a, b, s.shift)
      const pts = s.tool === 'rect' ? rectPoints(a, e, opts.filled) : ellipsePoints(a, e, opts.filled)
      ink(coverage(pts, so, !opts.filled))
      break
    }
    case 'contour':
      ink(coverage(polygonPoints(s.points), so, false))
      break
    case 'curve': {
      const [p0, c1, c2, p3] = extra?.curve ?? [a, a, b, b]
      ink(coverage(bezierPoints(p0, c1, c2, p3), so))
      break
    }
    case 'polygon':
      ink(coverage(polygonPoints(extra?.polygon ?? s.points), so, false))
      break
    case 'gradient': {
      if (!s.color) break
      const to = extra?.gradTo ?? s.color
      const px = opts.gradient.onlyOpaque ? allPixels(w, h).filter((p) => s.base[p * 4 + 3] > 0) : allPixels(w, h)
      gradientInto(out, s.base, w, px, a, b, { kind: opts.gradient.kind, dither: opts.gradient.dither, from: s.color, to })
      break
    }
  }
  return out
}
