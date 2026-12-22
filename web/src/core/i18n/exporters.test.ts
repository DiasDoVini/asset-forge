import { describe, expect, it } from 'vitest'
import { exporterDescription, exporterTitle, translateParamsSchema } from './exporters'

describe('exporter texts', () => {
  it('uses the local text for known ids and the server text otherwise', () => {
    expect(exporterTitle({ id: 'map.godot', title: 'server' })).toBe('Godot 4 scene')
    expect(exporterTitle({ id: 'x.unknown', title: 'Server title' })).toBe('Server title')
    expect(exporterDescription({ id: 'x.unknown', description: 'Server text' })).toBe('Server text')
    expect(exporterDescription({ id: '2d.gif', description: '' })).toBe('')
  })

  it('translates known param descriptions without mutating the schema', () => {
    const schema = { properties: { a: { description: 'start (s)' }, b: { anyOf: [{ type: 'null' }], description: 'other' } } }
    const out = translateParamsSchema(schema)
    expect(out.properties?.a.description).toBe('start (s)')
    expect(out.properties?.b.description).toBe('other')
    expect(out).not.toBe(schema)
  })
})
