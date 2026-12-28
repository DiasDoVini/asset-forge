import { describe, expect, it } from 'vitest'
import { addPoint, area, fitDrawing, hitRing, movePoint, naturalRatio, onMap, outlineFor, removeFromRing, shares, simplifyRing, sizeFor, strokeRing, toDrawing } from './shape'
import type { Point } from './types'

const size: [number, number] = [200, 100]

describe('shape', () => {
  it('knows areas and what is inside', () => {
    expect(area(null, size)).toBe(20000)
    expect(area(outlineFor('circle'), [100, 100])).toBeCloseTo(Math.PI * 2500, -1)
    expect(area(outlineFor('ring', { hole: 0.5 }), [100, 100])).toBeCloseTo(Math.PI * 2500 * 0.75, -1)
    const ring = { outline: outlineFor('ring'), size: [100, 100] as [number, number] }
    expect(onMap(ring, 50, 50)).toBe(false)
    expect(onMap(ring, 50, 10)).toBe(true)
    expect(onMap(ring, 2, 2)).toBe(false)
    expect(onMap({ outline: null, size }, 199, 1)).toBe(true)
  })
  it('keeps regular shapes regular', () => {
    expect(sizeFor(100, naturalRatio(outlineFor('triangle')))).toEqual([100, 86.6])
    expect(sizeFor(100, 0.5)).toEqual([50, 100])
    for (const [x, y] of shares(outlineFor('polygon', { sides: 5 }))[0]) expect(x >= 0 && x <= 1 && y >= 0 && y <= 1).toBe(true)
  })
  it('turns strokes into lines', () => {
    const stroke: Point[] = Array.from({ length: 400 }, (_, i) => { const a = (i / 400) * Math.PI * 2; return [100 + Math.cos(a) * 40, 50 + Math.sin(a) * 40] })
    const r = strokeRing(stroke, size, false, 0.5)!
    expect(r.points.length).toBeGreaterThan(10)
    expect(r.points.length).toBeLessThan(60)
    expect(strokeRing([[1, 1], [1.1, 1], [1, 1.1]], size, false, 0.5)).toBeNull()
    expect(simplifyRing([[0, 0], [5, 0], [10, 0], [10, 10], [5, 10.01], [0, 10]], 0.1)).toEqual([[0, 0], [10, 0], [10, 10], [0, 10]])
    const fit = fitDrawing([r])!
    expect(fit.ratio).toBeCloseTo(0.5, 1) // in shares of 200 × 100: the caller knows the proportions of its canvas
    expect(fitDrawing([])).toBeNull()
  })
  it('edits points', () => {
    const o = toDrawing(outlineFor('rectangle'))
    expect(hitRing(o, size, 199, 99, 3, null)).toEqual({ ring: 0, point: 2 })
    expect(hitRing(o, size, 100, 1, 3, null)).toEqual({ ring: 0, point: null })
    expect(hitRing(o, size, 100, 50, 3, null)).toBeNull()
    const five = addPoint(o, 0, 100, 0, size, 3)!
    expect(five.rings[0].points).toHaveLength(5)
    expect(movePoint(five, 0, 1, 100, 20, size).rings[0].points[1]).toEqual([0.5, 0.2])
    expect(removeFromRing(five, 0, 1).rings[0].points).toHaveLength(4)
    expect(removeFromRing(five, 0, null).rings).toHaveLength(0)
    expect(toDrawing(outlineFor('circle')).rings[0].smooth).toBe(true)
  })
})
