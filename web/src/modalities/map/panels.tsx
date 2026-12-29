// Side panels of the map editor: properties of the selection (or of the map), fill from prompt + scatter rules,
// assets (pick from any project or generate the missing ones in the project style), validators and layers.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { CircleCheck, CircleX, Eye, EyeOff, Info, Loader2, Lock, LockOpen, Plus, Sparkles, Trash2, TriangleAlert } from 'lucide-react'
import { api, type Project } from '@/core/api'
import { onForgeEvent } from '@/core/events'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'
import { tr } from '@/core/i18n'
import { TERRAIN_SHAPES, shownName } from './names'
import { AssetRefPicker } from './AssetRefPicker'
import type { Selection } from './draw'
import { KitBatch } from './KitBatch'
import { newId, objectTarget } from './geometry'
import { LakeFields, RiverFields } from './RiverPanel'
import { isRiver } from './rivers'
import { ShapeSection } from './ShapePanel'
import { cellCounts, newTileLayer, nextTerrainId, removeTerrain, renameTerrain, resizeLayer } from './tiles'
import {
  mapApi, PATH_KINDS, REGION_KINDS, type AssetJob, type Evaluation, type Kind, type MapCatalog, type MapDoc, type MapReport,
  type Material, type ResolvedRef, type ScatterRule, type TileLayer, type TileTerrain,
} from './types'

export type Commit = (d: MapDoc) => void
type Refs = Map<string, { ref: ResolvedRef; img: HTMLImageElement | null }>

export function Row({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <label className="grid grid-cols-[6.5rem_1fr] items-center gap-2 text-xs" title={hint}>
      <span className="text-muted-foreground">{label}</span>
      <div className="min-w-0">{children}</div>
    </label>
  )
}

/** Shown text of a number: at most 3 decimals ("53.333", not "53.3333333333333"). */
const fmt = (v: number | null | undefined) => (v == null ? '' : String(Math.round(v * 1000) / 1000))

export function Num({ value, onChange, step = 0.1, min, max, allowEmpty }: { value: number | null | undefined; onChange: (v: number | null) => void; step?: number; min?: number; max?: number; allowEmpty?: boolean }) {
  const [text, setText] = useState(fmt(value))
  useEffect(() => setText(fmt(value)), [value])
  return (
    <Input className="h-7 text-xs" type="number" value={text} step={step} min={min} max={max}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        if (text.trim() === '' && allowEmpty) return onChange(null)
        const v = parseFloat(text)
        if (!Number.isNaN(v)) onChange(Math.min(max ?? Infinity, Math.max(min ?? -Infinity, v)))
        else setText(fmt(value))
      }}
      onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }} />
  )
}

function Text({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder?: string }) {
  const [text, setText] = useState(value)
  useEffect(() => setText(value), [value])
  return <Input className="h-7 text-xs" value={text} placeholder={placeholder} onChange={(e) => setText(e.target.value)} onBlur={() => text !== value && onChange(text)}
    onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }} />
}

export function Color({ value, onChange }: { value: string | null; onChange: (v: string) => void }) {
  return <input type="color" className="h-7 w-full cursor-pointer rounded-md border bg-transparent" value={value ?? '#808080'} onChange={(e) => onChange(e.target.value)} />
}

function Section({ title, children, actions }: { title: string; children: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <section className="space-y-2 border-b pb-3 last:border-b-0">
      <div className="flex items-center gap-2">
        <h3 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{title}</h3>
        <span className="ml-auto flex gap-1">{actions}</span>
      </div>
      {children}
    </section>
  )
}

function TeamSelect({ doc, value, onChange }: { doc: MapDoc; value: string | null; onChange: (v: string | null) => void }) {
  return (
    <NativeSelect size="sm" wrapperClassName="w-full" value={value ?? ''} onChange={(e) => onChange(e.target.value || null)}>
      <option value="">{tr('No team')}</option>
      {doc.teams.map((t) => <option key={t.id} value={t.id}>{t.name || t.id}</option>)}
    </NativeSelect>
  )
}

export function MaterialSelect({ doc, value, onChange, empty = tr('(none)') }: { doc: MapDoc; value: string | null; onChange: (v: string | null) => void; empty?: string }) {
  return (
    <NativeSelect size="sm" wrapperClassName="w-full" value={value ?? ''} onChange={(e) => onChange(e.target.value || null)}>
      <option value="">{empty}</option>
      {doc.materials.map((m) => <option key={m.id} value={m.id}>{shownName(m)}</option>)}
    </NativeSelect>
  )
}

// ---------------------------------------------------------------- inspector

