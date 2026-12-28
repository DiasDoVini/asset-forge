// What the river tools do to the document: sections, stones and room to dig.
import { newId } from './geometry'
import type { MapDoc, MapPath, Material, RiverSection, ScatterRule } from './types'

export const isRiver = (kind: string) => kind === 'river' || kind === 'stream'

/** A new section in the middle of the longest stretch without one. */
export function addSection(sections: RiverSection[], fall: boolean): RiverSection[] {
  const at = [0, ...sections.map((s) => s.at).sort((a, b) => a - b), 1]
  let best = 0
  for (let i = 1; i < at.length - 1; i++) if (at[i + 1] - at[i] > at[best + 1] - at[best]) best = i
  const s: RiverSection = { at: Math.round(((at[best] + at[best + 1]) / 2) * 100) / 100, width: null, depth: null, drop: fall ? 3 : 0 }
  return [...sections, s].sort((a, b) => a.at - b.at)
}

/** The same river drawn the other way round. */
export function reverseRiver(p: MapPath): MapPath {
  const s = [...(p.sections ?? [])].sort((a, b) => a.at - b.at)
  // a section runs to the next one: seen from the other end it starts where it used to finish
  const width = [null, ...s.map((x) => x.width)], depth = [null, ...s.map((x) => x.depth)]
  const out = s.map((x, i) => ({ at: Math.round((1 - x.at) * 1000) / 1000, width: width[i], depth: depth[i], drop: x.drop }))
  const end = { width: width[s.length], depth: depth[s.length] }
  if (end.width != null || end.depth != null) out.push({ at: 0, width: end.width, depth: end.depth, drop: 0 })
  return { ...p, points: [...p.points].reverse(), sections: out.sort((a, b) => a.at - b.at) }
}

/** Scatter rules for the stones of a river: in the water, and around its falls. Existing ones are kept. */
export function riverRocks(doc: MapDoc, p: MapPath, names: { bed: string; falls: string }): MapDoc {
  const known = [...doc.scatter.flatMap((r) => r.items), ...doc.objects].find((i) => i.kind === 'rock' && i.asset)?.asset ?? null
  const base = {
    regions: [], exclude_regions: [], materials: [], height_min: null, height_max: null, slope_max: null, path_distance_min: null,
    paths: [p.id], object_distance_min: 0.5, avoid_water: false, align_to_path: false, seed: 0, enabled: true, layer: 'scatter',
  }
  const has = (mode: string) => doc.scatter.some((r) => r.paths.length === 1 && r.paths[0] === p.id && r.mode === mode && r.items.some((i) => i.kind === 'rock'))
  const add: ScatterRule[] = []
  if (!has('area')) add.push({ ...base, id: newId('scatter-'), name: names.bed, items: [{ kind: 'rock', asset: known, weight: 1, scale_min: 0.5, scale_max: 1.4, radius: null }], density: 4, min_distance: 1.6, path_distance_max: -0.2, mode: 'area' })
  if (!has('falls')) add.push({ ...base, id: newId('scatter-'), name: names.falls, items: [{ kind: 'rock', asset: known, weight: 1, scale_min: 0.8, scale_max: 1.8, radius: null }], density: 8, min_distance: 1, path_distance_max: null, mode: 'falls' })
  return add.length ? { ...doc, scatter: [...doc.scatter, ...add] } : doc
}

/** The same landscape `meters` higher, so that rivers have ground to be dug in. */
export function raiseGround(doc: MapDoc, meters: number): MapDoc {
  const t = doc.terrain
  const old = Math.max(t.height_scale, 0.001), scale = Math.ceil((t.height_scale + meters) * 10) / 10
  const add = scale - t.height_scale, k = old / scale
  const up = <T extends number | null | undefined>(h: T) => (h == null ? h : Math.min(1, (h * old + add) / scale)) as T
  return {
    ...doc,
    terrain: {
      ...t, height_scale: scale, base: up(t.base), relief: t.relief * k, water_level: up(t.water_level),
      ops: t.ops.map((o) => ({ ...o, height: up(o.height), height_from: up(o.height_from), height_to: up(o.height_to), strength: o.type === 'raise' || o.type === 'lower' ? o.strength * k : o.strength })),
    },
    regions: doc.regions.map((r) => ({ ...r, height: up(r.height) })),
    materials: doc.materials.map((m) => (m.rule ? { ...m, rule: { ...m.rule, height_min: up(m.rule.height_min), height_max: up(m.rule.height_max) } } : m)),
    scatter: doc.scatter.map((r) => ({ ...r, height_min: up(r.height_min), height_max: up(r.height_max) })),
    islands: doc.islands?.map((i) => ({ ...i, altitude: i.altitude == null ? null : i.altitude + add })),
  }
}

export const WATER_LOOKS: Record<string, { color: string; color2: string; tiling: number; roughness: number; prompt: string }> = {
  water: { color: '#2f5f7a', color2: '#1b3a4f', tiling: 6, roughness: 0.08, prompt: 'clear shallow water surface with soft ripples and light caustics' },
  swamp: { color: '#6f7f34', color2: '#2c3a24', tiling: 6, roughness: 0.3, prompt: 'murky swamp water surface with patches of green algae' },
  lava: { color: '#ff6a1a', color2: '#2a1a17', tiling: 8, roughness: 0.7, prompt: 'molten lava with dark cooled crust and glowing cracks' },
  ice: { color: '#d9ecf5', color2: '#8fb8cf', tiling: 8, roughness: 0.12, prompt: 'frozen lake ice with frost and thin white cracks' },
}

export function waterMaterial(preset: string, name: string): Material {
  const l = WATER_LOOKS[preset] ?? WATER_LOOKS.water
  return { id: newId('mat-'), name, preset, color: l.color, color2: l.color2, texture: null, tiling: l.tiling, roughness: l.roughness, rule: null, prompt: l.prompt }
}
