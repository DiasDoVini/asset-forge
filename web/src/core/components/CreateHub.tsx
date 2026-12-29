// "Create": every way of making something, by goal. The full list of tools stays one click away.
import { useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { ArrowRight, ChevronDown, Cpu, Search, Wand2, Zap } from 'lucide-react'
import { api, type PipelineInfo, type Project } from '../api'
import { pipelineTitle } from '../i18n/pipelines'
import { modLabel, modVars } from '../modality'
import { GOALS, listed, PURPOSES, purposeOf, type Goal, type Method } from '../tools'
import { PageBar } from './PageHeader'
import { ErrorState } from './PageState'
import { toolSummary } from '../toolText'
import { NewSpriteButton } from '@/modalities/2d/sprite/NewSprite'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { tr } from '@/core/i18n'

export function CreateHub({ project }: { project: Project }) {
  const modalities = useQuery({ queryKey: ['modalities'], queryFn: api.modalities })
  const tools = useMemo(() => (modalities.data ?? []).flatMap((m) => m.pipelines).filter(listed), [modalities.data])
  const has = (m: Method) => !m.pipeline || !modalities.data || tools.some((t) => t.id === m.pipeline)
  if (modalities.isError) return <ErrorState error={modalities.error} retry={() => modalities.refetch()} />
  const goals = GOALS.map((g) => ({ ...g, methods: g.methods.filter(has) })).filter((g) => g.methods.length)
  return (
    <div className="flex h-full flex-col">
      <PageBar crumbs={[{ to: `/p/${project.slug}`, label: project.name }]} title={tr('Create')} />
      <div className="min-h-0 flex-1 overflow-auto">
        <div className="mx-auto max-w-6xl space-y-8 p-4 md:p-6">
          <section aria-labelledby="create-new">
            <h2 id="create-new" className="mb-3 text-[15px] font-semibold">{tr('What do you want to create?')}</h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {goals.map((g) => <GoalCard key={g.id} goal={g} project={project} />)}
              <Link to={`/p/${project.slug}/refine`} className="group flex flex-col justify-between gap-3 rounded-2xl border border-primary/25 bg-primary/8 p-4 outline-none hover:bg-primary/12 focus-visible:ring-2 focus-visible:ring-ring sm:col-span-2">
                <div className="flex items-start gap-3">
                  <span className="mod-tint flex size-10 shrink-0 items-center justify-center rounded-xl"><Wand2 className="size-5" /></span>
                  <div><h3 className="font-semibold">{tr('Guided generation')}</h3><p className="mt-0.5 text-sm text-muted-foreground">{tr('The AI generates, looks at the result and adjusts it until it is good. Slower, for the pieces that matter most.')}</p></div>
                </div>
                <span className="flex items-center gap-1 text-sm font-medium text-primary">{tr('Start')}<ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" /></span>
              </Link>
            </div>
          </section>
          <AllTools project={project} tools={tools} />
        </div>
      </div>
    </div>
  )
}

function GoalCard({ goal: g, project }: { goal: Goal; project: Project }) {
  const Icon = g.icon
  const folder = useSearchParams()[0].get('folder') || undefined   // the folder that was open in Assets
  const to = (m: Method) => `/p/${project.slug}/${m.pipeline ? 'generate' : m.page}?${new URLSearchParams({ ...(m.pipeline && { pipeline: m.pipeline }), ...(folder && { folder }) })}`
  const [first, ...others] = g.methods.filter((m) => m.hub !== '')
  return (
    <div style={modVars(g.mod)} className="group relative flex flex-col rounded-2xl border bg-card/60 p-4 transition-colors focus-within:border-mod/60 hover:border-mod/60 hover:bg-card hover:shadow-[0_0_2rem_-0.75rem_var(--mod)]">
      <div className="flex items-start gap-3">
        <span className="mod-tint flex size-10 shrink-0 items-center justify-center rounded-xl"><Icon className="size-5" /></span>
        <div className="min-w-0">
          {/* the whole card opens the usual way; the other ways are their own links above it */}
          <Link to={to(first)} className="font-semibold outline-none after:absolute after:inset-0 after:rounded-2xl focus-visible:after:ring-2 focus-visible:after:ring-ring">{g.title}</Link>
          <p className="mt-0.5 text-sm text-muted-foreground">{g.description}</p>
        </div>
      </div>
      <ArrowRight aria-hidden className="absolute top-4 right-4 size-4 text-mod opacity-0 transition-opacity group-hover:opacity-100" />
      {others.length > 0 && <div className="mt-auto flex flex-wrap gap-1.5 pt-3 text-xs">
        <Link to={to(first)} tabIndex={-1} className="relative z-10 rounded-full border px-2 py-0.5 text-foreground/80 hover:bg-foreground/8 hover:text-foreground">{first.title}</Link>
        {others.map((m) => m.dialog === 'sprite'
          ? <NewSpriteButton key={m.title} project={project} folder={folder} label={m.title} className="relative z-10 h-auto rounded-full border-border bg-transparent px-2 py-0.5 text-xs leading-4 font-normal text-foreground/80 dark:border-border dark:bg-transparent [&_svg]:hidden" />
          : <Link key={m.title} to={to(m)} className="relative z-10 rounded-full border px-2 py-0.5 text-foreground/80 outline-none hover:bg-foreground/8 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">{m.hub ?? m.title}</Link>)}
      </div>}
    </div>
  )
}

function AllTools({ project, tools }: { project: Project; tools: PipelineInfo[] }) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const [mod, setMod] = useState('')
  const nav = useNavigate()
  const mods = [...new Set(tools.map((t) => t.modality))]
  const needle = q.trim().toLowerCase()
  const shown = tools.filter((t) => (!mod || t.modality === mod) && (!needle || `${pipelineTitle(t)} ${toolSummary(t)} ${t.description} ${t.id}`.toLowerCase().includes(needle)))
  const expanded = open || !!needle || !!mod
  return (
    <section aria-labelledby="create-tools">
      <h2 id="create-tools" className="text-[15px] font-semibold">{tr('All tools')}</h2>
      <p className="mt-0.5 mb-3 text-sm text-muted-foreground">{tr('Edit, animate and prepare assets for the game. You can also open an asset and use “Transform”.')}</p>
      <div className="flex flex-wrap items-center gap-2">
        {mods.map((m) => (
          <button key={m} style={modVars(m)} aria-pressed={mod === m} onClick={() => setMod(mod === m ? '' : m)}
            className={cn('flex h-8 items-center gap-2 rounded-full border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring', mod === m ? 'mod-tint border-mod/50' : 'hover:bg-foreground/6')}>
            <span className="size-2 rounded-full bg-mod" />{modLabel(m)}
          </button>
        ))}
        <div className="relative w-full sm:ml-auto sm:w-64">
          <Search className="absolute top-2 left-2.5 size-4 text-muted-foreground" aria-hidden />
          <Input className="pl-8" placeholder={tr('Search all tools…')} aria-label={tr('Search all tools')} value={q} onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && shown[0]) nav(`/p/${project.slug}/generate?pipeline=${shown[0].id}`) }} />
        </div>
      </div>
      {!expanded && (
        <button className="mt-4 flex items-center gap-1.5 rounded-lg text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring" onClick={() => setOpen(true)}>
          <ChevronDown className="size-4" />{tr('Show the {count} tools', { count: tools.length })}
        </button>
      )}
      {expanded && (
        <div className="mt-5 space-y-6">
          {[...PURPOSES.slice(1, 4), PURPOSES[0], PURPOSES[4]].map((x) => ({ ...x, list: shown.filter((t) => purposeOf(t) === x.id) })).filter((x) => x.list.length).map((x) => (
            <div key={x.id}>
              <h3 className="mb-2 text-sm font-medium text-muted-foreground">{x.title}</h3>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {x.list.map((t) => (
                  <Link key={t.id} to={`/p/${project.slug}/generate?pipeline=${t.id}`} title={t.description} style={modVars(t.modality)}
                    className="flex items-start gap-2.5 rounded-xl border bg-card/40 px-3 py-2.5 outline-none hover:border-mod/50 hover:bg-card focus-visible:ring-2 focus-visible:ring-ring">
                    <span className="mt-1.5 size-2 shrink-0 rounded-full bg-mod" />
                    <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{pipelineTitle(t)}</span><span className="line-clamp-1 text-xs text-muted-foreground">{toolSummary(t)}</span></span>
                    <GpuHint tool={t} />
                  </Link>
                ))}
              </div>
            </div>
          ))}
          {shown.length === 0 && <p className="text-sm text-muted-foreground">{tr('No tool matches this search.')}</p>}
        </div>
      )}
    </section>
  )
}

export function GpuHint({ tool, label }: { tool: PipelineInfo; label?: boolean }) {
  const gpu = tool.resources.includes('gpu')
  const text = gpu ? tr('Uses the graphics card') : tr('Light: runs on the processor')
  return <span className="flex shrink-0 items-center gap-1 text-xs text-muted-foreground" title={text}>{gpu ? <Zap className="size-3.5" aria-label={text} /> : <Cpu className="size-3.5" aria-label={text} />}{label && text}</span>
}
