// "New map" page: template, theme, size, seed, lanes, density and an optional fill prompt build a document in the
// browser (not saved yet); the editor opens on it and "Create map" saves it as a new asset (pipeline map.build).
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Loader2, Sparkles } from 'lucide-react'
import { toast } from 'sonner'
import { api, type Project } from '@/core/api'
import { onForgeEvent } from '@/core/events'
import { FolderSelect } from '@/core/components/Organize'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { NativeSelect } from '@/components/ui/native-select'
import { Textarea } from '@/components/ui/textarea'
import { tr } from '@/core/i18n'
import { MapEditor, useMapCatalog } from './MapEditor'
import { ShapeDialog, ShapePreview } from './ShapeDialog'
import { areaText, NO_BODY } from './ShapePanel'
import { area, naturalRatio, outlineFor, sizeFor } from './shape'
import { mapApi, type BodyKind, type MapDoc, type Outline, type OutlineShape } from './types'

export function NewMapPage() {
  const { project = '' } = useParams()
  const q = useQuery({ queryKey: ['project', project], queryFn: () => api.project(project) })
  if (q.isError) return <div className="p-8 text-destructive">{String(q.error)}</div>
  if (!q.data) return <div className="p-8 text-muted-foreground">{tr('Loading…')}</div>
  return <NewMapInner project={q.data} />
}

