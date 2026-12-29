// Properties of a river (depth, stretches, waterfalls, stones, look of the water) and of the water of a lake.
import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowRightLeft, Plus, Trash2, TriangleAlert, Waves } from 'lucide-react'
import type { Project } from '@/core/api'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { tr } from '@/core/i18n'
import { shownName } from './names'
import { AssetRefPicker } from './AssetRefPicker'
import { Check, Color, type Commit, MaterialSelect, Num, Row } from './panels'
import { addSection, raiseGround, reverseRiver, riverRocks, WATER_LOOKS, waterMaterial } from './rivers'
import { mapApi, type MapDoc, type MapPath, type Material, type Region, type RiverSection } from './types'

/** What the server made of the rivers and lakes (asked again shortly after the map stops changing). */
function useWater(project: string, doc: MapDoc) {
  const key = JSON.stringify([doc.size, doc.seed, doc.terrain, doc.paths, doc.regions])
  const [settled, setSettled] = useState(key)
  useEffect(() => {
    const id = setTimeout(() => setSettled(key), 500)
    return () => clearTimeout(id)
  }, [key])
  return useQuery({ queryKey: ['map-water', project, settled], queryFn: ({ signal }) => mapApi.water(project, doc, null, signal), staleTime: 60_000, placeholderData: (p) => p }).data
}

function NoRoom({ missing, doc, commit }: { missing: number; doc: MapDoc; commit: Commit }) {
  if (missing <= 0.05) return null
  const up = Math.ceil((missing + 0.5) * 2) / 2
  return (
    <div className="space-y-1.5 rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-[11px]">
      <p className="flex gap-1.5"><TriangleAlert className="size-3.5 shrink-0 text-amber-500" />{tr('The ground is not high enough to dig this deep: {m} m are missing.', { m: missing.toFixed(1) })}</p>
      <Button size="xs" variant="outline" onClick={() => commit(raiseGround(doc, up))}>{tr('Raise the whole ground by {m} m', { m: up })}</Button>
    </div>
  )
}

const LOOK_NAMES: Record<string, () => string> = { water: () => tr('Water'), swamp: () => tr('Swamp water'), lava: () => tr('Lava'), ice: () => tr('Ice') }

/** Which material is drawn on the water, and its texture. */
function WaterLook({ project, doc, commit, material, opacity, apply }: {
  project: Project; doc: MapDoc; commit: Commit; material: string | null; opacity: number
  apply: (d: MapDoc, patch: { water_material?: string | null; water_opacity?: number }) => MapDoc
}) {
  const m = doc.materials.find((x) => x.id === material)
  const upM = (patch: Partial<Material>) => commit({ ...doc, materials: doc.materials.map((x) => (x.id === material ? { ...x, ...patch } : x)) })
  const make = (preset: string, texture: string | null = null) => {
    const mat = { ...waterMaterial(preset, LOOK_NAMES[preset]()), texture }
    commit(apply({ ...doc, materials: [...doc.materials, mat] }, { water_material: mat.id, ...(preset === 'lava' || preset === 'ice' ? { water_opacity: 1 } : {}) }))
  }
  return (
    <>
      <Row label={tr('Water texture')} hint={tr('Drawn on the water and carried by the current')}>
        <NativeSelect size="sm" wrapperClassName="w-full" value={material ?? ''} onChange={(e) => (e.target.value.startsWith('+') ? make(e.target.value.slice(1)) : commit(apply(doc, { water_material: e.target.value || null })))}>
          <option value="">{tr('Plain water')}</option>
          {doc.materials.filter((x) => x.preset in WATER_LOOKS || x.id === material).map((x) => <option key={x.id} value={x.id}>{shownName(x)}</option>)}
          <optgroup label={tr('New')}>{Object.keys(WATER_LOOKS).map((k) => <option key={k} value={`+${k}`}>{LOOK_NAMES[k]()}</option>)}</optgroup>
          <optgroup label={tr('Ground materials')}>{doc.materials.filter((x) => !(x.preset in WATER_LOOKS) && x.id !== material).map((x) => <option key={x.id} value={x.id}>{shownName(x)}</option>)}</optgroup>
        </NativeSelect>
      </Row>
      <Row label={tr('Your image')} hint={tr('A seamless texture from any project; empty = the pattern above')}>
        <AssetRefPicker project={project.slug} empty={tr('choose an image')} value={m?.texture?.startsWith('file:') ? null : m?.texture ?? null} onChange={(v) => (m ? upM({ texture: v }) : v && make('water', v))} />
      </Row>
      {m && (
        <Row label={tr('Colors / repeat (m)')}>
          <div className="grid grid-cols-3 gap-1"><Color value={m.color} onChange={(v) => upM({ color: v })} /><Color value={m.color2} onChange={(v) => upM({ color2: v })} /><Num value={m.tiling} step={0.5} min={0.1} onChange={(v) => upM({ tiling: v ?? 6 })} /></div>
        </Row>
      )}
      <Row label={tr('Opacity')}><Num value={opacity} step={0.05} min={0} max={1} onChange={(v) => commit(apply(doc, { water_opacity: v ?? 0.8 }))} /></Row>
    </>
  )
}

