// Global navigation: sidebar (full or icon rail), project switcher and the top bar of narrow screens.
import { useEffect, useState, type ComponentType, type ReactNode } from 'react'
import { Link, NavLink, useLocation, useMatch, useNavigate, useSearchParams } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import {
  Activity, Bot, Check, ChevronsUpDown, FolderOpen, Home, Images, Library, Loader2, Menu as MenuIcon, PackageCheck, Palette, PanelLeftClose, PanelLeftOpen, Plus, Search, Settings, Sparkles, WandSparkles,
} from 'lucide-react'
import { api, type Project } from '../api'
import { pipelineTitle } from '../i18n/pipelines'
import { allRoutes } from '../registry'
import { byRecent, isKit, rememberProject } from '../recents'
import { CreateProjectDialog } from './CreateProjectDialog'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Progress } from '@/components/ui/progress'
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { cn } from '@/lib/utils'
import { tr } from '@/core/i18n'

type Entry = { to: string; title: string; icon: ComponentType<{ className?: string }>; match?: (path: string) => boolean }

/** Things that are shared by every project. A new page of this kind only needs a line here. */
const EXPLORE: Entry[] = [
  { to: '/library', title: tr('Library'), icon: Library },
  { to: '/souls', title: tr('Creator Souls'), icon: Sparkles },
]

/** The library comes as a modality: its entry only shows up when that page exists. */
const available = (e: Entry) => e.to !== '/library' || allRoutes().some((r) => r.path === '/library')

const projectEntries = (slug: string): Entry[] => {
  const at = (...tabs: string[]) => (path: string) => tabs.some((t) => path === `/p/${slug}/${t}` || path.startsWith(`/p/${slug}/${t}/`))
  return [
    { to: `/p/${slug}`, title: tr('Assets'), icon: Images, match: (path) => path === `/p/${slug}` || at('assets', 'a')(path) },
    { to: `/p/${slug}/create`, title: tr('Create'), icon: WandSparkles, match: at('create', 'generate', 'refine', 'gerar', 'refinar', 'map', 'pixel') },
    { to: `/p/${slug}/chat`, title: tr('Assistant'), icon: Bot },
    { to: `/p/${slug}/style`, title: tr('Style'), icon: Palette, match: at('style', 'estilo') },
  ]
}

const NAV_KEY = 'forge.nav'
const EDITOR_TABS = ['map-edit', 'sprite', 'pixel-edit']

/** Full-screen editors get the icon rail so the canvas has the width; the user's own choice wins while there. */
function useRail(): [boolean, () => void] {
  const loc = useLocation()
  const [search] = useSearchParams()
  const editor = /\/map\/(new|edit)/.test(loc.pathname) || EDITOR_TABS.includes(search.get('tab') ?? '')
  const [rail, setRail] = useState(() => localStorage.getItem(NAV_KEY) === 'rail')
  const [open, setOpen] = useState(false)   // expanded by hand inside an editor
  useEffect(() => setOpen(false), [editor])
  return [editor ? !open : rail, () => {
    if (editor) return setOpen(!open)
    localStorage.setItem(NAV_KEY, rail ? 'full' : 'rail')
    setRail(!rail)
  }]
}

export function Sidebar() {
  const [rail, toggle] = useRail()
  return (
    <aside className={cn('glass hidden shrink-0 flex-col border-r md:flex', rail ? 'w-15' : 'w-58')} aria-label={tr('Main navigation')}>
      <div className={cn('flex items-center gap-2 pt-3 pb-2', rail ? 'flex-col px-2' : 'pr-2 pl-3')}>
        <Link to="/" className="flex min-w-0 flex-1 items-center gap-2.5 rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring" title={tr('Home')}>
          <img src="/icon-512.png" alt="" className="size-8 rounded-lg" />
          {!rail && <span className="truncate text-[15px] font-semibold tracking-tight">{tr('Asset Forge')}</span>}
        </Link>
        <Button size="icon-sm" variant="ghost" className="text-muted-foreground" onClick={toggle}
          title={rail ? tr('Expand the menu') : tr('Collapse the menu')} aria-label={rail ? tr('Expand the menu') : tr('Collapse the menu')}>
          {rail ? <PanelLeftOpen /> : <PanelLeftClose />}
        </Button>
      </div>
      <NavBody rail={rail} />
    </aside>
  )
}

/** Compact bar for narrow screens: the same navigation, in a sheet. */
export function MobileBar() {
  const [open, setOpen] = useState(false)
  const loc = useLocation()
  useEffect(() => setOpen(false), [loc.pathname])
  return (
    <div className="glass flex items-center gap-2 border-b px-2 py-2 md:hidden">
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetTrigger render={<Button size="icon" variant="ghost" aria-label={tr('Open the menu')} title={tr('Open the menu')} />}><MenuIcon /></SheetTrigger>
        <SheetContent side="left" className="w-72 gap-0">
          <SheetTitle className="flex items-center gap-2.5 px-3 pt-3 pb-2 text-[15px] font-semibold"><img src="/icon-512.png" alt="" className="size-8 rounded-lg" />{tr('Asset Forge')}</SheetTitle>
          <NavBody rail={false} />
        </SheetContent>
      </Sheet>
      <div className="min-w-0 flex-1"><ProjectSwitcher /></div>
      <RunningJob compact />
    </div>
  )
}

