import { describe, expect, it } from 'vitest'
import {
  brushCells, cellCounts, defaultCell, defaultTerrains, gridDims, nextTerrainId, paintTiles, removeTerrain, renameTerrain,
  resizeLayer, setCells, strokeSamples,
} from './tiles'
import type { MapDoc, Material } from './types'

const mat = (id: string): Material => ({ id, name: '', preset: 'grass', color: null, color2: null, texture: null, tiling: 4, roughness: 0.8, rule: null, prompt: '' })

const doc = (extra: Partial<MapDoc> = {}): MapDoc => ({
  format: 'asset-forge-map/1', name: 'm', size: [8, 8], seed: 1, theme: '', theme_preset: null, template: null,
  terrain: { resolution: 65, height_scale: 16, generator: 'flat', base: 0.25, relief: 0.35, feature_size: 40, water_level: null, erosion: 0, ops: [] },
  materials: [mat('grass'), mat('sand')], paint: [], paths: [], regions: [], objects: [], scatter: [], tiles: null, layers: [], teams: [],
  look: { tint: '#ffffff', ambient: 1, sun_azimuth: 315, sun_altitude: 45, relief: 1, vignette: 0, glow: 1, water_color: '#2b5d78', colors: {} },
  meta: {}, ...extra,
})

describe('tile layer helpers', () => {
  it('sizes the grid to cover the map', () => {
    expect(defaultCell([128, 64])).toBe(2)
    expect(defaultCell([2048, 2048])).toBe(8)
    expect(gridDims([10, 6], 4)).toEqual([2, 3])
    expect(gridDims([8, 8], 2)).toEqual([4, 4])
  })

  it('offers one terrain per material before the layer exists', () => {
    const t = defaultTerrains(doc())
    expect(t.map((x) => [x.id, x.material])).toEqual([['a', 'grass'], ['b', 'sand']])
    expect(defaultTerrains(doc({ materials: [] }))[0].material).toBeNull()
    expect(nextTerrainId(t)).toBe('c')
  })

  it('brush covers the cell under the point and grows with the size', () => {
    expect(brushCells([3, 5], 2, 1, 4, 4)).toEqual([[2, 1]])
    const big = brushCells([4, 4], 1, 4, 8, 8)
    expect(big.length).toBeGreaterThan(8)
    expect(big.every(([r, c]) => Math.hypot(c + 0.5 - 4, r + 0.5 - 4) < 2)).toBe(true)
    expect(brushCells([-5, -5], 1, 1, 4, 4)).toEqual([])
  })

  it('samples strokes every half cell', () => {
    expect(strokeSamples(null, [1, 1], 2)).toEqual([[1, 1]])
    const s = strokeSamples([0, 0], [4, 0], 2)
    expect(s).toHaveLength(4)
    expect(s[s.length - 1]).toEqual([4, 0])
  })

  it('sets cells and pads short grids', () => {
    expect(setCells(['..'], 2, 3, [[1, 2]], 'a')).toEqual(['...', '..a'])
    const g = ['a.']
    expect(setCells(g, 1, 2, [[0, 0]], 'a')).toBe(g)
  })

  it('first stroke creates the layer; symmetry paints the mirrored cell', () => {
    const d = paintTiles(doc(), null, [1, 1], 'b', 1, 'point')
    expect(d.tiles?.cell).toBe(2)
    expect(d.tiles?.terrains.map((t) => t.id)).toEqual(['a', 'b'])
    expect(d.tiles?.grid).toEqual(['b...', '....', '....', '...b'])
    const erased = paintTiles(d, null, [7, 7], '.', 1, 'none')
    expect(erased.tiles?.grid).toEqual(['b...', '....', '....', '....'])
    expect(paintTiles(doc(), null, [1, 1], '.', 1, 'none')).toEqual(doc())
    expect(paintTiles(erased, null, [1, 1], 'b', 1, 'none')).toBe(erased)
  })

  it('mirror left/right', () => {
    const d = paintTiles(doc(), [0, 1], [2.5, 1], 'a', 1, 'mirror_x')
    expect(d.tiles?.grid[0]).toBe('aaaa')
  })

  it('resizes, removes and renames terrains', () => {
    const d = paintTiles(doc(), null, [1, 1], 'a', 1, 'none')
    const fine = resizeLayer(d.tiles!, d.size, 1)
    expect(fine.grid).toHaveLength(8)
    expect(fine.grid[0]).toBe('aa......')
    expect(fine.grid[1]).toBe('aa......')
    expect(cellCounts(fine).get('a')).toBe(4)
    const coarse = resizeLayer(fine, d.size, 2)
    expect(coarse.grid).toEqual(d.tiles!.grid)
    const gone = removeTerrain(d.tiles!, 'a')
    expect(gone.terrains.map((t) => t.id)).toEqual(['b'])
    expect(gone.grid[0]).toBe('....')
    const renamed = renameTerrain(d.tiles!, 'a', 'z')
    expect(renamed.grid[0][0]).toBe('z')
    expect(renameTerrain(d.tiles!, 'a', 'b')).toBe(d.tiles)
    expect(renameTerrain(d.tiles!, 'a', '.')).toBe(d.tiles)
  })
})