export function RiverFields({ project, doc, path, commit }: { project: Project; doc: MapDoc; path: MapPath; commit: Commit }) {
  const water = useWater(project.slug, doc)
  const info = water?.rivers.find((r) => r.id === path.id)
  const put = (d: MapDoc, patch: Partial<MapPath>): MapDoc => ({ ...d, paths: d.paths.map((x) => (x.id === path.id ? { ...x, ...patch } : x)) })
  const up = (patch: Partial<MapPath>) => commit(put(doc, patch))
  const sections = path.sections ?? []
  const upS = (i: number, patch: Partial<RiverSection>) => up({ sections: sections.map((s, j) => (j === i ? { ...s, ...patch } : s)).sort((a, b) => a.at - b.at) })
  const depth = path.carve || (path.kind === 'river' ? 1.5 : 0.6)
  return (
    <>
      <Row label={tr('Depth (m)')} hint={tr('The bed is dug this deep under the water. The water always stays below the ground beside it.')}><Num value={depth} step={0.25} min={0.1} onChange={(v) => up({ carve: v ?? depth })} /></Row>
      <Row label={tr('Bank height (m)')} hint={tr('From the ground down to the water')}><Num value={path.bank ?? 0.3} step={0.1} min={0} onChange={(v) => up({ bank: v ?? 0.3 })} /></Row>
      <NoRoom missing={info?.missing ?? 0} doc={doc} commit={commit} />
      <Row label={tr('Direction')}>
        <div className="flex items-center gap-1.5 text-xs">
          <span className="flex-1 text-muted-foreground">{info?.reversed ? tr('last point → first') : tr('first point → last')}</span>
          <Button size="icon-xs" variant="ghost" title={tr('Turn the line around (on sloped ground the water still runs downhill)')} aria-label={tr('Turn the line around (on sloped ground the water still runs downhill)')} onClick={() => up(reverseRiver(path))}><ArrowRightLeft /></Button>
        </div>
      </Row>
      <div className="space-y-1.5 rounded-md border p-2">
        <div className="flex items-center gap-1">
          <span className="flex-1 text-xs font-medium">{tr('Stretches and waterfalls')}</span>
          <Button size="xs" variant="outline" onClick={() => up({ sections: addSection(sections, false) })}><Plus />{tr('Stretch')}</Button>
          <Button size="xs" variant="outline" onClick={() => up({ sections: addSection(sections, true) })}><Waves />{tr('Waterfall')}</Button>
        </div>
        {sections.length === 0 && <p className="text-[11px] text-muted-foreground">{tr('The whole river has the same size. A stretch changes its width or depth from there on; a waterfall lowers the water.')}</p>}
        {sections.map((s, i) => (
          <div key={i} className="space-y-1 border-t pt-1.5">
            <div className="flex items-center gap-2 text-[11px]">
              <span className="w-24 text-muted-foreground">{tr('Starts at {p}%', { p: Math.round(s.at * 100) })}</span>
              <Position value={s.at} onChange={(at) => upS(i, { at })} />
              <Button size="icon-xs" variant="ghost" title={tr('Delete')} aria-label={tr('Delete')} onClick={() => up({ sections: sections.filter((_, j) => j !== i) })}><Trash2 /></Button>
            </div>
            <div className="grid grid-cols-3 gap-1 text-[10px] text-muted-foreground">
              <label>{tr('Width (m)')}<Num value={s.width} allowEmpty step={0.5} min={0.5} onChange={(v) => upS(i, { width: v })} /></label>
              <label>{tr('Depth (m)')}<Num value={s.depth} allowEmpty step={0.25} min={0.1} onChange={(v) => upS(i, { depth: v })} /></label>
              <label>{tr('Fall (m)')}<Num value={s.drop} step={0.5} min={0} onChange={(v) => upS(i, { drop: v ?? 0 })} /></label>
            </div>
          </div>
        ))}
        {!!info?.falls.length && <p className="text-[11px] text-muted-foreground">{tr('Waterfalls in this river: {list}', { list: info.falls.map((f) => `${f.height.toFixed(1)} m`).join(', ') })}</p>}
      </div>
      <Button size="xs" variant="outline" className="w-full" onClick={() => commit(riverRocks(doc, path, { bed: tr('River stones'), falls: tr('Waterfall stones') }))}>{tr('Put stones in the river')}</Button>
      <WaterLook project={project} doc={doc} commit={commit} material={path.water_material ?? null} opacity={path.water_opacity ?? 0.8} apply={put} />
      <Row label={tr('Current (m/s)')}><Num value={path.flow ?? 0.6} step={0.1} min={0} onChange={(v) => up({ flow: v ?? 0.6 })} /></Row>
      <Row label={tr('Bed material')}><MaterialSelect doc={doc} value={path.material} onChange={(v) => up({ material: v })} empty={tr('(by kind)')} /></Row>
      <Check label={tr('roads cross it on fords (off: leaves the gap, for a bridge)')} value={path.fords ?? true} onChange={(v) => up({ fords: v })} />
    </>
  )
}

