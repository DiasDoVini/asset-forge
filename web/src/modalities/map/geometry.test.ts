import { describe, expect, it } from 'vitest'
import {
  catmullRom, distToPolyline, fitView, heading, hitTest, mirrorPoint, mirrorRotation, otherTeam, pointInPolygon, rotationToward,
  thinStroke, toScreen, toWorld, zoomAt,
} from './geometry'
import { splitRef, refFor } from './AssetRefPicker'
import type { MapDoc } from './types'

const doc = (over: Partial<MapDoc> = {}): MapDoc => ({
  format: 'asset-forge-map/1', name: 't', size: [100, 100], seed: 1, theme: '', theme_preset: null, template: null,
  terrain: { resolution: 129, height_scale: 10, generator: 'flat', base: 0.2, relief: 0, feature_size: 40, water_level: null, erosion: 0, ops: [] },
  materials: [], paint: [], paths: [], regions: [], objects: [], scatter: [],
  layers: [{ id: 'objects', name: '', visible: true, locked: false }, { id: 'paths', name: '', visible: true, locked: false }, { id: 'regions', name: '', visible: true, locked: false }],
  teams: [{ id: 'a', name: 'A', color: '#00f' }, { id: 'b', name: 'B', color: '#f00' }],
  look: { tint: '#fff', ambient: 1, sun_azimuth: 315, sun_altitude: 45, relief: 1, vignette: 0, glow: 1, water_color: '#00f', colors: {} },
  meta: {},
  ...over,
})

describe('view transform', () => {
  it('round-trips and fits', () => {
    const v = fitView(800, 600, 100, 100, 0)
    expect(v.scale).toBe(6)
    const [sx, sy] = toScreen(v, 50, 50)
    expect([sx, sy]).toEqual([400, 300])
    expect(toWorld(v, sx, sy)).toEqual([50, 50])
  })
  it('zooms around the cursor', () => {
    const v = fitView(800, 600, 100, 100, 0)
    const z = zoomAt(v, 2, 400, 300)
    expect(z.scale).toBe(12)
    expect(toWorld(z, 400, 300)).toEqual([50, 50])
  })
})

describe('rotation convention', () => {
  it('0° faces +y and 90° faces -x (clockwise seen from above)', () => {
    expect(heading(0)[0]).toBeCloseTo(0)
    expect(heading(0)[1]).toBeCloseTo(1)
    expect(heading(90)[0]).toBeCloseTo(-1)
    expect(heading(90)[1]).toBeCloseTo(0)
  })
  it('rotationToward is the inverse of heading', () => {
    for (const r of [0, 45, 90, 180, 270, 315]) {
      const [hx, hy] = heading(r)
      expect(rotationToward(10, 10, 10 + hx, 10 + hy)).toBeCloseTo(r % 360)
    }
  })
})

describe('curves and shapes', () => {
  it('catmull-rom passes through the ends', () => {
    const pts = catmullRom([[0, 0], [10, 0], [10, 10]], false, 1)
    expect(pts[0]).toEqual([0, 0])
    expect(pts[pts.length - 1]).toEqual([10, 10])
    expect(pts.length).toBeGreaterThan(15)
  })
  it('distance to a polyline and polygon containment', () => {
    expect(distToPolyline(5, 3, [[0, 0], [10, 0]])).toBeCloseTo(3)
    expect(pointInPolygon(5, 5, [[0, 0], [10, 0], [10, 10], [0, 10]])).toBe(true)
    expect(pointInPolygon(15, 5, [[0, 0], [10, 0], [10, 10], [0, 10]])).toBe(false)
  })
  it('thins strokes but keeps the last point', () => {
    const out = thinStroke([[0, 0], [0.1, 0], [0.2, 0], [2, 0], [2.1, 0]], 1)
    expect(out).toEqual([[0, 0], [2, 0], [2.1, 0]])
  })
})

describe('symmetric editing', () => {
  it('mirrors points and rotations', () => {
    expect(mirrorPoint([10, 20], [100, 100], 'point')).toEqual([90, 80])
    expect(mirrorPoint([10, 20], [100, 100], 'mirror_x')).toEqual([90, 20])
    expect(mirrorPoint([10, 20], [100, 100], 'none')).toBeNull()
    expect(mirrorRotation(30, 'point')).toBe(210)
    // a point-mirrored object facing the center keeps facing the center
    const r = rotationToward(10, 20, 50, 50)
    const m = mirrorPoint([10, 20], [100, 100], 'point')!
    expect(mirrorRotation(r, 'point')).toBeCloseTo(rotationToward(m[0], m[1], 50, 50))
  })
  it('swaps the team of two-team maps', () => {
    expect(otherTeam(doc(), 'a')).toBe('b')
    expect(otherTeam(doc(), null)).toBeNull()
  })
})

describe('hit testing', () => {
  const d = doc({
    objects: [{ id: 'o1', name: '', kind: 'tower', asset: null, x: 50, y: 50, z: 0, rotation: 0, scale: 1, radius: 2, team: 'a', layer: 'objects', props: {} }],
    paths: [{ id: 'p1', name: '', kind: 'road', points: [[0, 80], [100, 80]], width: 6, material: null, flatten: true, carve: 0, closed: false, smooth: false, team: null, layer: 'paths' }],
    regions: [
      { id: 'big', name: '', kind: 'jungle', polygon: [[0, 0], [100, 0], [100, 100], [0, 100]], material: null, height: null, feather: 4, team: null, layer: 'regions' },
      { id: 'small', name: '', kind: 'brush', polygon: [[10, 10], [20, 10], [20, 20], [10, 20]], material: null, height: null, feather: 4, team: null, layer: 'regions' },
    ],
  })
  const o = { radiusOf: (x: { radius: number | null }) => x.radius ?? 1, tolerance: 0.5 }
  it('prefers objects, then vertices, lines and the smallest region', () => {
    expect(hitTest(d, 51, 50, o)).toEqual({ type: 'object', id: 'o1' })
    expect(hitTest(d, 100, 80, o)).toEqual({ type: 'path', id: 'p1', vertex: 1 })
    expect(hitTest(d, 40, 82, o)).toEqual({ type: 'path', id: 'p1', vertex: null })
    expect(hitTest(d, 15, 15, o)).toEqual({ type: 'region', id: 'small', vertex: null })
    expect(hitTest(d, 60, 30, o)).toEqual({ type: 'region', id: 'big', vertex: null })
  })
  it('skips locked layers', () => {
    expect(hitTest(d, 51, 50, { ...o, locked: new Set(['objects']) })?.type).toBe('region')
  })
})

describe('asset references', () => {
  it('splits and builds cross-project refs', () => {
    expect(splitRef('lib:tower@v002')).toEqual(['lib', 'tower@v002'])
    expect(splitRef('tower')).toEqual([null, 'tower'])
    expect(splitRef('file:textures/a.png')).toEqual([null, 'file:textures/a.png'])
    expect(refFor('demo', 'demo', 'tower')).toBe('tower')
    expect(refFor('demo', 'lib', 'tower')).toBe('lib:tower')
  })
})

describe('mirrorRotation diagonal', () => {
  it('turns an object facing +y to face -x across the anti-diagonal', () => {
    expect(mirrorRotation(0, 'diagonal')).toBe(90)
    expect(mirrorRotation(90, 'diagonal')).toBe(0)
  })
})
