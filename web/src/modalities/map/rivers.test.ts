import { describe, expect, it } from 'vitest'
import { addSection, raiseGround, reverseRiver, riverRocks } from './rivers'
import type { MapDoc, MapPath } from './types'

const river = (sections: MapPath['sections']) => ({ id: 'r', kind: 'river', points: [[0, 0], [10, 0], [20, 5]], sections }) as unknown as MapPath

describe('river sections', () => {
  it('go into the longest stretch without one, in order', () => {
    let s = addSection([], false)
    expect(s.map((x) => x.at)).toEqual([0.5])
    s = addSection(s, true)
    s = addSection(s, false)
    expect(s.map((x) => x.at)).toEqual([0.25, 0.5, 0.75])
    expect(s.filter((x) => x.drop > 0)).toHaveLength(1)
  })

  it('keep their stretch when the river is turned around', () => {
    const p = reverseRiver(river([{ at: 0.4, width: 12, depth: 3, drop: 4 }]))
    expect(p.points[0]).toEqual([20, 5])
    // wide from 0 to 0.6 now, and the fall in the same place
    expect(p.sections).toEqual([{ at: 0, width: 12, depth: 3, drop: 0 }, { at: 0.6, width: null, depth: null, drop: 4 }])
  })
})

it('stones are added once', () => {
  const doc = { scatter: [], objects: [], paths: [] } as unknown as MapDoc
  const one = riverRocks(doc, river([]), { bed: 'a', falls: 'b' })
  expect(one.scatter.map((r) => r.mode)).toEqual(['area', 'falls'])
  expect(riverRocks(one, river([]), { bed: 'a', falls: 'b' })).toBe(one)
})

it('raising the ground keeps the shape of the map in meters', () => {
  const doc = {
    terrain: { height_scale: 4, base: 0.3, relief: 0.2, water_level: null, ops: [{ type: 'flatten', height: 0.5, strength: 1 }] },
    regions: [{ height: 0.25 }], materials: [], scatter: [],
  } as unknown as MapDoc
  const up = raiseGround(doc, 2)
  const s = up.terrain.height_scale
  expect(s).toBe(6)
  expect(up.terrain.base * s).toBeCloseTo(0.3 * 4 + 2)
  expect(up.terrain.relief * s).toBeCloseTo(0.2 * 4)
  expect(up.terrain.ops[0].height! * s).toBeCloseTo(4)
  expect(up.regions[0].height! * s).toBeCloseTo(3)
})
