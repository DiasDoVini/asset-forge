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
import { mapApi, type MapDoc } from './types'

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
  const build = async () => {
    setBusy(true)
    try {
      let d = (await mapApi.template(project.slug, { template, theme, size: size === '' ? null : size, seed, lanes: lanes && tpl?.lanes.includes(lanes) ? lanes : null, density, options, kit })).doc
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
    <div className="flex h-full min-h-0 flex-col">
      {form}
      {doc ? (
        <div className="min-h-0 flex-1">
          <MapEditor key={gen} project={project} initial={doc} onSave={create} saving={pending !== null} saveLabel={tr('Create map')} />
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto p-4 md:p-6">
          <h2 className="text-[15px] font-semibold">{tr('Choose a layout')}</h2>
          <p className="mb-4 text-sm text-muted-foreground">{tr('Choose a layout and a theme, then Generate. Everything stays editable.')}</p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
            {(catalog.data?.templates ?? []).map((t) => (
              <button key={t.id} aria-pressed={t.id === template} onClick={() => setTemplate(t.id)}
                className={`flex flex-col rounded-2xl border p-4 text-left transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring ${t.id === template ? 'border-primary bg-primary/10' : 'bg-card/60 hover:border-primary/40 hover:bg-card'}`}>
                <span className="flex items-baseline justify-between gap-2 font-medium">{t.title}<span className="shrink-0 text-xs font-normal text-muted-foreground">{t.default_size} m</span></span>
                <span className="mt-1 line-clamp-3 text-sm text-muted-foreground">{t.description}</span>
              </button>
            ))}
          </div>
        </div>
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
