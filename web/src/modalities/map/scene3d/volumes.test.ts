import { describe, expect, it } from 'vitest'
import type { MapDoc, VolumesData } from '../types'
import { Volumes } from './volumes'

const b64 = (a: Float32Array) => btoa(String.fromCharCode(...new Uint8Array(a.buffer)))
const doc = { islands: [{ id: 'a', polygon: [[10, 10], [20, 10], [20, 20], [10, 20]], altitude: 30, smooth: false }] } as unknown as MapDoc
const data: VolumesData = {
  volumes: [], holes: [],
  islands: [{ id: 'a', x0: 9, y0: 9, cell: 1, rows: 13, cols: 13, altitude: 30, bottom: 22, top: b64(new Float32Array(169).fill(30)), edge: '' }],
  bridges: [{ id: 'b', width: 3, line: [[20, 15, 30], [40, 15, 10]] }],
  tunnels: [{ id: 't', width: 4, height: 4, roof: [10, 40], line: [[0, 50, 10], [50, 50, 2]], s: [0, 50] }],
}

describe('volumes', () => {
  const v = new Volumes(data, doc)
  it('finds the surface under the feet', () => {
    expect(v.floor(15, 15, 30, 10, 1)).toBe(30)
    expect(v.floor(15, 15, 10, 10, 1)).toBe(10) // below the island
    expect(v.floor(30, 15, 20.2, 10, 1)).toBeCloseTo(20)
  })
  it('walks inside a tunnel and stops at its walls', () => {
    expect(v.floor(25, 50, 6, 12, 1)).toBeCloseTo(6)
    expect(v.floor(25, 53, 6, 12, 1)).toBeNull()
    expect(v.floor(25, 50, 12, 12, 1)).toBe(12) // over it
  })
  it('follows an island that is being dragged', () => {
    v.follow({ islands: [{ ...doc.islands![0], altitude: 35, polygon: doc.islands![0].polygon.map(([x, y]) => [x + 5, y]) }] } as unknown as MapDoc)
    expect(v.islandAt(12, 15)).toBeNull()
    expect(v.islandAt(24, 15)).toBe('a')
    expect(v.height('a', 24, 15)).toBeCloseTo(35)
  })
})