function NavBody({ rail }: { rail: boolean }) {
  const project = useMatch('/p/:project/*')?.params.project
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.jobs() })
  const workflows = useQuery({ queryKey: ['workflows'], queryFn: api.workflows, refetchInterval: 10_000 })
  const active = (jobs.data ?? []).filter((j) => j.status === 'running' || j.status === 'queued').length
    || (workflows.data?.items ?? []).filter((w) => w.status === 'running' || w.status === 'pending').length
  useEffect(() => { if (project) rememberProject(project) }, [project])

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="px-2 pb-2"><ProjectSwitcher rail={rail} /></div>
      <nav className="min-h-0 flex-1 space-y-4 overflow-auto px-2 py-1" aria-label={tr('Sections')}>
        {project ? (
          <Group title={tr('Project')} rail={rail}>{projectEntries(project).map((e) => <Item key={e.to} {...e} rail={rail} />)}</Group>
        ) : (
          <Group rail={rail}><Item to="/" title={tr('Home')} icon={Home} match={(p) => p === '/'} rail={rail} /></Group>
        )}
        <Group title={tr('Explore')} rail={rail}>{EXPLORE.filter(available).map((e) => <Item key={e.to} {...e} rail={rail} />)}</Group>
      </nav>
      <div className="border-t px-2 py-2">
        <Group title={tr('System')} rail={rail}>
          <Item to={project ? `/jobs?project=${encodeURIComponent(project)}` : '/jobs'} title={tr('Activity')} icon={Activity} rail={rail}
            match={(p) => p === '/jobs' || p === '/workflows' || (!!project && p === `/p/${project}/jobs`)}
            badge={active > 0 ? <span className="ml-auto rounded-full bg-primary/15 px-1.5 text-xs font-medium text-primary tabular-nums">{active}</span> : undefined} />
          {!rail && <RunningJob />}
          <Item to="/setup" title={tr('Models & setup')} icon={PackageCheck} rail={rail} />
          <Item to="/options" title={tr('Settings')} icon={Settings} rail={rail} />
        </Group>
        <Generators rail={rail} />
      </div>
    </div>
  )
}

function Group({ title, rail, children }: { title?: string; rail: boolean; children: ReactNode }) {
  return (
    <div className="space-y-0.5">
      {title && !rail && <div className="px-2 pb-1 text-xs font-medium text-muted-foreground">{title}</div>}
      {children}
    </div>
  )
}

function Item({ to, title, icon: Icon, match, rail, badge }: Entry & { rail: boolean; badge?: ReactNode }) {
  const path = useLocation().pathname
  const on = match ? match(path) : path === to || path.startsWith(`${to}/`)
  return (
    <Link to={to} aria-current={on ? 'page' : undefined} title={rail ? title : undefined} aria-label={rail ? title : undefined}
      className={cn('relative flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-sm transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring',
        rail && 'justify-center px-0',
        on ? 'bg-primary/12 font-medium text-foreground' : 'text-foreground/75 hover:bg-foreground/6 hover:text-foreground')}>
      <Icon className={cn('size-4.5 shrink-0', on ? 'text-primary' : 'text-muted-foreground')} />
      {!rail && <span className="truncate">{title}</span>}
      {rail && badge ? <span className="absolute top-1.5 right-2 size-2 rounded-full bg-primary" /> : badge}
    </Link>
  )
}

function RunningJob({ compact }: { compact?: boolean }) {
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.jobs() })
  const running = (jobs.data ?? []).find((j) => j.status === 'running')
  if (!running) return null
  const title = pipelineTitle(running.request.pipeline)
  if (compact) return <Link to="/jobs" className="p-2 text-primary" title={title} aria-label={tr('In progress: {title}', { title })}><Loader2 className="size-4.5 animate-spin" /></Link>
  return (
    <Link to="/jobs" className="block rounded-lg px-2.5 pt-0.5 pb-2 text-xs text-muted-foreground hover:text-foreground" title={title}>
      <span className="mb-1 flex items-center gap-1.5"><Loader2 className="size-3 shrink-0 animate-spin text-primary" /><span className="truncate">{title}{running.message ? ` · ${running.message}` : ''}</span></span>
      <Progress value={running.progress * 100} className="h-1" />
    </Link>
  )
}

