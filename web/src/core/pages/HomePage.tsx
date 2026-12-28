import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, ChevronRight, FolderPlus, Plus, Search } from 'lucide-react'
import { api, type Project } from '../api'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { AssetThumb } from '../components/AssetThumb'
import { Initial } from '../components/AppNav'
import { CreateProjectDialog } from '../components/CreateProjectDialog'
import { PageBody, PageHeader } from '../components/PageHeader'
import { EmptyState, ErrorState } from '../components/PageState'
import { modVars } from '../modality'
import { byRecent, isKit, recentProjects } from '../recents'
import { GOALS, type Goal } from '../tools'
import { cn } from '@/lib/utils'
import { tr } from '@/core/i18n'

const QUICK = ['image', 'model', 'character', 'map', 'pixel', 'sfx']

export default function HomePage() {
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const [q, setQ] = useState('')
  const [kitsOpen, setKitsOpen] = useState(false)
  const all = byRecent(projects.data ?? [])
  const own = all.filter((p) => !isKit(p))
  const kits = all.filter(isKit)
  const needle = q.trim().toLowerCase()
  const found = own.filter((p) => `${p.name} ${p.slug} ${p.description}`.toLowerCase().includes(needle))
  const recent = recentProjects()

  return (
    <PageBody>
      <PageHeader
        title={tr('What are we making today?')}
        description={tr('Pick up a project where you left off or start something new.')}
        actions={<CreateProjectDialog trigger={<Button><Plus />{' '}{tr('New project')}</Button>} />}
      />
      <Attention />
      {projects.isError && <ErrorState error={projects.error} retry={() => projects.refetch()} />}
      {projects.isLoading && <div role="status" aria-label={tr('Loading…')} className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">{[0, 1, 2, 3].map((i) => <div key={i} className="aspect-4/3 animate-pulse rounded-2xl bg-foreground/5" />)}</div>}
      {projects.data && own.length === 0 && (
        <EmptyState
          icon={<FolderPlus />}
          title={tr('No projects yet')}
          description={tr('Create a project to define the game\'s style and start generating assets.')}
          action={<CreateProjectDialog trigger={<Button><Plus />{' '}{tr('New project')}</Button>} />}
        />
      )}
      {own.length > 0 && (
        <div className="space-y-8">
          <section aria-labelledby="home-continue">
            <h2 id="home-continue" className="mb-3 text-[15px] font-semibold">{recent.length ? tr('Continue') : tr('Latest projects')}</h2>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">{own.slice(0, 4).map((p) => <ProjectCard key={p.slug} project={p} />)}</div>
          </section>
          <QuickStart projects={own} />
          <section aria-labelledby="home-all">
            <div className="mb-3 flex flex-wrap items-center gap-3">
              <h2 id="home-all" className="text-[15px] font-semibold">{tr('All projects')} <span className="font-normal text-muted-foreground">{own.length}</span></h2>
              <div className="relative ml-auto w-full sm:w-64">
                <Search className="absolute top-2 left-2.5 size-4 text-muted-foreground" aria-hidden />
                <Input className="pl-8" placeholder={tr('Search projects…')} aria-label={tr('Search projects')} value={q} onChange={(e) => setQ(e.target.value)} />
              </div>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">{found.map((p) => <ProjectRow key={p.slug} project={p} />)}</div>
            {found.length === 0 && <p className="text-sm text-muted-foreground">{tr('No project with this name.')}</p>}
          </section>
          {kits.length > 0 && (
            <section>
              <button aria-expanded={kitsOpen} onClick={() => setKitsOpen(!kitsOpen)} className="flex items-center gap-1.5 rounded-lg text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                <ChevronRight className={cn('size-4 transition-transform', kitsOpen && 'rotate-90')} />{tr('Model kits of the map editor ({count})', { count: kits.length })}
              </button>
              {kitsOpen && <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">{kits.map((p) => <ProjectRow key={p.slug} project={p} />)}</div>}
            </section>
          )}
        </div>
      )}
    </PageBody>
  )
}

/** One compact strip with everything that stops the tools from working. */
function Attention() {
  const health = useQuery({ queryKey: ['health'], queryFn: api.health })
  const setup = useQuery({ queryKey: ['setup'], queryFn: api.setup, staleTime: 60_000 })
  const missing = (setup.data?.items ?? []).filter((i) => i.required && i.state !== 'ok').map((i) => i.title)
  const errors = Object.entries(health.data?.modality_errors ?? {}).map(([k, v]) => `${k}: ${v}`)
  const lines = [
    missing.length > 0 && { text: tr('Essential items missing: {items}.', { items: missing.join(', ') }), to: '/setup', action: tr('Install') },
    health.data && !health.data.comfy.online && { text: tr('The generators are stopped: creating with AI needs them running.'), to: '/options?tab=comfy', action: tr('Start') },
    errors.length > 0 && { text: tr('Modalities with errors: {entries}', { entries: errors.join('; ') }), to: '/options?tab=server', action: tr('See details') },
  ].filter((x) => !!x)
  if (!lines.length) return null
  return (
    <ul className="mb-6 divide-y divide-warning/20 rounded-xl border border-warning/30 bg-warning/8 text-sm" aria-label={tr('Needs attention')}>
      {lines.map((l) => (
        <li key={l.to} className="flex items-center gap-3 px-3 py-2">
          <AlertTriangle className="size-4 shrink-0 text-warning" /><span className="min-w-0 flex-1">{l.text}</span>
          <Link to={l.to} className="shrink-0 font-medium text-primary underline-offset-2 hover:underline">{l.action}</Link>
        </li>
      ))}
    </ul>
  )
}

function ProjectCard({ project: p }: { project: Project }) {
  const assets = useQuery({ queryKey: ['assets', p.slug, 'all'], queryFn: () => api.assets(p.slug, {}), staleTime: 60_000 })
  const shown = p.nsfw ? [] : [...(assets.data ?? [])].filter((a) => a.preview_url).sort((a, b) => b.created.localeCompare(a.created)).slice(0, 4)
  return (
    <Link to={`/p/${p.slug}`} className="group overflow-hidden rounded-2xl border bg-card/60 outline-none transition-colors hover:border-primary/50 focus-visible:ring-2 focus-visible:ring-ring">
      <div className={cn('grid aspect-16/10 gap-px overflow-hidden bg-border', shown.length > 1 && 'grid-cols-2', shown.length > 2 && 'grid-rows-2')}>
        {shown.map((a, i) => <AssetThumb key={a.slug} asset={a} className={cn('size-full min-h-0', shown.length === 3 && i === 0 && 'row-span-2')} />)}
        {shown.length === 0 && <div className="flex items-center justify-center bg-card"><Initial name={p.name} className="size-14 rounded-2xl text-2xl" /></div>}
      </div>
      <div className="border-t px-3 py-2.5">
        <h3 className="truncate font-medium">{p.name}</h3>
        <p className="text-xs text-muted-foreground">{assets.data ? assets.data.length === 1 ? tr('1 asset') : tr('{count} assets', { count: assets.data.length }) : ' '}</p>
      </div>
    </Link>
  )
}

function ProjectRow({ project: p }: { project: Project }) {
  return (
    <Link to={`/p/${p.slug}`} className="flex items-center gap-3 rounded-xl border bg-card/40 p-3 outline-none transition-colors hover:border-primary/50 hover:bg-card focus-visible:ring-2 focus-visible:ring-ring">
      <Initial name={p.name} className="size-9 rounded-lg text-sm" />
      <span className="min-w-0">
        <span className="block truncate text-sm font-medium">{p.name}</span>
        <span className="block truncate text-xs text-muted-foreground">{p.description || p.style.prompt || tr('no style defined')}</span>
      </span>
    </Link>
  )
}

/** Straight to a tool: with one project it opens at once, with more it asks which. */
function QuickStart({ projects }: { projects: Project[] }) {
  const [goal, setGoal] = useState<Goal>()
  const nav = useNavigate()
  const open = (g: Goal, p: Project) => {
    const m = g.methods[0]
    nav(`/p/${p.slug}/${m.pipeline ? `generate?pipeline=${m.pipeline}` : m.page}`)
  }
  return (
    <section aria-labelledby="home-quick">
      <h2 id="home-quick" className="mb-3 text-[15px] font-semibold">{tr('Quick start')}</h2>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {GOALS.filter((g) => QUICK.includes(g.id)).map((g) => (
          <button key={g.id} style={modVars(g.mod)} onClick={() => (projects.length === 1 ? open(g, projects[0]) : setGoal(g))}
            className="flex items-center gap-2.5 rounded-xl border bg-card/60 p-2.5 text-left text-sm font-medium outline-none transition-colors hover:border-mod/60 hover:bg-card focus-visible:ring-2 focus-visible:ring-ring">
            <span className="mod-tint flex size-8 shrink-0 items-center justify-center rounded-lg"><g.icon className="size-4" /></span>{g.title}
          </button>
        ))}
      </div>
      <Dialog open={!!goal} onOpenChange={(o) => !o && setGoal(undefined)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader><DialogTitle>{tr('In which project?')}</DialogTitle></DialogHeader>
          <div className="max-h-[50vh] space-y-0.5 overflow-auto">
            {goal && projects.map((p) => (
              <button key={p.slug} onClick={() => open(goal, p)} className="flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-sm outline-none hover:bg-foreground/8 focus-visible:bg-foreground/8">
                <Initial name={p.name} /><span className="truncate">{p.name}</span>
              </button>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </section>
  )
}
