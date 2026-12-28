import { describe, expect, it } from 'vitest'
import { buildGeometry, groundAt, refreshGeometry, type Heights } from './terrain'

/** A flat 20 × 20 m map, 5 m high, whose ground is a circle of 8 m. */
function heights(): Heights {
  const n = 41
  const edge = new Float32Array(n * n)
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) edge[r * n + c] = 8 - Math.hypot(c / 2 - 10, r / 2 - 10)
  return { rows: n, cols: n, w: 20, h: 20, data: new Float32Array(n * n).fill(5), water: null, edge }
}

describe('ground cut along an outline', () => {
  it('has the area and the rim of the shape', () => {
    const g = buildGeometry(heights(), 1)
    const p = g.getAttribute('position').array, i = g.getIndex()!.array
    let area = 0
    for (let k = 0; k < i.length; k += 3) {
      const [a, b, c] = [i[k] * 3, i[k + 1] * 3, i[k + 2] * 3]
      const cross = (p[b + 2] - p[a + 2]) * (p[c] - p[a]) - (p[b] - p[a]) * (p[c + 2] - p[a + 2])
      expect(cross).toBeGreaterThanOrEqual(-1e-6) // every triangle faces up
      area += cross / 2
    }
    expect(Math.abs(area / (Math.PI * 64) - 1)).toBeLessThan(0.01)
    for (let k = 0; k < p.length; k += 3) expect(Math.hypot(p[k] - 10, p[k + 2] - 10)).toBeLessThan(8.02)
  })
  it('follows the brush', () => {
    const hm = heights()
    const g = buildGeometry(hm, 1)
    hm.data.fill(9)
    refreshGeometry(g, hm, 2)
    const p = g.getAttribute('position').array
    for (let k = 1; k < p.length; k += 3) expect(p[k]).toBeCloseTo(18)
  })
  it('has no ground past it', () => {
    expect(groundAt(heights(), 10, 10)).toBe(5)
    expect(groundAt(heights(), 1, 1)).toBe(-Infinity)
    expect(groundAt(heights(), -3, 10)).toBe(-Infinity)
  })
})