/** One line about the generation servers; details and controls are in Settings. */
function Generators({ rail }: { rail: boolean }) {
  const comfy = useQuery({ queryKey: ['comfy-instances'], queryFn: api.comfyInstances, refetchInterval: 20_000 })
  const installed = (comfy.data ?? []).filter((i) => i.installed || i.ready)
  const up = installed.filter((i) => i.ready).length
  const tone = !comfy.data ? 'bg-muted-foreground' : up > 0 && up === installed.length ? 'bg-success' : up > 0 ? 'bg-warning' : 'bg-destructive'
  const text = comfy.data ? tr('Generators: {up} of {total} ready', { up, total: installed.length }) : tr('Generators: checking…')
  const detail = (comfy.data ?? []).map((i) => `${i.title}: ${i.ready ? tr('ready') : i.installed ? tr('stopped') : tr('not installed')}`).join('\n')
  return (
    <NavLink to="/options?tab=comfy" title={rail ? `${text}\n${detail}` : detail} aria-label={text}
      className={cn('mt-1 flex h-7 items-center gap-2.5 rounded-lg px-2.5 text-xs text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring', rail && 'justify-center')}>
      <span className={cn('mx-1 size-2 shrink-0 rounded-full', tone)} />{!rail && <span className="truncate">{text}</span>}
    </NavLink>
  )
}

/** Name of the open project; opens the list with search, recent ones first and the model kits apart. */
function ProjectSwitcher({ rail = false }: { rail?: boolean }) {
  const slug = useMatch('/p/:project/*')?.params.project
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const nav = useNavigate()
  const current = projects.data?.find((p) => p.slug === slug)
  const found = byRecent((projects.data ?? []).filter((p) => `${p.name} ${p.slug}`.toLowerCase().includes(q.trim().toLowerCase())))
  const own = found.filter((p) => !isKit(p))
  const kits = found.filter(isKit)
  const go = (p: Project) => {
    setOpen(false)
    nav(`/p/${p.slug}`)
  }
  const label = current?.name ?? slug ?? tr('Choose a project')
  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); setQ('') }}>
      <DialogTrigger render={
        <button aria-label={tr('Project: {name}. Switch project', { name: label })} title={rail ? label : tr('Switch project')}
          className={cn('flex h-10 w-full items-center gap-2.5 rounded-xl border bg-foreground/4 px-2 text-left text-sm transition-colors outline-none hover:bg-foreground/8 focus-visible:ring-2 focus-visible:ring-ring', rail && 'justify-center px-0')} />
      }>
        {slug ? <Initial name={label} /> : <FolderOpen className="size-4.5 shrink-0 text-muted-foreground" />}
        {!rail && <><span className="min-w-0 flex-1 truncate font-medium">{label}</span><ChevronsUpDown className="size-4 shrink-0 text-muted-foreground" /></>}
      </DialogTrigger>
      <DialogContent className="gap-0 p-0 sm:max-w-md" showCloseButton={false}>
        <DialogTitle className="sr-only">{tr('Switch project')}</DialogTitle>
        <DialogDescription className="sr-only">{tr('Search and open one of your projects.')}</DialogDescription>
        <form className="relative border-b p-2" onSubmit={(e) => { e.preventDefault(); const p = own[0] ?? kits[0]; if (p) go(p) }}>
          <Search className="absolute top-4.5 left-4.5 size-4 text-muted-foreground" aria-hidden />
          <Input autoFocus className="h-9 border-0 bg-transparent! pl-9 focus-visible:ring-0" placeholder={tr('Search projects…')} aria-label={tr('Search projects')} value={q} onChange={(e) => setQ(e.target.value)} />
        </form>
        <div className="max-h-[50vh] overflow-auto p-2">
          {[{ title: '', list: own }, { title: tr('Model kits'), list: kits }].map(({ title, list }) => list.length > 0 && (
            <div key={title || 'own'} className="space-y-0.5 pb-2">
              {title && <div className="px-2 pt-2 pb-1 text-xs font-medium text-muted-foreground">{title}</div>}
              {list.map((p) => (
                <button key={p.slug} onClick={() => go(p)} className="flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-sm outline-none hover:bg-foreground/8 focus-visible:bg-foreground/8">
                  <Initial name={p.name} /><span className="min-w-0 flex-1 truncate">{p.name}</span>{p.slug === slug && <Check className="size-4 text-primary" />}
                </button>
              ))}
            </div>
          ))}
          {projects.data && found.length === 0 && <p className="p-4 text-center text-sm text-muted-foreground">{tr('No project with this name.')}</p>}
        </div>
        <div className="flex items-center justify-between border-t p-2">
          <Button variant="ghost" size="sm" nativeButton={false} render={<Link to="/" onClick={() => setOpen(false)} />}><Home />{' '}{tr('All projects')}</Button>
          <CreateProjectDialog trigger={<Button size="sm"><Plus />{' '}{tr('New project')}</Button>} />
        </div>
      </DialogContent>
    </Dialog>
  )
}

const HUES = [300, 258, 218, 170, 135, 85, 25, 340]
/** Small colored tile with the first letter; the color is stable for the same name. */
export function Initial({ name, className }: { name: string; className?: string }) {
  const hue = HUES[[...name].reduce((n, c) => (n * 31 + c.charCodeAt(0)) >>> 0, 7) % HUES.length]
  return (
    <span aria-hidden className={cn('flex size-6 shrink-0 items-center justify-center rounded-md text-xs font-semibold', className)}
      style={{ background: `oklch(0.76 0.13 ${hue} / 18%)`, color: `oklch(var(--initial-l, 0.8) 0.12 ${hue})` }}>
      {name.trim().charAt(0).toUpperCase() || '?'}
    </span>
  )
}
