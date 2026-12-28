import { describe, expect, it } from 'vitest'
import { dimensions, libraryApi, searchParams, type LicenseRow } from './api'
import { filterRows } from './rows'

const row = (r: Partial<LicenseRow>): LicenseRow => ({
  ref: 'a@v001', slug: 'a', version: 1, name: 'A', modality: '2d', kind: 'image', folder: '', own: true, preview_url: null, flags: [], sources: [], ai: [], ...r,
})
const source = { title: 'Old map', author: 'Ana', license: 'cc-by-4.0', license_name: 'CC BY 4.0', license_url: '', url: '', use: 'credit' as const, note: '', provider: 'manual' }

describe('library', () => {
  it('sends only the filters in use', () => {
    const f = { q: ' barrel ', type: '', style: 'lowpoly', source: '', collection: '' }
    expect(searchParams(f, 0).toString()).toBe('q=barrel&style=lowpoly&limit=24')
    expect(searchParams(f, 24).get('offset')).toBe('24')
  })
  it('keeps the slash of the id in the address', () => {
    expect(libraryApi.previewUrl('kaykit:dungeon/chest gold')).toBe('/api/library/preview/kaykit%3Adungeon/chest%20gold')
  })
  it('writes sizes in the unit that reads best', () => {
    expect(dimensions([563, 563, 880])).toBe('56 × 56 × 88 cm')
    expect(dimensions([3000, 3000])).toBe('3.00 × 3.00 m')
    expect(dimensions([])).toBe('')
  })
  it('filters the register', () => {
    const rows = [row({ name: 'Map', flags: ['credit'], sources: [source] }), row({ name: 'Mine', flags: ['unknown'] }),
      row({ name: 'Hero', ai: [{ model: 'Qwen', license: '', use: 'noncommercial', note: '', url: '' }], flags: ['noncommercial'] })]
    const names = (flag: string, q = '') => filterRows(rows, flag, q).map((r) => r.name)
    expect(names('')).toHaveLength(3)
    expect(names('credit')).toEqual(['Map'])
    expect(names('third')).toEqual(['Map'])
    expect(names('ai')).toEqual(['Hero'])
    expect(names('', 'ana cc')).toEqual(['Map'])
    expect(names('unknown', 'ana')).toEqual([])
  })
})
