import { describe, expect, it } from 'vitest'
import { lodLevel } from './props'

describe('lodLevel', () => {
  it('uses lighter levels as the model gets smaller on screen', () => {
    expect([0.5, 0.2, 0.05].map((f) => lodLevel(f, 3))).toEqual([0, 1, 2])
  })
  it('never asks for a level the model does not have', () => {
    expect([lodLevel(0.01, 1), lodLevel(0.01, 2)]).toEqual([0, 1])
  })
  it('keeps the level near a limit', () => {
    expect(lodLevel(0.29, 3, 0)).toBe(0)
    expect(lodLevel(0.31, 3, 1)).toBe(1)
    expect(lodLevel(0.2, 3, 0)).toBe(1)
    expect(lodLevel(0.4, 3, 1)).toBe(0)
  })
})