export function InspectorPanel({ project, doc, kinds, catalog, selection, refs, commit, onDelete, report, onEditShape, mapRef, onTextures }: {
  project: Project
  doc: MapDoc
  kinds: Map<string, Kind>
  catalog?: MapCatalog
  selection: Selection
  refs: Refs
  commit: Commit
  onDelete: () => void
  report?: MapReport
  onEditShape?: () => void
  mapRef?: string | null
  onTextures?: (variations: number) => void
}) {
  if (selection?.type === 'object') {
    const o = doc.objects.find((x) => x.id === selection.id)
    if (!o) return null
    const up = (patch: Partial<typeof o>) => commit({ ...doc, objects: doc.objects.map((x) => (x.id === o.id ? { ...x, ...patch } : x)) })
    const k = kinds.get(o.kind)
    const target = objectTarget(o)
    const setTarget = (x: number, y: number) => up({ props: { ...o.props, target: [x, y] } })
    return (
      <div className="space-y-3">
        <Section title={tr('Object')} actions={<Button size="icon-xs" variant="ghost" title={tr('Delete (Del)')} aria-label={tr('Delete (Del)')} onClick={onDelete}><Trash2 /></Button>}>
          <Row label={tr('Name')}><Text value={o.name} placeholder={k?.title} onChange={(v) => up({ name: v })} /></Row>
          <Row label={tr('Kind')}>
            <NativeSelect size="sm" wrapperClassName="w-full" value={o.kind} onChange={(e) => up({ kind: e.target.value })}>
              {(catalog?.kinds ?? []).map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
            </NativeSelect>
          </Row>
          {doc.teams.length > 0 && <Row label={tr('Team')}><TeamSelect doc={doc} value={o.team} onChange={(v) => up({ team: v })} /></Row>}
          <Row label={tr('Asset')}><AssetRefPicker project={project.slug} value={o.asset} resolved={o.asset ? refs.get(o.asset)?.ref : undefined} onChange={(v) => up({ asset: v })} /></Row>
          <Row label="x / y (m)">
            <div className="grid grid-cols-2 gap-1"><Num value={o.x} onChange={(v) => up({ x: v ?? o.x })} /><Num value={o.y} onChange={(v) => up({ y: v ?? o.y })} /></div>
          </Row>
          <Row label={tr('Rotation (°)')} hint={tr('R / Shift+R rotate by 15°')}><Num value={o.rotation} step={15} onChange={(v) => up({ rotation: ((v ?? 0) % 360 + 360) % 360 })} /></Row>
          <Row label={tr('Scale')}><Num value={o.scale} step={0.1} min={0.05} onChange={(v) => up({ scale: v ?? 1 })} /></Row>
          <Row label={tr('Radius (m)')} hint={tr('Footprint; empty = the kind default')}><Num value={o.radius} allowEmpty step={0.25} min={0.1} onChange={(v) => up({ radius: v })} /></Row>
          <Row label={tr('Elevation (m)')}><Num value={o.z} step={0.25} onChange={(v) => up({ z: v ?? 0 })} /></Row>
          {((doc.islands?.length ?? 0) > 0 || (doc.tunnels?.length ?? 0) > 0 || o.on) && (
            <Row label={tr('Stands on')}>
              <NativeSelect size="sm" wrapperClassName="w-full" value={o.on ?? ''} onChange={(e) => up({ on: e.target.value || null })}>
                <option value="">{tr('the ground')}</option>
                {[...(doc.islands ?? []), ...(doc.bridges ?? []), ...(doc.tunnels ?? [])].map((i) => <option key={i.id} value={i.id}>{i.name || i.id}</option>)}
              </NativeSelect>
            </Row>
          )}
          {(o.kind === 'jump_pad' || o.kind === 'portal') && (
            <Row label={tr('Target x / y (m)')} hint={tr('Where the pad throws the hero')}>
              <div className="grid grid-cols-2 gap-1">
                <Num value={target?.[0] ?? null} onChange={(v) => v != null && setTarget(v, target?.[1] ?? o.y)} />
                <Num value={target?.[1] ?? null} onChange={(v) => v != null && setTarget(target?.[0] ?? o.x, v)} />
              </div>
            </Row>
          )}
          {Object.keys(o.props).length > 0 && (
            <p className="font-mono text-[11px] break-all text-muted-foreground">{JSON.stringify(o.props)}</p>
          )}
        </Section>
      </div>
    )
  }
  if (selection?.type === 'path') {
    const p = doc.paths.find((x) => x.id === selection.id)
    if (!p) return null
    const up = (patch: Partial<typeof p>) => commit({ ...doc, paths: doc.paths.map((x) => (x.id === p.id ? { ...x, ...patch } : x)) })
    return (
      <Section title={tr('Path')} actions={<Button size="icon-xs" variant="ghost" title={tr('Delete (Del)')} aria-label={tr('Delete (Del)')} onClick={onDelete}><Trash2 /></Button>}>
        <Row label={tr('Name')}><Text value={p.name} onChange={(v) => up({ name: v })} /></Row>
        <Row label={tr('Kind')}>
          <NativeSelect size="sm" wrapperClassName="w-full" value={p.kind} onChange={(e) => up({ kind: e.target.value as typeof p.kind })}>
            {PATH_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </NativeSelect>
        </Row>
        <Row label={tr('Width (m)')}><Num value={p.width} step={0.5} min={0.2} onChange={(v) => up({ width: v ?? p.width })} /></Row>
        {isRiver(p.kind) ? <RiverFields project={project} doc={doc} path={p} commit={commit} />
          : <Row label={tr('Material')}><MaterialSelect doc={doc} value={p.material} onChange={(v) => up({ material: v })} empty={tr('(by kind)')} /></Row>}
        {p.kind === 'wall' && (
          <Row label={tr('Wall height (m)')} hint={tr('Raises the terrain along the line; 0 = drawn only')}><Num value={p.height ?? 0} step={0.5} min={0} onChange={(v) => up({ height: v ?? 0 })} /></Row>
        )}
        <Row label={tr('Options')}>
          <div className="flex flex-wrap gap-2">
            {!isRiver(p.kind) && <Check label={tr('flatten')} value={p.flatten} onChange={(v) => up({ flatten: v })} />}
            <Check label={tr('smooth')} value={p.smooth} onChange={(v) => up({ smooth: v })} />
            <Check label={tr('closed')} value={p.closed} onChange={(v) => up({ closed: v })} />
          </div>
        </Row>
        {doc.teams.length > 0 && <Row label={tr('Team')}><TeamSelect doc={doc} value={p.team} onChange={(v) => up({ team: v })} /></Row>}
        <p className="text-[11px] text-muted-foreground">{tr('{count} points · drag a point to move it, drag the line to move the path', { count: p.points.length })}</p>
      </Section>
    )
  }
  if (selection?.type === 'region') {
    const r = doc.regions.find((x) => x.id === selection.id)
    if (!r) return null
    const up = (patch: Partial<typeof r>) => commit({ ...doc, regions: doc.regions.map((x) => (x.id === r.id ? { ...x, ...patch } : x)) })
    return (
      <Section title={tr('Region')} actions={<Button size="icon-xs" variant="ghost" title={tr('Delete (Del)')} aria-label={tr('Delete (Del)')} onClick={onDelete}><Trash2 /></Button>}>
        <Row label={tr('Name')}><Text value={r.name} onChange={(v) => up({ name: v })} /></Row>
        <Row label={tr('Kind')}>
          <NativeSelect size="sm" wrapperClassName="w-full" value={r.kind} onChange={(e) => up({ kind: e.target.value as typeof r.kind })}>
            {REGION_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </NativeSelect>
        </Row>
        <Row label={tr('Material')}><MaterialSelect doc={doc} value={r.material} onChange={(v) => up({ material: v })} /></Row>
        {r.kind === 'water' && <LakeFields project={project} doc={doc} region={r} commit={commit} />}
        <Row label={tr('Level height')} hint={tr('Levels the terrain inside (0..1); empty = keep')}><Num value={r.height} allowEmpty step={0.05} min={0} max={1} onChange={(v) => up({ height: v })} /></Row>
        <Row label={tr('Soft edge (m)')}><Num value={r.feather} step={0.5} min={0} onChange={(v) => up({ feather: v ?? 0 })} /></Row>
        {doc.teams.length > 0 && <Row label={tr('Team')}><TeamSelect doc={doc} value={r.team} onChange={(v) => up({ team: v })} /></Row>}
      </Section>
    )
  }
  if (selection?.type === 'island') {
    const i = doc.islands?.find((x) => x.id === selection.id)
    if (!i) return null
    const up = (patch: Partial<typeof i>) => commit({ ...doc, islands: doc.islands?.map((x) => (x.id === i.id ? { ...x, ...patch } : x)) })
    const rule = doc.scatter.find((r) => r.on?.includes(i.id))
    return (
      <Section title={tr('Floating island')} actions={<Button size="icon-xs" variant="ghost" title={tr('Delete (Del)')} aria-label={tr('Delete (Del)')} onClick={onDelete}><Trash2 /></Button>}>
        <Row label={tr('Name')}><Text value={i.name} onChange={(v) => up({ name: v })} /></Row>
        <Row label={tr('Altitude (m)')} hint={tr('Height of the top above the lowest point of the map; empty = floats just above the ground below it')}><Num value={i.altitude} allowEmpty step={1} min={0} onChange={(v) => up({ altitude: v })} /></Row>
        <Row label={tr('Thickness (m)')}><Num value={i.thickness} step={1} min={0.5} onChange={(v) => up({ thickness: v ?? 8 })} /></Row>
        <Row label={tr('Relief (m)')} hint={tr('Bumps on the top')}><Num value={i.relief} step={0.2} min={0} onChange={(v) => up({ relief: v ?? 0 })} /></Row>
        <Row label={tr('Roughness')} hint={tr('How jagged the underside is (0..1)')}><Num value={i.roughness} step={0.1} min={0} max={1} onChange={(v) => up({ roughness: v ?? 0.5 })} /></Row>
        <Row label={tr('Top material')}><MaterialSelect doc={doc} value={i.material} onChange={(v) => up({ material: v })} /></Row>
        <Row label={tr('Rock material')}><MaterialSelect doc={doc} value={i.side_material} onChange={(v) => up({ side_material: v })} /></Row>
        <Row label={tr('Shape')}>
          <div className="flex items-center gap-2">
            <Check label={tr('smooth')} value={i.smooth} onChange={(v) => up({ smooth: v })} />
            <Button size="xs" variant="outline" onClick={() => up({ seed: i.seed + 1 })}>{tr('Another variation')}</Button>
          </div>
        </Row>
        {doc.teams.length > 0 && <Row label={tr('Team')}><TeamSelect doc={doc} value={i.team} onChange={(v) => up({ team: v })} /></Row>}
        <Button size="xs" variant="outline" className="w-full" onClick={() => {
          if (rule) {
            const on = rule.on!.filter((x) => x !== i.id)
            commit({ ...doc, scatter: on.length ? doc.scatter.map((r) => (r === rule ? { ...r, on } : r)) : doc.scatter.filter((r) => r !== rule) })
          } else commit({ ...doc, scatter: [...doc.scatter, islandVegetation(i.id, i.name || i.id)] })
        }}>
          {rule ? tr('Remove the vegetation of this island') : tr('Fill the top with vegetation')}
        </Button>
        <p className="text-[11px] text-muted-foreground">{tr('Drag it to move it with everything on top. Drag a corner to reshape it, double-click the outline to add one.')}</p>
      </Section>
    )
  }
  if (selection?.type === 'bridge') {
    const b = doc.bridges?.find((x) => x.id === selection.id)
    if (!b) return null
    const up = (patch: Partial<typeof b>) => commit({ ...doc, bridges: doc.bridges?.map((x) => (x.id === b.id ? { ...x, ...patch } : x)) })
    return (
      <Section title={tr('Bridge')} actions={<Button size="icon-xs" variant="ghost" title={tr('Delete (Del)')} aria-label={tr('Delete (Del)')} onClick={onDelete}><Trash2 /></Button>}>
        <Row label={tr('Name')}><Text value={b.name} onChange={(v) => up({ name: v })} /></Row>
        <Row label={tr('Width (m)')}><Num value={b.width} step={0.5} min={0.5} onChange={(v) => up({ width: v ?? b.width })} /></Row>
        <Row label={tr('Sag (m)')} hint={tr('How much the middle hangs; negative = arched')}><Num value={b.sag} step={0.25} onChange={(v) => up({ sag: v ?? 0 })} /></Row>
        <Row label={tr('Material')}><MaterialSelect doc={doc} value={b.material} onChange={(v) => up({ material: v })} /></Row>
        <Row label={tr('Options')}><Check label={tr('rails')} value={b.rails} onChange={(v) => up({ rails: v })} /></Row>
        <p className="text-[11px] text-muted-foreground">{tr('Each end rests on the island or the ground under it.')}</p>
      </Section>
    )
  }
  if (selection?.type === 'tunnel') {
    const t = doc.tunnels?.find((x) => x.id === selection.id)
    if (!t) return null
    const up = (patch: Partial<typeof t>) => commit({ ...doc, tunnels: doc.tunnels?.map((x) => (x.id === t.id ? { ...x, ...patch } : x)) })
    return (
      <Section title={tr('Tunnel')} actions={<Button size="icon-xs" variant="ghost" title={tr('Delete (Del)')} aria-label={tr('Delete (Del)')} onClick={onDelete}><Trash2 /></Button>}>
        <Row label={tr('Name')}><Text value={t.name} onChange={(v) => up({ name: v })} /></Row>
        <Row label={tr('Width (m)')}><Num value={t.width} step={0.5} min={1} onChange={(v) => up({ width: v ?? t.width })} /></Row>
        <Row label={tr('Height (m)')}><Num value={t.height} step={0.5} min={1.5} onChange={(v) => up({ height: v ?? t.height })} /></Row>
        <Row label={tr('Earth above (m)')} hint={tr('Ground over the ceiling, at least; more = deeper')}><Num value={t.cover} step={0.5} min={0.2} onChange={(v) => up({ cover: v ?? 1 })} /></Row>
        <Row label={tr('Steepest floor (°)')} hint={tr('Lower = longer ways down')}><Num value={t.max_slope} step={1} min={2} max={45} onChange={(v) => up({ max_slope: v ?? 18 })} /></Row>
        <Row label={tr('Floor material')}><MaterialSelect doc={doc} value={t.material} onChange={(v) => up({ material: v })} /></Row>
        <Row label={tr('Wall material')}><MaterialSelect doc={doc} value={t.wall_material} onChange={(v) => up({ wall_material: v })} /></Row>
        <Row label={tr('Options')}><Check label={tr('smooth')} value={t.smooth} onChange={(v) => up({ smooth: v })} /></Row>
        <p className="text-[11px] text-muted-foreground">{tr('Drag the mouths to move them, double-click the line to add a bend. It dives and comes up by itself.')}</p>
      </Section>
    )
  }
  return <MapSettings project={project} mapRef={mapRef} doc={doc} catalog={catalog} commit={commit} report={report} onEditShape={onEditShape} onTextures={onTextures} />
}

/** A light mix of trees, bushes and rocks for the top of an island. */
function islandVegetation(id: string, name: string): ScatterRule {
  const item = (kind: string, weight: number, lo: number, hi: number) => ({ kind, asset: null, weight, scale_min: lo, scale_max: hi, radius: null })
  return {
    id: newId('scatter-'), name: tr('Vegetation: {name}', { name }), items: [item('tree', 2, 0.6, 1), item('bush', 3, 0.7, 1.1), item('rock', 1, 0.5, 0.9)],
    density: 4, min_distance: 2.2, regions: [], exclude_regions: [], materials: [], height_min: null, height_max: null, slope_max: null,
    path_distance_min: null, path_distance_max: null, paths: [], object_distance_min: 1, mode: 'area', avoid_water: true, align_to_path: false,
    seed: 0, enabled: true, layer: 'scatter', on: [id],
  }
}

export function Check({ label, value, onChange }: { label: string; value: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex items-center gap-1 text-xs">
      <input type="checkbox" checked={value} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  )
}

function MapSettings({ project, mapRef, doc, catalog, commit, report, onEditShape, onTextures }: { project: Project; report?: MapReport; onEditShape?: () => void; mapRef?: string | null; doc: MapDoc; catalog?: MapCatalog; commit: Commit; onTextures?: (variations: number) => void }) {
  const [variations, setVariations] = useState(2)
  const t = doc.terrain
  const upT = (patch: Partial<typeof t>) => commit({ ...doc, terrain: { ...t, ...patch } })
  const upL = (patch: Partial<MapDoc['look']>) => commit({ ...doc, look: { ...doc.look, ...patch } })
  const upM = (id: string, patch: Partial<Material>) => commit({ ...doc, materials: doc.materials.map((m) => (m.id === id ? { ...m, ...patch } : m)) })
  return (
    <div className="space-y-3">
      <p className="text-[11px] text-muted-foreground">{tr('Nothing selected: map settings. Click an object, path or region to edit it.')}</p>
      <Section title={tr('Map')}>
        <Row label={tr('Name')}><Text value={doc.name} onChange={(v) => commit({ ...doc, name: v.replace(/[^\w-]/g, '_') || 'map' })} /></Row>
        <Row label={tr('Theme')} hint={tr('Describes the place; used in AI prompts with the project style')}><Text value={doc.theme} onChange={(v) => commit({ ...doc, theme: v })} /></Row>
        <Row label={tr('Seed')}><Num value={doc.seed} step={1} onChange={(v) => commit({ ...doc, seed: Math.round(v ?? 1) })} /></Row>
      </Section>
      <Section title={tr('Shape')}><ShapeSection project={project.slug} doc={doc} catalog={catalog} report={report} commit={commit} onEdit={onEditShape} /></Section>
      <Section title={tr('Terrain')} actions={t.ops.length > 0 ? (
        <Button size="xs" variant="ghost" onClick={() => upT({ ops: [] })} title={tr('Remove every sculpt stroke')}>{tr('Clear sculpt ({count})', { count: t.ops.length })}</Button>
      ) : undefined}>
        <Row label={tr('Generator')}>
          <NativeSelect size="sm" wrapperClassName="w-full" value={t.generator} onChange={(e) => upT({ generator: e.target.value as typeof t.generator })}>
            {['flat', 'hills', 'mountains', 'island', 'valley', 'plateaus'].map((g) => <option key={g} value={g}>{TERRAIN_SHAPES[g]}</option>)}
          </NativeSelect>
        </Row>
        <Row label={tr('Base level')}><Num value={t.base} step={0.05} min={0} max={1} onChange={(v) => upT({ base: v ?? 0 })} /></Row>
        <Row label={tr('Relief')}><Num value={t.relief} step={0.05} min={0} max={1} onChange={(v) => upT({ relief: v ?? 0 })} /></Row>
        <Row label={tr('Feature size (m)')}><Num value={t.feature_size} step={5} min={1} onChange={(v) => upT({ feature_size: v ?? 40 })} /></Row>
        <Row label={tr('Height range (m)')}><Num value={t.height_scale} step={1} min={0} onChange={(v) => upT({ height_scale: v ?? 16 })} /></Row>
        <Row label={tr('Water level')} hint={tr('0..1; empty = no sea')}><Num value={t.water_level} allowEmpty step={0.02} min={0} max={1} onChange={(v) => upT({ water_level: v })} /></Row>
        <Row label={tr('Erosion')}><Num value={t.erosion} step={5} min={0} max={60} onChange={(v) => upT({ erosion: Math.round(v ?? 0) })} /></Row>
      </Section>
      <Section title={tr('Materials')} actions={(
        <Button size="icon-xs" variant="ghost" title={tr('Add material')} aria-label={tr('Add material')}
          onClick={() => commit({ ...doc, materials: [...doc.materials, { id: newId('mat-'), name: '', preset: 'grass', color: null, color2: null, texture: null, tiling: 4, roughness: 0.8, rule: null, prompt: '' }] })}>
          <Plus />
        </Button>
      )}>
        {doc.materials.map((m) => (
          <div key={m.id} className="space-y-1 rounded-md border p-1.5">
            <div className="flex items-center gap-1.5">
              <img src={mapApi.swatchUrl(m.preset, m.color, m.color2)} alt="" className="size-8 rounded" />
              <div className="min-w-0 flex-1"><Text value={shownName(m)} onChange={(v) => upM(m.id, { name: v })} /></div>
              <NativeSelect size="sm" aria-label={tr('Texture preset')} value={m.preset} onChange={(e) => upM(m.id, { preset: e.target.value })}>
                {(catalog?.materials ?? []).map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
              </NativeSelect>
            </div>
            <div className="grid grid-cols-3 gap-1">
              <Color value={m.color} onChange={(v) => upM(m.id, { color: v })} />
              <Color value={m.color2} onChange={(v) => upM(m.id, { color2: v })} />
              <Num value={m.tiling} step={0.5} min={0.1} onChange={(v) => upM(m.id, { tiling: v ?? 4 })} />
            </div>
            {m.texture && <p className="truncate font-mono text-[10px] text-muted-foreground" title={m.texture}>{tr('texture: {ref}', { ref: m.texture })}</p>}
            {!!m.variants?.length && (
              <div className="flex flex-wrap gap-1" role="radiogroup" aria-label={tr('Texture variations')}>
                {m.variants.map((ref) => {
                  const url = textureUrl(project.slug, mapRef, ref)
                  return (
                    <button key={ref} type="button" role="radio" aria-checked={m.texture === ref} title={ref} onClick={() => upM(m.id, { texture: ref })}
                      className={cn('size-12 overflow-hidden rounded border-2 bg-muted bg-[length:50%]', m.texture === ref ? 'border-primary' : 'border-transparent hover:border-muted-foreground')}
                      style={url ? { backgroundImage: `url("${url}")` } : undefined} />
                  )
                })}
              </div>
            )}
          </div>
        ))}
        {onTextures ? (
          <div className="flex items-center gap-1">
            <Button size="xs" variant="outline" className="flex-1" onClick={() => onTextures(variations)}><Sparkles />{' '}{tr('AI textures for all')}</Button>
            <NativeSelect size="sm" aria-label={tr('Variations per material')} title={tr('Variations per material: the one that repeats best is used, the others stay to choose from')} value={String(variations)} onChange={(e) => setVariations(Number(e.target.value))}>
              {[1, 2, 4].map((n) => <option key={n} value={n}>{n}×</option>)}
            </NativeSelect>
          </div>
        ) : <p className="text-[11px] text-muted-foreground">{tr('Create the map to make AI textures for its materials.')}</p>}
        {doc.paint.length > 0 && (
          <Button size="xs" variant="ghost" onClick={() => commit({ ...doc, paint: [] })}>{tr('Clear painted strokes ({count})', { count: doc.paint.length })}</Button>
        )}
      </Section>
      <TilesSection doc={doc} commit={commit} />
      <Section title={tr('Safe zone (battle royale)')} actions={(
        <Button size="icon-xs" variant="ghost" title={tr('Add circle')} aria-label={tr('Add circle')} onClick={() => {
          const z = doc.zones ?? []
          const last = z[z.length - 1]
          commit({ ...doc, zones: [...z, last ? { ...last, radius: Math.round(last.radius * 0.55), damage: last.damage * 2 } : { x: doc.size[0] / 2, y: doc.size[1] / 2, radius: Math.round(Math.min(...doc.size) * 0.45), wait: 90, shrink: 60, damage: 1 }] })
        }}><Plus /></Button>
      )}>
        {(doc.zones ?? []).map((z, i) => {
          const upZ = (patch: Partial<typeof z>) => commit({ ...doc, zones: doc.zones!.map((x, j) => (j === i ? { ...x, ...patch } : x)) })
          return (
            <div key={i} className="space-y-1 rounded-md border p-1.5">
              <div className="flex items-center justify-between text-xs">
                <span>{tr('Circle {n}', { n: i + 1 })}</span>
                <Button size="icon-xs" variant="ghost" title={tr('Delete')} aria-label={tr('Delete')} onClick={() => commit({ ...doc, zones: doc.zones!.filter((_, j) => j !== i) })}><Trash2 /></Button>
              </div>
              <Row label={tr('x / y / radius (m)')}>
                <div className="grid grid-cols-3 gap-1"><Num value={z.x} onChange={(v) => upZ({ x: v ?? z.x })} /><Num value={z.y} onChange={(v) => upZ({ y: v ?? z.y })} /><Num value={z.radius} min={1} onChange={(v) => upZ({ radius: v ?? z.radius })} /></div>
              </Row>
              <Row label={tr('wait / shrink (s)')}>
                <div className="grid grid-cols-2 gap-1"><Num value={z.wait} min={0} onChange={(v) => upZ({ wait: v ?? 0 })} /><Num value={z.shrink} min={0} onChange={(v) => upZ({ shrink: v ?? 0 })} /></div>
              </Row>
              <Row label={tr('Damage per second')}><Num value={z.damage} step={0.5} min={0} onChange={(v) => upZ({ damage: v ?? 0 })} /></Row>
            </div>
          )
        })}
        {!doc.zones?.length && <p className="text-[11px] text-muted-foreground">{tr('No circles. Add one for a map with a shrinking safe area.')}</p>}
      </Section>
      <Section title={tr('Lighting')}>
        <Row label={tr('Tint')}><Color value={doc.look.tint} onChange={(v) => upL({ tint: v })} /></Row>
        <Row label={tr('Ambient')}><Num value={doc.look.ambient} step={0.05} min={0.2} max={1.5} onChange={(v) => upL({ ambient: v ?? 1 })} /></Row>
        <Row label={tr('Glow')} hint={tr('Lamps, fires and magic')}><Num value={doc.look.glow} step={0.1} min={0} max={2} onChange={(v) => upL({ glow: v ?? 1 })} /></Row>
        <Row label={tr('Relief shading')}><Num value={doc.look.relief} step={0.1} min={0} max={3} onChange={(v) => upL({ relief: v ?? 1 })} /></Row>
        <Row label={tr('Vignette')}><Num value={doc.look.vignette} step={0.05} min={0} max={1} onChange={(v) => upL({ vignette: v ?? 0 })} /></Row>
        <Row label={tr('Sun azimuth (°)')}><Num value={doc.look.sun_azimuth} step={15} onChange={(v) => upL({ sun_azimuth: v ?? 315 })} /></Row>
        <Row label={tr('Water color')}><Color value={doc.look.water_color} onChange={(v) => upL({ water_color: v })} /></Row>
      </Section>
      {doc.teams.length > 0 && (
        <Section title={tr('Teams')}>
          {doc.teams.map((t2) => (
            <div key={t2.id} className="grid grid-cols-[1fr_3rem] gap-1">
              <Text value={t2.name} onChange={(v) => commit({ ...doc, teams: doc.teams.map((x) => (x.id === t2.id ? { ...x, name: v } : x)) })} />
              <Color value={t2.color} onChange={(v) => commit({ ...doc, teams: doc.teams.map((x) => (x.id === t2.id ? { ...x, color: v } : x)) })} />
            </div>
          ))}
        </Section>
      )}
    </div>
  )
}

function TilesSection({ doc, commit }: { doc: MapDoc; commit: Commit }) {
  const layer = doc.tiles
  if (!layer) {
    return (
      <Section title={tr('Tiles')}>
        <p className="text-[11px] text-muted-foreground">{tr('A grid of terrain cells, auto-tiled with blended edges. Paint it with the Tiles tool (T).')}</p>
        <Button size="xs" variant="outline" onClick={() => commit({ ...doc, tiles: newTileLayer(doc) })}><Plus />{tr('Add tile layer')}</Button>
      </Section>
    )
  }
  const upLayer = (next: TileLayer) => commit({ ...doc, tiles: next })
  const upT = (id: string, patch: Partial<TileTerrain>) => upLayer({ ...layer, terrains: layer.terrains.map((t) => (t.id === id ? { ...t, ...patch } : t)) })
  const counts = cellCounts(layer)
  const rows = layer.grid.length
  const cols = Math.max(0, ...layer.grid.map((l) => l.length))
  return (
    <Section title={tr('Tiles')} actions={(
      <>
        <Button size="icon-xs" variant="ghost" title={tr('Add terrain')} aria-label={tr('Add terrain')}
          onClick={() => upLayer({ ...layer, terrains: [...layer.terrains, { id: nextTerrainId(layer.terrains), name: '', material: doc.materials[0]?.id ?? null, color: null }] })}>
          <Plus />
        </Button>
        <Button size="icon-xs" variant="ghost" title={tr('Remove the tile layer')} aria-label={tr('Remove the tile layer')} onClick={() => commit({ ...doc, tiles: null })}>
          <Trash2 />
        </Button>
      </>
    )}>
      <Row label={tr('Cell size (m)')} hint={tr('Changing it resamples the painted cells')}>
        <Num value={layer.cell} step={0.5} min={0.25} max={Math.max(doc.size[0], doc.size[1])} onChange={(v) => v && v !== layer.cell && upLayer(resizeLayer(layer, doc.size, v))} />
      </Row>
      <p className="text-[11px] text-muted-foreground">{tr('{rows} × {cols} cells', { rows, cols })}</p>
      {layer.terrains.map((t) => (
        <div key={t.id} className="space-y-1 rounded-md border p-1.5">
          <div className="grid grid-cols-[2.5rem_1fr_auto] items-center gap-1">
            <Text value={t.id} onChange={(v) => upLayer(renameTerrain(layer, t.id, v.trim().slice(0, 1)))} />
            <Text value={t.name} placeholder={tr('Name')} onChange={(v) => upT(t.id, { name: v })} />
            <Button size="icon-xs" variant="ghost" title={tr('Remove terrain and its cells')} aria-label={tr('Remove terrain and its cells')}
              onClick={() => upLayer(removeTerrain(layer, t.id))}>
              <Trash2 />
            </Button>
          </div>
          <div className="grid grid-cols-[1fr_3rem] gap-1">
            <MaterialSelect doc={doc} value={t.material} onChange={(v) => upT(t.id, { material: v })} empty={tr('(flat color)')} />
            <Color value={t.color} onChange={(v) => upT(t.id, { color: v })} />
          </div>
          <p className="text-[10px] text-muted-foreground">{tr('{count} cells', { count: counts.get(t.id) ?? 0 })}</p>
        </div>
      ))}
      {counts.size > 0 && (
        <Button size="xs" variant="ghost" onClick={() => upLayer({ ...layer, grid: layer.grid.map((l) => '.'.repeat(l.length)) })}>
          {tr('Clear tiles')}
        </Button>
      )}
    </Section>
  )
}

// ---------------------------------------------------------------- fill and scatter

const FILL_EXAMPLES = [
  tr('dense dead forest in the jungle, gas lamps along the lanes, graves near the river, night'),
  tr('rocks and cliffs on the edges, bushes along the roads'),
  tr('ruins and statues in the jungle, fires in the bases, fog'),
]

export function ScatterPanel({ project, doc, kinds, commit, evaluation }: { project: Project; doc: MapDoc; kinds: Map<string, Kind>; commit: Commit; evaluation: Evaluation | null }) {
  const [prompt, setPrompt] = useState('')
  const [replace, setReplace] = useState(false)
  const [llm, setLlm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notes, setNotes] = useState<string[]>([])
  const counts = useMemo(() => {
    const c = new Map<string, number>()
    for (const i of evaluation?.scatter ?? []) c.set(i.rule, (c.get(i.rule) ?? 0) + 1)
    return c
  }, [evaluation])
  const fill = async () => {
    if (!prompt.trim()) return
    setBusy(true)
    try {
      const r = await mapApi.fillPlan(project.slug, doc, prompt, replace, llm)
      if (!r.plan.rules.length && !r.plan.look) {
        toast.error(tr('Nothing in the prompt matches a fill preset (try: forest, rocks, graves, lamps, fences, bushes, ruins, statues, fires, night, fog).'))
      } else {
        commit(r.doc)
        toast.success(tr('{count} fill rules added', { count: r.plan.rules.length }))
      }
      setNotes(r.plan.notes)
    } catch (e) {
      toast.error(String(e instanceof Error ? e.message : e))
    } finally {
      setBusy(false)
    }
  }
  const upR = (id: string, patch: Partial<ScatterRule>) => commit({ ...doc, scatter: doc.scatter.map((r) => (r.id === id ? { ...r, ...patch } : r)) })
  const regionKeys = useMemo(() => [...new Set([...doc.regions.map((r) => r.kind), ...doc.regions.map((r) => r.id)])], [doc.regions])
  return (
    <div className="space-y-3">
      <Section title={tr('Fill from prompt')}>
        <Textarea className="min-h-20 text-xs" value={prompt} placeholder={FILL_EXAMPLES[0]} onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) fill() }} />
        <div className="flex flex-wrap gap-1">
          {FILL_EXAMPLES.map((ex) => (
            <button key={ex} type="button" className="rounded border px-1.5 py-0.5 text-left text-[10px] text-muted-foreground hover:bg-muted" onClick={() => setPrompt(ex)}>{ex}</button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Check label={tr('replace existing rules')} value={replace} onChange={setReplace} />
          <Check label={tr('rewrite with local LLM')} value={llm} onChange={setLlm} />
        </div>
        <Button size="sm" className="w-full" onClick={fill} disabled={busy || !prompt.trim()}>
          {busy ? <Loader2 className="animate-spin" /> : <Sparkles />}{' '}{tr('Fill')}
        </Button>
        {notes.length > 0 && <ul className="list-disc pl-4 text-[11px] text-muted-foreground">{notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      </Section>
      <Section title={tr('Scatter rules ({count})', { count: doc.scatter.length })} actions={(
        <Button size="icon-xs" variant="ghost" title={tr('Add rule')} aria-label={tr('Add rule')}
          onClick={() => commit({ ...doc, scatter: [...doc.scatter, {
            id: newId('scatter-'), name: tr('New rule'), items: [{ kind: 'tree', asset: null, weight: 1, scale_min: 0.8, scale_max: 1.2, radius: null }], density: 2, min_distance: 3,
            regions: [], exclude_regions: [], materials: [], height_min: null, height_max: null, slope_max: null, path_distance_min: 2, path_distance_max: null, paths: [],
            object_distance_min: 2, mode: 'area', avoid_water: true, align_to_path: false, seed: 0, enabled: true, layer: 'scatter',
          }] })}>
          <Plus />
        </Button>
      )}>
        {doc.scatter.map((r) => (
          <details key={r.id} className={cn('rounded-md border p-1.5 text-xs', !r.enabled && 'opacity-60')}>
            <summary className="flex cursor-pointer items-center gap-1.5">
              <input type="checkbox" checked={r.enabled} aria-label={tr('Enabled')} onClick={(e) => e.stopPropagation()} onChange={(e) => upR(r.id, { enabled: e.target.checked })} />
              <span className="min-w-0 flex-1 truncate font-medium">{r.name || r.id}</span>
              <span className="text-muted-foreground">{counts.get(r.id) ?? 0}</span>
              <Button size="icon-xs" variant="ghost" title={tr('Delete rule')} aria-label={tr('Delete rule')} onClick={(e) => { e.preventDefault(); commit({ ...doc, scatter: doc.scatter.filter((x) => x.id !== r.id) }) }}><Trash2 /></Button>
            </summary>
            <div className="mt-2 space-y-1.5">
              <Row label={tr('Name')}><Text value={r.name} onChange={(v) => upR(r.id, { name: v })} /></Row>
              <Row label={tr('Mode')}>
                <NativeSelect size="sm" wrapperClassName="w-full" value={r.mode} onChange={(e) => upR(r.id, { mode: e.target.value as ScatterRule['mode'] })}>
                  <option value="area">{tr('fill area')}</option>
                  <option value="along_path">{tr('rows along paths')}</option>
                </NativeSelect>
              </Row>
              <Row label={tr('Density')} hint={tr('Instances per 100 m²')}><Num value={r.density} step={0.5} min={0} max={100} onChange={(v) => upR(r.id, { density: v ?? 0 })} /></Row>
              <Row label={tr('Spacing (m)')}><Num value={r.min_distance} step={0.5} min={0.2} onChange={(v) => upR(r.id, { min_distance: v ?? 1 })} /></Row>
              <Row label={tr('Only in')} hint={tr('Region kinds or ids, comma separated; empty = whole map')}>
                <Text value={r.regions.join(', ')} placeholder={regionKeys.slice(0, 3).join(', ')} onChange={(v) => upR(r.id, { regions: v.split(',').map((s) => s.trim()).filter(Boolean) })} />
              </Row>
              <Row label={tr('Avoid')}><Text value={r.exclude_regions.join(', ')} onChange={(v) => upR(r.id, { exclude_regions: v.split(',').map((s) => s.trim()).filter(Boolean) })} /></Row>
              <Row label={tr('Path distance')} hint={tr('Min / max meters from paths')}>
                <div className="grid grid-cols-2 gap-1">
                  <Num value={r.path_distance_min} allowEmpty step={0.5} min={0} onChange={(v) => upR(r.id, { path_distance_min: v })} />
                  <Num value={r.path_distance_max} allowEmpty step={0.5} min={0} onChange={(v) => upR(r.id, { path_distance_max: v })} />
                </div>
              </Row>
              <Row label={tr('Max slope (°)')}><Num value={r.slope_max} allowEmpty step={5} min={0} max={90} onChange={(v) => upR(r.id, { slope_max: v })} /></Row>
              <Row label={tr('Seed')}><Num value={r.seed} step={1} onChange={(v) => upR(r.id, { seed: Math.round(v ?? 0) })} /></Row>
              <div className="space-y-1">
                {r.items.map((it, i) => (
                  <div key={i} className="grid grid-cols-[1fr_3.5rem_1.5rem] items-center gap-1">
                    <NativeSelect size="sm" value={it.kind} onChange={(e) => upR(r.id, { items: r.items.map((x, j) => (j === i ? { ...x, kind: e.target.value } : x)) })}>
                      {[...kinds.values()].map((k) => <option key={k.id} value={k.id}>{k.title}</option>)}
                    </NativeSelect>
                    <Num value={it.weight} step={0.5} min={0.1} onChange={(v) => upR(r.id, { items: r.items.map((x, j) => (j === i ? { ...x, weight: v ?? 1 } : x)) })} />
                    <Button size="icon-xs" variant="ghost" aria-label={tr('Remove item')} disabled={r.items.length < 2} onClick={() => upR(r.id, { items: r.items.filter((_, j) => j !== i) })}><Trash2 /></Button>
                    <div className="col-span-3">
                      <AssetRefPicker project={project.slug} value={it.asset} compact onChange={(v) => upR(r.id, { items: r.items.map((x, j) => (j === i ? { ...x, asset: v } : x)) })} />
                    </div>
                  </div>
                ))}
                <Button size="xs" variant="ghost" onClick={() => upR(r.id, { items: [...r.items, { kind: 'rock', asset: null, weight: 1, scale_min: 0.8, scale_max: 1.2, radius: null }] })}>
                  <Plus />{' '}{tr('Item')}
                </Button>
              </div>
            </div>
          </details>
        ))}
      </Section>
    </div>
  )
}

// ---------------------------------------------------------------- assets

/** Ready 3D models for everything that has none: the starter kit or an installed free pack. */
function KitSection({ project, getDoc, commit }: { project: Project; getDoc: () => MapDoc; commit: Commit }) {
  const kits = useQuery({ queryKey: ['map-kits', project.slug], queryFn: () => mapApi.kits(project.slug) })
  const [kit, setKit] = useState('starter')
  const [busy, setBusy] = useState(false)
  const k = kits.data?.find((x) => x.id === kit)
  const use = async (overwrite: boolean) => {
    setBusy(true)
    try {
      const r = await mapApi.useKit(project.slug, getDoc(), kit, overwrite)
      commit(r.doc)
      toast.success(tr('{n} objects and vegetation items now have a model', { n: r.count }))
    } catch (e) {
      toast.error(String(e instanceof Error ? e.message : e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Section title={tr('Base models')}>
      <NativeSelect size="sm" className="w-full" value={kit} onChange={(e) => setKit(e.target.value)}>
        {(kits.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.installed ? x.title : tr('{title} (not installed)', { title: x.title })}</option>)}
      </NativeSelect>
      {k && (
        <p className="text-[11px] text-muted-foreground">
          {k.description} {tr('Author: {author}. License: {license}.', { author: k.author, license: k.license })}
        </p>
      )}
      {k && !k.installed ? (
        <Button size="xs" variant="outline" nativeButton={false} render={<Link to="/setup" />}>{tr('Install in Setup ({size} MB)', { size: Math.round(k.size / 1e6) })}</Button>
      ) : (
        <div className="flex gap-1">
          <Button size="xs" variant="outline" disabled={busy || !k} onClick={() => void use(false)}>{busy && <Loader2 className="animate-spin" />}{tr('Fill what has none')}</Button>
          <Button size="xs" variant="ghost" disabled={busy || !k} onClick={() => void use(true)}>{tr('Replace all')}</Button>
        </div>
      )}
    </Section>
  )
}

/** Url of a texture stored inside the map version being edited. */
function textureUrl(project: string, mapRef: string | null | undefined, ref: string): string | null {
  if (!mapRef || !ref.startsWith('file:')) return null
  const [slug, v] = mapRef.split('@v')
  return `/files/${encodeURIComponent(project)}/assets/${encodeURIComponent(slug)}/v${v}/${ref.slice(5)}`
}

export function AssetsPanel({ project, doc, kinds, refs, commit, getDoc }: { project: Project; doc: MapDoc; kinds: Map<string, Kind>; refs: Refs; commit: Commit; getDoc: () => MapDoc }) {
  const [target, setTarget] = useState<'auto' | '2d' | '3d'>('auto')
  const plan = useQuery({
    queryKey: ['map-asset-plan', project.slug, target, JSON.stringify([doc.objects.map((o) => [o.kind, o.asset, o.team]), doc.scatter.map((r) => r.items), doc.teams])],
    queryFn: () => mapApi.assetPlan(project.slug, doc, target),
  })
  // kinds used in the map with the asset currently set on them
  const used = useMemo(() => {
    const m = new Map<string, { count: number; assets: Set<string> }>()
    const add = (k: string, a: string | null) => {
      const e = m.get(k) ?? { count: 0, assets: new Set<string>() }
      e.count++
      if (a) e.assets.add(a)
      m.set(k, e)
    }
    for (const o of doc.objects) add(o.kind, o.asset)
    for (const r of doc.scatter) for (const it of r.items) add(it.kind, it.asset)
    return [...m.entries()].sort((a, b) => b[1].count - a[1].count)
  }, [doc])
  const setKindAsset = (k: string, ref: string | null, team?: string | null) => {
    const d = getDoc()
    commit({
      ...d,
      objects: d.objects.map((o) => (o.kind === k && (team === undefined || o.team === team) ? { ...o, asset: ref } : o)),
      scatter: team === undefined ? d.scatter.map((r) => ({ ...r, items: r.items.map((it) => (it.kind === k ? { ...it, asset: ref } : it)) })) : d.scatter,
    })
  }
  // generation: submits the jobs; jobs that depend on a master wait for it; each result is linked to the map
  const [running, setRunning] = useState<Record<string, { job: string; status: string }>>({})
  const queue = useRef<{ jobs: AssetJob[] }>({ jobs: [] })
  // server job id -> plan job id, written as soon as the job is submitted (the state above lags a render behind)
  const byJob = useRef(new Map<string, string>())
  const submitJob = async (j: AssetJob, input?: string) => {
    const params = { ...j.params, ...(input ? { input_asset: input } : {}) }
    const r = await api.submitJob({ project: project.slug, pipeline: j.pipeline, params, asset: j.asset, folder: j.folder, category: j.category })
    byJob.current.set(r.id, j.id)
    setRunning((s) => ({ ...s, [j.id]: { job: r.id, status: 'queued' } }))
  }
  useEffect(() => onForgeEvent((e) => {
    if (e.type !== 'job') return
    const jid = byJob.current.get(e.job.id)
    if (!jid) return
    setRunning((s) => ({ ...s, [jid]: { ...s[jid], status: e.job.status } }))
    if (e.job.status === 'done' && e.job.result) {
      const j = queue.current.jobs.find((x) => x.id === jid)
      if (!j) return
      const slug = e.job.result.split('@')[0]
      setKindAsset(j.kind, slug, j.team ?? undefined)
      for (const dep of queue.current.jobs.filter((x) => x.depends_on === jid)) void submitJob(dep, slug).catch((err) => toast.error(String(err)))
    } else if (e.job.status === 'error' || e.job.status === 'cancelled') {
      const j = queue.current.jobs.find((x) => x.id === jid)
      const waiting = queue.current.jobs.filter((x) => x.depends_on === jid).length
      toast.error(tr('Generation of {kind} did not finish ({status}); {count} dependent jobs were not started', { kind: j?.kind ?? jid, status: e.job.status, count: waiting }))
    }
  })) // re-subscribed every render on purpose: the handler must see the current getDoc/commit
  const generate = async (jobs: AssetJob[]) => {
    queue.current.jobs = [...queue.current.jobs.filter((x) => !jobs.some((y) => y.id === x.id)), ...jobs]
    try {
      for (const j of jobs.filter((x) => !x.depends_on || !jobs.some((y) => y.id === x.depends_on))) await submitJob(j)
      toast.message(tr('{count} generation jobs queued; results are linked to the map as they finish (then save)', { count: jobs.length }))
    } catch (err) {
      toast.error(String(err))
    }
  }
  const jobs = plan.data?.jobs ?? []
  return (
    <div className="space-y-3">
      <KitSection project={project} getDoc={getDoc} commit={commit} />
      <Section title={tr('Assets in the map')}>
        <p className="text-[11px] text-muted-foreground">{tr('Pick an asset for every object or scatter item of a kind, from this or another project. Without an asset the exports use a placeholder shape.')}</p>
        {used.map(([k, e]) => {
          const first = [...e.assets][0] ?? null
          return (
            <div key={k} className="space-y-1 rounded-md border p-1.5">
              <div className="flex items-center gap-1 text-xs">
                <span className="font-medium">{kinds.get(k)?.title ?? k}</span>
                <span className="text-muted-foreground">×{e.count}</span>
                {e.assets.size > 1 && <span className="ml-auto text-[10px] text-muted-foreground">{tr('{count} different assets', { count: e.assets.size })}</span>}
              </div>
              <AssetRefPicker project={project.slug} value={first} resolved={first ? refs.get(first)?.ref : undefined} onChange={(v) => setKindAsset(k, v)} />
            </div>
          )
        })}
      </Section>
      <Section title={tr('Own 3D models for the map')}>
        <KitBatch project={project} doc={doc} commit={commit} getDoc={getDoc} />
      </Section>
      <Section title={tr('Generate one by one')}>
        <p className="text-[11px] text-muted-foreground">
          {plan.data?.souls
            ? tr('The project has a Creator Soul: props are generated with it (2d.soul).')
            : tr('Generated in the project style (style written first in the prompt). The second team gets an edit of the first team\'s asset, so both stay identical except for the colors.')}
        </p>
        <Row label={tr('Output')}>
          <NativeSelect size="sm" wrapperClassName="w-full" value={target} onChange={(e) => setTarget(e.target.value as typeof target)}>
            <option value="auto">{tr('auto (3D structures, 2D props)')}</option>
            <option value="2d">{tr('2D top-down sprites')}</option>
            <option value="3d">{tr('3D models (for the engines)')}</option>
          </NativeSelect>
        </Row>
        {plan.isLoading && <p className="text-xs text-muted-foreground">{tr('loading…')}</p>}
        {jobs.length === 0 && plan.data && <p className="text-xs text-emerald-500">{tr('Every kind has an asset.')}</p>}
        {jobs.map((j) => (
          <div key={j.id} className="flex items-center gap-1.5 text-xs">
            <span className="min-w-0 flex-1 truncate" title={String(j.params.prompt ?? j.params.instruction ?? '')}>
              {j.title}{j.team ? ` · ${doc.teams.find((t) => t.id === j.team)?.name ?? j.team}` : ''} <span className="text-muted-foreground">({j.pipeline})</span>
            </span>
            {running[j.id] ? <span className="text-[10px] text-muted-foreground">{running[j.id].status}</span> : (
              <Button size="xs" variant="ghost" onClick={() => generate(j.depends_on ? jobs.filter((x) => x.id === j.depends_on || x.id === j.id) : [j])}>{tr('Generate')}</Button>
            )}
          </div>
        ))}
        {jobs.length > 1 && (
          <Button size="sm" className="w-full" onClick={() => generate(jobs)} disabled={Object.keys(running).length > 0}>
            <Sparkles />{' '}{tr('Generate all ({count})', { count: jobs.length })}
          </Button>
        )}
      </Section>
    </div>
  )
}

// ---------------------------------------------------------------- report and layers

export function ReportPanel({ report, stale }: { report?: MapReport; stale: boolean }) {
  if (!report) return <p className="text-xs text-muted-foreground">{tr('loading…')}</p>
  const checks = [...report.checks].sort((a, b) => Number(a.ok) - Number(b.ok) || (a.level === 'error' ? -1 : 1))
  return (
    <div className="space-y-2 text-xs">
      <div className={cn('rounded px-2 py-1 font-medium', report.ok ? 'bg-emerald-600/15 text-emerald-500' : 'bg-destructive/15 text-destructive')}>
        {report.ok ? tr('Validators pass') : tr('The map has errors')}{stale && ` · ${tr('updating…')}`}
      </div>
      <ul className="space-y-1">
        {checks.map((c, i) => (
          <li key={`${c.id}-${i}`} className="flex gap-1.5">
            {c.ok ? <CircleCheck className="mt-0.5 size-3.5 shrink-0 text-emerald-500" /> : c.level === 'error' ? <CircleX className="mt-0.5 size-3.5 shrink-0 text-destructive" />
              : c.level === 'warning' ? <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-amber-500" /> : <Info className="mt-0.5 size-3.5 shrink-0 text-sky-500" />}
            <span><span className="font-mono text-[10px] text-muted-foreground">{c.id}</span> {c.message}</span>
          </li>
        ))}
      </ul>
      {Object.keys(report.stats).length > 0 && (
        <dl className="grid grid-cols-2 gap-x-2 gap-y-0.5 border-t pt-2">
          {Object.entries(report.stats).map(([k, v]) => (
            <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="font-mono">{String(v)}</dd></div>
          ))}
        </dl>
      )}
    </div>
  )
}

export function LayersPanel({ doc, commit, hidden, setHidden }: { doc: MapDoc; commit: Commit; hidden: Set<string>; setHidden: (s: Set<string>) => void }) {
  const counts: Record<string, number> = {}
  for (const x of [...doc.objects, ...doc.paths, ...doc.regions, ...doc.scatter]) counts[x.layer] = (counts[x.layer] ?? 0) + 1
  return (
    <div className="space-y-1 text-xs">
      {doc.layers.map((l) => (
        <div key={l.id} className="flex items-center gap-1.5 rounded border px-2 py-1">
          <button type="button" aria-label={tr('Show/hide {layer}', { layer: shownName(l) })}
            onClick={() => { const n = new Set(hidden); if (n.has(l.id)) n.delete(l.id); else n.add(l.id); setHidden(n) }}>
            {hidden.has(l.id) ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
          </button>
          <button type="button" aria-label={tr('Lock/unlock {layer}', { layer: shownName(l) })}
            onClick={() => commit({ ...doc, layers: doc.layers.map((x) => (x.id === l.id ? { ...x, locked: !x.locked } : x)) })}>
            {l.locked ? <Lock className="size-3.5" /> : <LockOpen className="size-3.5 text-muted-foreground" />}
          </button>
          <span className="flex-1">{shownName(l)}</span>
          <span className="text-muted-foreground">{counts[l.id] ?? 0}</span>
        </div>
      ))}
      <p className="pt-1 text-[11px] text-muted-foreground">{tr('Hidden layers are only hidden in the editor; locked layers cannot be selected. Engine exports put each layer in its own group.')}</p>
    </div>
  )
}