function NewMapInner({ project }: { project: Project }) {
  const [search] = useSearchParams()
  const catalog = useMapCatalog()
  const nav = useNavigate()
  const [template, setTemplate] = useState(search.get('template') ?? 'moba')
  const [theme, setTheme] = useState('verdant_fantasy')
  const [size, setSize] = useState<number | ''>('')
  const [length, setLength] = useState<number | ''>('')
  const [shape, setShape] = useState<{ outline: Outline; ratio: number } | null>(null) // null = a square
  const [drawing, setDrawing] = useState(false)
  const [body, setBody] = useState<BodyKind>('none')
  const [thickness, setThickness] = useState<number | ''>('')
  const [seed, setSeed] = useState(1)
  const [lanes, setLanes] = useState<number | null>(null)
  const [options, setOptions] = useState<Record<string, string>>({})
  const kits = useQuery({ queryKey: ['map-kits', project.slug], queryFn: () => mapApi.kits(project.slug) })
  const [kit, setKit] = useState('starter')
  const [density, setDensity] = useState(1)
  const [prompt, setPrompt] = useState('')
  const [name, setName] = useState('')
  const [folder, setFolder] = useState<string | undefined>(search.get('folder') ?? 'Maps')
  const [doc, setDoc] = useState<MapDoc | null>(null)
  const [gen, setGen] = useState(0)
  const [busy, setBusy] = useState(false)
  const [pending, setPending] = useState<string | null>(null)

  const tpl = catalog.data?.templates.find((t) => t.id === template)
  const longest = size === '' ? tpl?.default_size ?? 160 : size
  // a length makes `size` the width; without one the longest side is `size` and the shape keeps its proportions
  const [mapW, mapL] = length !== '' ? [longest, length] : sizeFor(longest, shape?.ratio ?? 1).map((v) => Math.max(16, v))
  const pickShape = (id: string) => {
    if (id === 'draw') return setDrawing(true)
    const o = id ? outlineFor(id as OutlineShape) : null
    setShape(o && { outline: o, ratio: naturalRatio(o) })
  }
  const patchShape = (patch: Partial<Outline>) => setShape((s) => { const o = { ...s!.outline, ...patch }; return { outline: o, ratio: naturalRatio(o) } })
  const build = async () => {
    setBusy(true)
    try {
      let d = (await mapApi.template(project.slug, { template, theme, size: mapW, length: mapL, outline: shape?.outline ?? null, body: body === 'none' ? null : { ...NO_BODY, kind: body, thickness: thickness === '' ? null : thickness }, seed, lanes: lanes && tpl?.lanes.includes(lanes) ? lanes : null, density, options, kit })).doc
      if (prompt.trim()) {
        const r = await mapApi.fillPlan(project.slug, d, prompt)
        d = r.doc
        r.plan.notes.forEach((n) => toast.message(n))
      }
      if (name.trim()) d = { ...d, name: name.trim().replace(/[^\w-]+/g, '_') }
      setDoc(d)
      setGen((g) => g + 1)
    } catch (e) {
      toast.error(String(e instanceof Error ? e.message : e))
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => onForgeEvent((e) => {
    if (e.type !== 'job' || e.job.id !== pending) return
    if (e.job.status === 'done' && e.job.result) {
      setPending(null)
      const [slug, v] = e.job.result.split('@v')
      nav(`/p/${project.slug}/a/${slug}/${parseInt(v, 10)}`)
      toast.success(tr('Done: {result}', { result: e.job.result }))
    } else if (e.job.status === 'error' || e.job.status === 'cancelled') {
      setPending(null)
      toast.error(e.job.error ?? tr('job cancelled'))
    }
  }), [pending, nav, project.slug])

  const create = async (d: MapDoc) => {
    try {
      const j = await api.submitJob({ project: project.slug, pipeline: 'map.build', params: { doc: d }, name: name.trim() || d.name, folder: folder || undefined, category: 'environment' })
      setPending(j.id)
      toast.message(tr('Creating map…'), { description: tr('job {id}', { id: j.id }) })
    } catch (e) {
      toast.error(String(e))
    }
  }

  const form = (
    <div className="flex flex-wrap items-end gap-2 border-b px-3 py-2">
      <Button size="icon-sm" variant="ghost" aria-label={tr('Back')} nativeButton={false} render={<Link to={`/p/${encodeURIComponent(project.slug)}`} />}><ArrowLeft /></Button>
      <Field label={tr('Layout')}>
        <NativeSelect size="sm" value={template} onChange={(e) => setTemplate(e.target.value)}>
          {(catalog.data?.templates ?? []).map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
        </NativeSelect>
      </Field>
      <Field label={tr('Theme')}>
        <NativeSelect size="sm" value={theme} onChange={(e) => setTheme(e.target.value)}>
          {(catalog.data?.themes ?? []).map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
        </NativeSelect>
      </Field>
      <Field label={tr('Size (m)')}>
        <Input className="h-7 w-20 text-xs" type="number" min={16} max={4096} placeholder={String(tpl?.default_size ?? '')} value={size}
          onChange={(e) => setSize(e.target.value === '' ? '' : Math.max(16, parseFloat(e.target.value)))} />
      </Field>
      <Field label={tr('Length (m)')}>
        <Input className="h-7 w-20 text-xs" type="number" min={16} max={4096} placeholder={String(mapL)} value={length} title={tr('Top to bottom. Empty = in proportion to the shape')}
          onChange={(e) => setLength(e.target.value === '' ? '' : Math.max(16, parseFloat(e.target.value)))} />
      </Field>
      <Field label={tr('Shape')}>
        <NativeSelect size="sm" value={shape?.outline.shape ?? ''} onChange={(e) => pickShape(e.target.value)}>
          <option value="">{tr('Square or rectangle')}</option>
          {(catalog.data?.shapes ?? []).filter((s) => s.id !== 'rectangle' && (s.id !== 'custom' || shape?.outline.shape === 'custom')).map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          <option value="draw">{tr('Draw or trace…')}</option>
        </NativeSelect>
      </Field>
      {shape?.outline.shape === 'polygon' && (
        <Field label={tr('Sides')}><Input className="h-7 w-16 text-xs" type="number" min={3} max={64} value={shape.outline.sides} onChange={(e) => patchShape({ sides: Math.min(64, Math.max(3, parseInt(e.target.value, 10) || 3)) })} /></Field>
      )}
      {shape?.outline.shape === 'ring' && (
        <Field label={tr('Hole (0..1)')}><Input className="h-7 w-16 text-xs" type="number" min={0.05} max={0.95} step={0.05} value={shape.outline.hole} onChange={(e) => patchShape({ hole: Math.min(0.95, Math.max(0.05, parseFloat(e.target.value) || 0.5)) })} /></Field>
      )}
      {shape && (
        <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <ShapePreview outline={shape.outline} ratio={mapW / mapL} className="size-8" />
          <span>{mapW} × {mapL} m<br />{areaText(area(shape.outline, [mapW, mapL]))}</span>
        </div>
      )}
      <Field label={tr('Under the ground')}>
        <NativeSelect size="sm" value={body} onChange={(e) => setBody(e.target.value as BodyKind)}>
          {(catalog.data?.bodies ?? []).map((b) => <option key={b.id} value={b.id}>{b.title}</option>)}
        </NativeSelect>
      </Field>
      {body !== 'none' && (
        <Field label={tr('Thickness (m)')}>
          <Input className="h-7 w-20 text-xs" type="number" min={0.5} value={thickness} placeholder={tr('automatic')} title={tr('As thick as it is wide: a square map becomes a cube, a circle a cylinder')}
            onChange={(e) => setThickness(e.target.value === '' ? '' : Math.max(0.1, parseFloat(e.target.value)))} />
        </Field>
      )}
      {tpl && tpl.lanes.length > 0 && (
        <Field label={tr('Lanes')}>
          <NativeSelect size="sm" value={lanes && tpl.lanes.includes(lanes) ? lanes : tpl.lanes[0]} onChange={(e) => setLanes(parseInt(e.target.value, 10))}>
            {[...tpl.lanes].sort().map((n) => <option key={n} value={n}>{n}</option>)}
          </NativeSelect>
        </Field>
      )}
      {tpl?.options.map((o) => (
        <Field key={o.id} label={o.title}>
          <NativeSelect size="sm" value={o.choices.some((c) => c.id === options[o.id]) ? options[o.id] : o.choices[0].id} onChange={(e) => setOptions({ ...options, [o.id]: e.target.value })}>
            {o.choices.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
          </NativeSelect>
        </Field>
      ))}
      <Field label={tr('3D models')}>
        <NativeSelect size="sm" value={kit} onChange={(e) => setKit(e.target.value)}>
          <option value="">{tr('Simple shapes')}</option>
          {(kits.data ?? []).map((k) => <option key={k.id} value={k.id} disabled={!k.installed}>{k.installed ? k.title : tr('{title} (install in Setup)', { title: k.title })}</option>)}
        </NativeSelect>
      </Field>
      <Field label={tr('Density')}>
        <Input className="h-7 w-16 text-xs" type="number" step={0.25} min={0} max={4} value={density} onChange={(e) => setDensity(parseFloat(e.target.value) || 0)} />
      </Field>
      <Field label={tr('Seed')}>
        <Input className="h-7 w-20 text-xs" type="number" value={seed} onChange={(e) => setSeed(parseInt(e.target.value, 10) || 0)} />
      </Field>
      <Field label={tr('Name')}>
        <Input className="h-7 w-36 text-xs" value={name} placeholder={tr('e.g. gothic_arena')} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label={tr('Folder')}>
        <FolderSelect project={project} value={folder} onChange={setFolder} className="h-7" />
      </Field>
      <Field label={tr('Fill prompt (optional)')} className="min-w-64 flex-1">
        <Textarea className="min-h-7 py-1 text-xs" rows={1} value={prompt} placeholder={tr('e.g. dead trees in the jungle, gas lamps along the lanes, night')} onChange={(e) => setPrompt(e.target.value)} />
      </Field>
      <Button size="sm" onClick={build} disabled={busy || !catalog.data}>
        {busy ? <Loader2 className="animate-spin" /> : <Sparkles />}{' '}{doc ? tr('Regenerate') : tr('Generate')}
      </Button>
    </div>
  )

  return (
    <div className="flex h-[calc(100dvh-3rem)] min-h-0 flex-col">
      {form}
      {drawing && <ShapeDialog project={project.slug} onClose={() => setDrawing(false)} onPick={(d) => { setShape(d); setLength('') }} />}
      {tpl && !doc && <p className="px-4 py-3 text-sm text-muted-foreground">{tpl.description}</p>}
      {doc ? (
        <div className="min-h-0 flex-1">
          <MapEditor key={gen} project={project} initial={doc} onSave={create} saving={pending !== null} saveLabel={tr('Create map')} />
        </div>
      ) : (
        <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">{tr('Choose a layout and a theme, then Generate. Everything stays editable.')}</div>
      )}
    </div>
  )
}

function Field({ label, children, className }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <label className={`flex flex-col gap-0.5 text-[11px] text-muted-foreground ${className ?? ''}`}>
      {label}
      {children}
    </label>
  )
}
