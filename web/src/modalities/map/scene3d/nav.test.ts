import { describe, expect, it } from 'vitest'
import { Nav, vision } from './nav'

const flat = () => [0]

describe('nav', () => {
  it('walks straight on open ground', () => {
    const p = new Nav({ w: 40, h: 40, floors: flat, blockers: [], maxCells: 1600 }).path([5, 5, 0], [35, 20, 0], 5)!
    expect(p.steps).toHaveLength(1)
    expect(p.seconds).toBeGreaterThan(33 / 5 - 0.5)
    expect(p.seconds).toBeLessThan((33 / 5) * 1.15)
  })
  it('goes around what blocks and refuses cliffs', () => {
    const wall = Array.from({ length: 30 }, (_, i) => [20, i, 1, 0] as [number, number, number, number])
    const p = new Nav({ w: 40, h: 40, floors: flat, blockers: wall, maxCells: 1600 }).path([5, 5, 0], [35, 5, 0], 5)!
    expect(Math.max(...p.steps.map((s) => s.y))).toBeGreaterThan(29)
    const cliff = new Nav({ w: 40, h: 40, floors: (x) => [x < 20 ? 0 : 8], blockers: [], maxCells: 1600 })
    expect(cliff.path([5, 5, 0], [35, 5, 8])).toBeNull()
    const ramp = new Nav({ w: 40, h: 40, floors: (x) => [Math.max(0, Math.min(8, (x - 10) * 0.6))], blockers: [], maxCells: 1600 })
    expect(ramp.path([5, 5, 0], [35, 5, 8])).not.toBeNull()
  })
  it('reaches an island only through its jump pad, and walks under it', () => {
    const floors = (x: number, y: number) => (Math.hypot(x - 30, y - 20) < 6 ? [0, 12] : [0])
    const without = new Nav({ w: 40, h: 40, floors, blockers: [], maxCells: 1600 })
    expect(without.path([5, 20, 0], [30, 20, 12])).toBeNull()
    expect(without.path([5, 20, 0], [30, 20, 0])!.steps).toHaveLength(1)
    const pad = new Nav({ w: 40, h: 40, floors, blockers: [], maxCells: 1600, jumps: [{ x: 15.5, y: 20.5, h: 0, to: [28.5, 20.5, 12], portal: false }] })
    const p = pad.path([5, 20, 0], [31, 20, 12])!
    expect(p.steps.filter((s) => s.jump === 'pad')).toHaveLength(1)
    expect(p.steps[p.steps.length - 1].h).toBe(12)
  })
  it('gives travel times', () => {
    const nav = new Nav({ w: 20, h: 20, floors: flat, blockers: [], maxCells: 400 })
    const t = nav.times(1, 1, 0, 4)
    expect(t[nav.nearest(19, 1, 0)]).toBeCloseTo(18 / 4, 0)
  })
})

describe('vision', () => {
  it('stops at a ridge and at tall things, and sees over low ones', () => {
    const ridge = vision({ x: 20, y: 20, feet: 0, radius: 15, rays: 4, ground: (x) => (x > 25 && x < 27 ? 5 : 0) })
    expect(ridge[0]).toBeLessThan(9)
    expect(ridge[2]).toBe(15)
    const tree = (top: number) => vision({ x: 20, y: 20, feet: 0, radius: 15, rays: 4, ground: () => 0, tall: [[20, 28, 1, 0, top]] })
    expect(tree(6)[1]).toBeCloseTo(8)
    expect(tree(1)[1]).toBe(15)
    const edge = vision({ x: 5, y: 20, feet: 0, radius: 15, rays: 4, size: [40, 40], ground: () => 0 })
    expect(edge[2]).toBeCloseTo(5)
    expect(edge[0]).toBe(15)
  })
})