function Position({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  const [v, setV] = useState(value)
  useEffect(() => setV(value), [value])
  const done = () => { if (v !== value) onChange(v) }
  return <input type="range" className="min-w-0 flex-1" aria-label={tr('Where it starts along the river')} min={0} max={1} step={0.01} value={v} onChange={(e) => setV(Number(e.target.value))} onPointerUp={done} onKeyUp={done} onBlur={done} />
}

export function LakeFields({ project, doc, region, commit }: { project: Project; doc: MapDoc; region: Region; commit: Commit }) {
  const water = useWater(project.slug, doc)
  const put = (d: MapDoc, patch: Partial<Region>): MapDoc => ({ ...d, regions: d.regions.map((x) => (x.id === region.id ? { ...x, ...patch } : x)) })
  return (
    <>
      <Row label={tr('Depth (m)')}><Num value={region.depth ?? 1} step={0.25} min={0.1} onChange={(v) => commit(put(doc, { depth: v ?? 1 }))} /></Row>
      <Row label={tr('Bank height (m)')} hint={tr('From the ground down to the water')}><Num value={region.bank ?? 0.2} step={0.1} min={0} onChange={(v) => commit(put(doc, { bank: v ?? 0.2 }))} /></Row>
      <NoRoom missing={water?.lakes.find((l) => l.id === region.id)?.missing ?? 0} doc={doc} commit={commit} />
      <WaterLook project={project} doc={doc} commit={commit} material={region.water_material ?? null} opacity={region.water_opacity ?? 0.8} apply={put} />
    </>
  )
}
