// Tile layer editing (pure): creating the layer, painting cells with a brush (with symmetry), resizing the grid and
// managing terrains. The server auto-tiles the cells (see packages/forge_map/src/forge_map/tiles.py).
import { mirrorFrame, mirrorPoint, type Symmetry } from './geometry'
import type { MapDoc, Point, TileLayer, TileTerrain } from './types'

export const TILE_EMPTY = '.'
export const MAX_TILE_BRUSH = 8
const TERRAIN_IDS = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
const MAX_CELLS = 256 // default cell size keeps the longest side at or under this many cells

/** Default cell size (meters) for a map: 2 m, larger on big maps so the grid stays small. */
export function defaultCell(size: [number, number]): number {
  return Math.max(2, Math.ceil(Math.max(size[0], size[1]) / MAX_CELLS))
}

/** [rows, cols] of a grid that covers the map. */
export function gridDims(size: [number, number], cell: number): [number, number] {
  return [Math.max(1, Math.ceil(size[1] / cell - 1e-9)), Math.max(1, Math.ceil(size[0] / cell - 1e-9))]
}

/** First free single-character terrain id. */
export function nextTerrainId(terrains: TileTerrain[]): string {
  const used = new Set(terrains.map((t) => t.id))
  return [...TERRAIN_IDS].find((c) => !used.has(c)) ?? '?'
}

/** Terrains offered before the layer exists: one per material (up to 8), or a single flat-color one. */
export function defaultTerrains(doc: MapDoc): TileTerrain[] {
  if (!doc.materials.length) return [{ id: 'a', name: 'ground', material: null, color: '#7a9a5a' }]
  return doc.materials.slice(0, 8).map((m, i) => ({ id: TERRAIN_IDS[i], name: m.name || m.id, material: m.id, color: null }))
}

export function newTileLayer(doc: MapDoc, cell = defaultCell(doc.size)): TileLayer {
  const [rows, cols] = gridDims(doc.size, cell)
  return { cell, terrains: defaultTerrains(doc), grid: Array.from({ length: rows }, () => TILE_EMPTY.repeat(cols)), layer: 'regions' }
}

/** The terrains to pick from: the layer's, or the defaults the first stroke will create. */
export function tileTerrains(doc: MapDoc): TileTerrain[] {
  return doc.tiles ? doc.tiles.terrains : defaultTerrains(doc)
}

/** Cells [row, col] under a round brush of `brush` cells (1..8) centered at p (meters); always the cell under p. */
export function brushCells(p: Point, cell: number, brush: number, rows: number, cols: number): [number, number][] {
  const n = Math.max(1, Math.min(MAX_TILE_BRUSH, Math.round(brush)))
  const fx = p[0] / cell
  const fy = p[1] / cell
  const r0 = Math.floor(fy)
  const c0 = Math.floor(fx)
  const rad = n / 2
  const out: [number, number][] = []
  const span = Math.ceil(rad) + 1
  for (let r = r0 - span; r <= r0 + span; r++)
    for (let c = c0 - span; c <= c0 + span; c++) {
      if (r < 0 || c < 0 || r >= rows || c >= cols) continue
      const inside = (r === r0 && c === c0) || Math.hypot(c + 0.5 - fx, r + 0.5 - fy) < rad
      if (inside) out.push([r, c])
    }
  return out
}

/** Points from a to b about every half cell (so fast strokes leave no gaps); just b when a is null. */
export function strokeSamples(a: Point | null, b: Point, cell: number): Point[] {
  if (!a) return [b]
  const d = Math.hypot(b[0] - a[0], b[1] - a[1])
  const n = Math.max(1, Math.ceil(d / (cell / 2)))
  return Array.from({ length: n }, (_, i) => {
    const t = (i + 1) / n
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t] as Point
  })
}

/** Grid with the cells set to `ch`; rows are padded to rows × cols first. Returns the same array when nothing changes. */
export function setCells(grid: string[], rows: number, cols: number, cells: [number, number][], ch: string): string[] {
  const lines = Array.from({ length: rows }, (_, r) => (grid[r] ?? '').padEnd(cols, TILE_EMPTY).slice(0, cols).split(''))
  let changed = grid.length !== rows || grid.some((g) => g.length !== cols)
  for (const [r, c] of cells) {
    if (r < 0 || c < 0 || r >= rows || c >= cols || lines[r][c] === ch) continue
    lines[r][c] = ch
    changed = true
  }
  return changed ? lines.map((l) => l.join('')) : grid
}

/** Paints `terrain` ('.' erases) along the segment from → to with a brush of `brush` cells, plus its mirror. Creates
 * the layer on the first stroke. Returns the same document when nothing changes. */
export function paintTiles(doc: MapDoc, from: Point | null, to: Point, terrain: string, brush: number, symmetry: Symmetry): MapDoc {
  if (!doc.tiles && terrain === TILE_EMPTY) return doc
  const layer = doc.tiles ?? newTileLayer(doc)
  const [rows, cols] = gridDims(doc.size, layer.cell)
  const cells: [number, number][] = []
  for (const p of strokeSamples(from, to, layer.cell)) {
    cells.push(...brushCells(p, layer.cell, brush, rows, cols))
    const m = mirrorPoint(p, mirrorFrame(doc), symmetry)
    if (m) cells.push(...brushCells(m, layer.cell, brush, rows, cols))
  }
  const grid = setCells(layer.grid, rows, cols, cells, terrain)
  if (grid === layer.grid && doc.tiles) return doc
  return { ...doc, tiles: { ...layer, grid } }
}

/** The layer with a new cell size: the grid is resampled (nearest cell) to cover the map. */
export function resizeLayer(layer: TileLayer, size: [number, number], cell: number): TileLayer {
  const [rows, cols] = gridDims(size, cell)
  const grid = Array.from({ length: rows }, (_, r) => {
    const sr = Math.floor(((r + 0.5) * cell) / layer.cell)
    const line = layer.grid[sr] ?? ''
    let s = ''
    for (let c = 0; c < cols; c++) s += line[Math.floor(((c + 0.5) * cell) / layer.cell)] ?? TILE_EMPTY
    return s
  })
  return { ...layer, cell, grid }
}

/** The layer without a terrain; its cells become empty. */
export function removeTerrain(layer: TileLayer, id: string): TileLayer {
  return { ...layer, terrains: layer.terrains.filter((t) => t.id !== id), grid: layer.grid.map((l) => l.split(id).join(TILE_EMPTY)) }
}

/** The layer with a terrain renamed to a new single-character id (cells follow). Unchanged when the id is taken. */
export function renameTerrain(layer: TileLayer, from: string, to: string): TileLayer {
  if (to.length !== 1 || to === TILE_EMPTY || to.trim() === '' || layer.terrains.some((t) => t.id === to)) return layer
  return {
    ...layer,
    terrains: layer.terrains.map((t) => (t.id === from ? { ...t, id: to } : t)),
    grid: layer.grid.map((l) => l.split(from).join(to)),
  }
}

/** Number of painted cells per terrain id. */
export function cellCounts(layer: TileLayer): Map<string, number> {
  const out = new Map<string, number>()
  for (const line of layer.grid) for (const ch of line) if (ch !== TILE_EMPTY) out.set(ch, (out.get(ch) ?? 0) + 1)
  return out
}
