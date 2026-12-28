// Platform options: ComfyUI instances (status, start/stop/restart, VRAM, queue, logs, keep alive),
// Asset Forge server (address, paths, reload) and editor preferences stored in the browser.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Bone, Bot, Brain, Cloud, Copy, Cpu, ExternalLink, FileText, Keyboard, Loader2, Play, Plug, Power, RefreshCw, RotateCcw, Server, SlidersHorizontal, Square, Trash2, Zap,
} from 'lucide-react'
import { toast } from 'sonner'
import { api, ApiError, type ComfyInstance, type SystemInfo } from '../api'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'
import { ModelsTab } from './ModelsTab'
import { AITab } from './AITab'
import { CloudTab } from './CloudTab'
import { ToolsTab } from './ToolsTab'
import { AnimLibraryTab } from './AnimLibraryTab'
import { useConfirm } from '../components/ConfirmDialog'
import { PageBody, PageHeader } from '../components/PageHeader'
import { reducedTransparency, setReducedTransparency } from '../appearance'
import { ErrorState, LoadingState } from '../components/PageState'
import { LanguageSelect } from '@/core/components/LanguageSelect'
import { useGenerators } from '../generators'
import { tr } from '@/core/i18n'

const TABS = [
  { id: 'general', title: tr('General'), icon: <SlidersHorizontal className="size-4" /> },
  { id: 'comfy', title: tr('Generators'), icon: <Cpu className="size-4" /> },
  { id: 'ai', title: tr('AI assistant'), icon: <Bot className="size-4" /> },
  { id: 'models', title: tr('Models & LLMs'), icon: <Brain className="size-4" /> },
  { id: 'cloud', title: tr('Cloud 3D'), icon: <Cloud className="size-4" /> },
  { id: 'tools', title: tr('Connected tools'), icon: <Plug className="size-4" /> },
  { id: 'anim', title: tr('3D animations'), icon: <Bone className="size-4" /> },
  { id: 'server', title: tr('Server'), icon: <Server className="size-4" /> },
] as const
type TabId = (typeof TABS)[number]['id']

/** What runs in each instance (to know what stops along with it). */
const USED_BY: Record<string, string> = {
  desktop: tr('2D images (Z-Image), editing (Qwen Edit), video (Wan 2.2), upscale (SeedVR2), background removal'),
  '3d': tr('3D meshes with Hunyuan3D 2.1 (shape + texture)'),
  trellis: tr('3D meshes with TRELLIS.2 (sharp edges, small parts)'),
}

const gb = (b?: number) => (b ? `${(b / 1024 ** 3).toFixed(1)} GB` : '?')

export default function OptionsPage() {
  const [params, setParams] = useSearchParams()
  const tab = (TABS.find((t) => t.id === params.get('tab'))?.id ?? 'general') as TabId   // the old "editor" tab is part of General
  return (
    <PageBody>
      <PageHeader title={tr('Settings')} description={tr('Appearance, generators, models and accounts used by Asset Forge.')} />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[190px_minmax(0,1fr)]">
        <nav aria-label={tr('Settings')} className="flex gap-1 overflow-x-auto border-b pb-2 lg:sticky lg:top-0 lg:flex-col lg:self-start lg:border-b-0 lg:pb-0">
          {TABS.map((t) => (
            <button key={t.id} aria-current={t.id === tab ? 'page' : undefined} onClick={() => setParams({ tab: t.id }, { replace: true })}
              className={cn('flex h-9 shrink-0 items-center gap-2.5 rounded-lg px-2.5 text-left text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset [&_svg]:text-muted-foreground',
                t.id === tab ? 'bg-primary/12 font-medium [&_svg]:text-primary' : 'text-foreground/75 hover:bg-foreground/6 hover:text-foreground')}>
              {t.icon}{t.title}
            </button>
          ))}
        </nav>
        <div className="min-w-0">
          {tab === 'general' && <div className="space-y-4"><Appearance /><EditorTab /></div>}
          {tab === 'comfy' && <ComfyTab />}
          {tab === 'ai' && <AITab />}
          {tab === 'models' && <ModelsTab />}
          {tab === 'cloud' && <CloudTab />}
          {tab === 'tools' && <ToolsTab />}
          {tab === 'anim' && <AnimLibraryTab />}
          {tab === 'server' && <ServerTab />}
        </div>
      </div>
    </PageBody>
  )
}

function Appearance() {
  const [reduced, setReduced] = useState(reducedTransparency)
  return (
    <>
      <Section title={tr('Language')}><LanguageSelect /></Section>
      <Section title={tr('Appearance')}>
        <label className="flex items-center justify-between gap-4 text-sm">
          <span>{tr('Reduce transparency')}<span className="block text-xs text-muted-foreground">{tr('Solid panels, without blur. Easier to read and lighter for the graphics card.')}</span></span>
          <Switch checked={reduced} onCheckedChange={(v) => { setReducedTransparency(v); setReduced(v) }} />
        </label>
      </Section>
    </>
  )
}

// ---------------------------------------------------------------- ComfyUI

function stateOf(i: ComfyInstance): { label: string; tone: string } {
  if (!i.installed && !i.ready) return { label: tr('Not installed'), tone: 'bg-zinc-500/20 text-zinc-300' }
  if (i.ready) return { label: tr('Online'), tone: 'bg-emerald-500/20 text-emerald-300' }
  if (i.listening) return { label: tr('Loading…'), tone: 'bg-amber-500/20 text-amber-300' }
  if (i.starting) return { label: tr('Starting…'), tone: 'bg-amber-500/20 text-amber-300' }
  return { label: tr('Stopped'), tone: 'bg-red-500/20 text-red-300' }
}

function ComfyTab() {
  const { confirm: ask } = useConfirm()
  const qc = useQueryClient()
  const sys = useQuery({ queryKey: ['system'], queryFn: api.system, refetchInterval: 10_000 })
  const inst = useQuery({
    queryKey: ['comfy-instances'],
    queryFn: api.comfyInstances,
    refetchInterval: (q) => ((q.state.data ?? []).some((i) => i.starting && !i.ready) ? 2_000 : 8_000),
  })
  const [busy, setBusy] = useState<string | null>(null)
  const list = inst.data ?? []
  const { up, total } = useGenerators()
  const installed = list.filter((i) => i.installed)

  const act = async (i: ComfyInstance, action: 'start' | 'stop' | 'restart' | 'free' | 'interrupt') => {
    const verbs = { start: tr('Starting'), stop: tr('Stopping'), restart: tr('Restarting'), free: tr('Freeing VRAM of'), interrupt: tr('Cancelling the queue of') }
    if (action === 'stop' && !(await ask({ title: tr('Stop {title}?', { title: i.title }), description: <>{tr('The supervisor will not bring it back up until you start it.')}<br />{tr('Used by: {USED_BY}', { USED_BY: USED_BY[i.name] ?? '—' })}</>, confirmLabel: tr('Stop'), destructive: true }))) return
    if (action === 'restart' && !(await ask({ title: tr('Restart {title}?', { title: i.title }), description: tr('Takes from 30 s to a few minutes to come back.'), confirmLabel: tr('Restart') }))) return
    setBusy(`${i.name}:${action}`)
    const t = toast.loading(`${verbs[action]} ${i.title}…`)
    try {
      try {
        await api.comfyAction(i.name, action)
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 409 && (action === 'stop' || action === 'restart'))) throw e
        if (!(await ask({ title: tr('A generation is in progress'), description: tr('{message}. Interrupt and continue?', { message: e.message }), confirmLabel: tr('Interrupt and continue'), destructive: true }))) {
          toast.dismiss(t)
          return
        }
        await api.comfyAction(i.name, action, true)
      }
      const done = { start: tr('starting (follow the status and the log)'), stop: tr('stopped'), restart: tr('restarting'), free: tr('VRAM freed'), interrupt: tr('queue cancelled') }
      toast.success(`${i.title}: ${done[action]}`, { id: t })
    } catch (e) {
      toast.error(String(e instanceof Error ? e.message : e), { id: t })
    } finally {
      setBusy(null)
      qc.invalidateQueries({ queryKey: ['comfy-instances'] })
      qc.invalidateQueries({ queryKey: ['health'] })
    }
  }

  const startAll = async () => {
    for (const i of installed.filter((x) => !x.listening && !x.starting)) await act(i, 'start')
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border bg-card p-3 text-sm">
        <span className="font-medium">{inst.isLoading ? '…' : tr('Generators: {up} of {total} ready', { up, total })}</span>
        <SupervisorNote sys={sys.data} />
        <div className="ml-auto flex gap-1.5">
          <Button size="sm" variant="ghost" onClick={() => qc.invalidateQueries({ queryKey: ['comfy-instances'] })} title={tr('Refresh now')}>
            <RefreshCw className={cn(inst.isFetching && 'animate-spin')} />{' '}{tr('Refresh')}
          </Button>
          <Button size="sm" onClick={startAll} disabled={!!busy || !installed.some((x) => !x.listening && !x.starting)}>
            <Play />{' '}{tr('Start all')}
          </Button>
        </div>
      </div>
      {inst.error && <p className="text-sm text-destructive">{String(inst.error)}</p>}
      {list.map((i) => <InstanceCard key={i.name} i={i} busy={busy} act={act} />)}
      <p className="text-xs text-muted-foreground">
        {tr('Instances run in separate processes (their dependencies are incompatible with each other) and stay up if the Asset Forge server reloads. Pipelines use')}{' '}<code>{sys.data?.comfy_url ?? 'http://127.0.0.1:8188'}</code>{' '}{tr('for 2D and ports 8189/8190 for 3D.')}
      </p>
    </div>
  )
}

function SupervisorNote({ sys }: { sys?: SystemInfo }) {
  if (!sys) return null
  if (sys.comfy_supervisor)
    return (
      <span className="text-muted-foreground" title={`PID ${sys.comfy_supervisor.pid}`}>
        {tr('· Supervisor active: restarts the instances with')}{' '}<b>{tr('Keep alive')}</b>{' '}{tr('if they go down.')}
      </span>
    )
  return (
    <span className="text-amber-300/90">
      {tr('· No supervisor{supervised}: instances only start through the buttons here.', { supervised: sys.supervised ? tr(' (updated — restart Asset Forge from the shortcut to enable it)') : tr(' (server started without `forge up`)') })}
    </span>
  )
}

function InstanceCard({ i, busy, act }: {
  i: ComfyInstance
  busy: string | null
  act: (i: ComfyInstance, a: 'start' | 'stop' | 'restart' | 'free' | 'interrupt') => void
}) {
  const qc = useQueryClient()
  const [showLog, setShowLog] = useState(false)
  const st = stateOf(i)
  const dev = i.devices?.[0]
  const used = dev ? dev.vram_total - dev.vram_free : 0
  const working = (k: string) => busy === `${i.name}:${k}`
  const btn = (k: 'start' | 'stop' | 'restart' | 'free' | 'interrupt', icon: ReactNode, label: string, disabled: boolean, title: string) => (
    <Button size="sm" variant={k === 'start' ? 'default' : 'outline'} disabled={!!busy || disabled} onClick={() => act(i, k)} title={title}>
      {working(k) ? <Loader2 className="animate-spin" /> : icon} {label}
    </Button>
  )

  return (
    <div className="rounded-lg border bg-card">
      <div className="flex flex-wrap items-start gap-3 p-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="font-medium">{i.title}</span>
            <span className={cn('rounded-full px-2 py-0.5 text-xs font-medium', st.tone)}>{st.label}</span>
            <code className="text-xs text-muted-foreground">:{i.port}</code>
          </div>
          <p className="mt-0.5 text-xs text-muted-foreground">{USED_BY[i.name]}</p>
          {!i.installed && !i.ready && i.install_hint && (
            <p className="mt-2 text-xs">
              {tr('To install:')}{' '}
              {/^powershell /.test(i.install_hint) ? <code className="rounded bg-muted px-1">{i.install_hint}</code> : i.install_hint}
            </p>
          )}
        </div>
        {i.installed && (
          <label className="flex items-center gap-2 text-xs" title={tr('With the `forge up` supervisor: if the instance goes down, it comes back up on its own. Stopping turns this off.')}>
            <Switch
              size="sm"
              checked={i.autostart}
              onCheckedChange={async (v) => {
                await api.comfyAutostart(i.name, v)
                qc.invalidateQueries({ queryKey: ['comfy-instances'] })
              }}
            />
            {tr('Keep alive')}
          </label>
        )}
      </div>

      {i.ready && (
        <div className="grid gap-x-6 gap-y-2 border-t px-4 py-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
          <Info label={tr('ComfyUI')}>{i.system?.comfyui_version ?? '?'}</Info>
          <Info label={tr('PyTorch')}>{i.system?.pytorch_version ?? '?'}</Info>
          <Info label={tr('Queue')}>
            {i.queue ? tr('{running} running · {pending} waiting', { running: i.queue.running, pending: i.queue.pending }) : '?'}
          </Info>
          <Info label={tr('Process')}>{i.pid ? `PID ${i.pid}` : '?'}</Info>
          {dev && (
            <div className="sm:col-span-2">
              <div className="mb-1 flex justify-between text-muted-foreground">
                <span className="truncate" title={dev.name}>{dev.name.replace(/ : .*$/, '').replace(/^cuda:\d+ /, '')}</span>
                <span className="tabular-nums">{tr('VRAM {gb} / {gb2}', { gb: gb(used), gb2: gb(dev.vram_total) })}</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded bg-muted">
                <div className={cn('h-full', used / dev.vram_total > 0.85 ? 'bg-red-500' : 'bg-primary')} style={{ width: `${Math.round((used / dev.vram_total) * 100)}%` }} />
              </div>
            </div>
          )}
          {i.system?.ram_total && (
            <Info label={tr('System RAM')}>{gb(i.system.ram_total - (i.system.ram_free ?? 0))} / {gb(i.system.ram_total)}</Info>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-1.5 border-t px-4 py-2.5">
        {i.installed && !i.listening && btn('start', <Play />, tr('Start'), i.starting, tr('Starts the instance (the log shows the progress)'))}
        {i.listening && btn('stop', <Square />, tr('Stop'), false, tr('Ends the process; the supervisor will not bring it back up until you start it'))}
        {i.installed && btn('restart', <RotateCcw />, tr('Restart'), !i.listening && !i.starting, tr('Stops and starts again (e.g. after installing nodes or models)'))}
        {i.ready && btn('free', <Zap />, tr('Free VRAM'), false, tr('Unloads the models from the GPU (the next job loads them again)'))}
        {i.ready && btn('interrupt', <Trash2 />, tr('Cancel queue'), !i.queue?.running && !i.queue?.pending, tr('Interrupts the current generation and clears this instance\'s queue'))}
        <div className="ml-auto flex gap-1.5">
          {i.ready && (
            <a href={i.url} target="_blank" rel="noreferrer" className={buttonVariants({ size: 'sm', variant: 'ghost' })} title={tr('Opens this instance\'s ComfyUI interface')}>
              <ExternalLink />{' '}{tr('Open ComfyUI')}
            </a>
          )}
          <Button size="sm" variant={showLog ? 'secondary' : 'ghost'} onClick={() => setShowLog(!showLog)}>
            <FileText />{' '}{tr('Log')}
          </Button>
        </div>
      </div>
      {showLog && <LogView name={i.name} live={i.starting || (i.listening && !i.ready)} />}
    </div>
  )
}

function Info({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="text-muted-foreground">{label}</div>
      <div className="truncate tabular-nums">{children}</div>
    </div>
  )
}

function LogView({ name, live }: { name: string; live: boolean }) {
  const log = useQuery({ queryKey: ['comfy-log', name], queryFn: () => api.comfyLog(name, 400), refetchInterval: live ? 2_000 : 10_000 })
  const pre = useRef<HTMLPreElement>(null)
  useEffect(() => {
    const el = pre.current
    if (el) el.scrollTop = el.scrollHeight
  }, [log.data?.text])
  return (
    <div className="border-t">
      <div className="flex items-center gap-2 px-4 py-1.5 text-xs text-muted-foreground">
        <span className="truncate">{log.data?.path}</span>
        {log.data?.path && <CopyButton text={log.data.path} />}
      </div>
      <pre ref={pre} className="max-h-80 overflow-auto bg-black/40 px-4 py-2 font-mono text-[11px] leading-snug whitespace-pre-wrap">
        {log.isLoading ? tr('Loading…') : log.data?.text || tr('(empty log — the instance was not started from here or by the supervisor)')}
      </pre>
    </div>
  )
}

function CopyButton({ text }: { text: string }) {
  return (
    <button
      className="shrink-0 rounded p-0.5 hover:bg-muted hover:text-foreground"
      title={tr('Copy')}
      onClick={() => navigator.clipboard.writeText(text).then(() => toast.success(tr('Copied')), () => toast.error(tr('Could not copy')))}
    >
      <Copy className="size-3" />
    </button>
  )
}

// ---------------------------------------------------------------- server

function ServerTab() {
  const { confirm: ask } = useConfirm()
  const qc = useQueryClient()
  const sys = useQuery({ queryKey: ['system'], queryFn: api.system, refetchInterval: 10_000 })
  const [reloading, setReloading] = useState(false)
  const s = sys.data
  if (sys.isError) return <ErrorState error={sys.error} retry={() => sys.refetch()} />
  if (!s) return <LoadingState />

  const reload = async () => {
    const busy = s.active_jobs.length ? tr('\n\n{count} job(s) in progress; the server waits for them to finish.', { count: s.active_jobs.length }) : ''
    if (!(await ask({ title: tr('Reload the Asset Forge server?'), description: tr('Restarts with the current code; the ComfyUI instances stay up.{busy}', { busy }), confirmLabel: tr('Reload') }))) return
    setReloading(true)
    const t = toast.loading(tr('Reloading the server…'))
    try {
      const before = s.boot_id
      await api.reloadServer()
      for (let k = 0; k < 120; k++) {
        await new Promise((r) => setTimeout(r, 1000))
        try {
          if ((await api.system()).boot_id !== before) break
        } catch {
          /* still coming back */
        }
      }
      toast.success(tr('Server reloaded'), { id: t })
      qc.invalidateQueries()
    } catch (e) {
      toast.error(String(e instanceof Error ? e.message : e), { id: t })
    } finally {
      setReloading(false)
    }
  }

  const errors = Object.entries(s.modality_errors)
  return (
    <div className="space-y-4">
      <Section title={tr('Asset Forge server')}>
        <div className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
          <Info label={tr('Address')}>{tr('http://{host}:{port}', { host: s.host, port: s.port })}</Info>
          <Info label={tr('Up since')}>{s.started.replace('T', ' ')}</Info>
          <Info label={tr('Tools')}>{s.pipelines}</Info>
          <Info label={tr('Python')}>{s.python}</Info>
          <Info label={tr('System')}>{s.platform}</Info>
          <Info label={tr('Jobs in progress')}>{s.active_jobs.length ? s.active_jobs.join(', ') : tr('none')}</Info>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button size="sm" onClick={reload} disabled={reloading || !s.supervised} title={s.supervised ? tr('Restarts the server process (the ComfyUI instances stay up)') : tr('Server without a supervisor: restart it manually')}>
            {reloading ? <Loader2 className="animate-spin" /> : <Power />}{' '}{tr('Reload server')}
          </Button>
          {!s.supervised && <span className="text-xs text-muted-foreground">{tr('Running without a supervisor (')}<code>--no-supervise</code>{tr('): restart it from the terminal.')}</span>}
        </div>
      </Section>

      {errors.length > 0 && (
        <Section title={tr('Modalities with errors')}>
          <ul className="space-y-1 text-sm text-destructive">
            {errors.map(([k, v]) => <li key={k}><b>{k}</b>: {v}</li>)}
          </ul>
        </Section>
      )}

      <Section title={tr('Folders')}>
        <div className="space-y-1.5 text-sm">
          {Object.entries({ [tr('Projects')]: s.paths.projects, 'Creator Souls': s.paths.souls, [tr('Logs (server and ComfyUI)')]: s.paths.logs, [tr('Installation')]: s.paths.root, [tr('Web interface')]: s.paths.web }).map(([k, v]) => (
            <div key={k} className="flex items-center gap-2">
              <span className="w-48 shrink-0 text-muted-foreground">{k}</span>
              <code className="min-w-0 truncate text-xs" title={v ?? ''}>{v ?? '—'}</code>
              {v && <CopyButton text={v} />}
            </div>
          ))}
        </div>
      </Section>

      <Section title={tr('Configuration via environment variables')}>
        <p className="mb-2 text-xs text-muted-foreground">
          {tr('Set before starting Asset Forge (e.g. in the shortcut).')}{' '}<code>{tr('FORGE_PROJECTS_DIR')}</code>, <code>{tr('FORGE_COMFY_URL')}</code>, <code>{tr('FORGE_COMFY_URL_TRELLIS')}</code>,
          <code>{' '}{tr('FORGE_SOULS_DIR')}</code>, <code>{tr('FORGE_HOST')}</code>, <code>{tr('FORGE_PORT')}</code>.
        </p>
        <div className="space-y-1 font-mono text-xs">
          {Object.entries(s.env).map(([k, v]) => (
            <div key={k}><span className="text-muted-foreground">{k}=</span>{v}</div>
          ))}
          <div><span className="text-muted-foreground">{tr('2D ComfyUI URL:')}</span> {s.comfy_url}</div>
        </div>
      </Section>
    </div>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-2xl border bg-card/60 p-4">
      <h2 className="mb-3 text-[15px] font-semibold">{title}</h2>
      {children}
    </section>
  )
}

// ---------------------------------------------------------------- editor / browser

type ShortcutsMod = typeof import('@/modalities/2d/sprite/shortcuts')
type DialogMod = typeof import('@/modalities/2d/sprite/ShortcutsDialog')

function EditorTab() {
  const { confirm: ask } = useConfirm()
  const [mods, setMods] = useState<{ s: ShortcutsMod; d: DialogMod } | null>(null)
  const [open, setOpen] = useState(false)
  const [, bump] = useState(0)
  useEffect(() => {
    Promise.all([import('@/modalities/2d/sprite/shortcuts'), import('@/modalities/2d/sprite/ShortcutsDialog')]).then(([s, d]) => setMods({ s, d }))
  }, [])
  const local = (() => {
    try {
      return Object.keys(localStorage).filter((k) => /^(asset-forge|forge3d\.|forge\.)/.test(k))
    } catch {
      return []
    }
  })()
  const changed = mods ? Object.entries(mods.s.loadBindings()).filter(([id, k]) => JSON.stringify(k) !== JSON.stringify(mods.s.defaults()[id])).length : 0

  return (
    <div className="space-y-4">
      <Section title={tr('Sprite editor: keyboard shortcuts')}>
        <p className="mb-3 text-sm text-muted-foreground">
          {changed ? tr('{changed} action(s) with a non-default shortcut.', { changed }) : tr('Using the default shortcuts (as in Aseprite).')}
        </p>
        <div className="flex gap-2">
          <Button size="sm" onClick={() => setOpen(true)} disabled={!mods}><Keyboard />{' '}{tr('Configure shortcuts')}</Button>
          <Button size="sm" variant="ghost" disabled={!mods || !changed} onClick={() => { mods!.s.saveBindings(mods!.s.defaults()); bump((n) => n + 1); toast.success(tr('Shortcuts restored')) }}>
            <RotateCcw />{' '}{tr('Restore defaults')}
          </Button>
        </div>
        {open && mods && (
          <mods.d.ShortcutsDialog
            bindings={mods.s.loadBindings()}
            onChange={(b) => { mods.s.saveBindings(b); bump((n) => n + 1) }}
            onClose={() => setOpen(false)}
          />
        )}
      </Section>
      <Section title={tr('Preferences stored in this browser')}>
        <p className="mb-2 text-sm text-muted-foreground">
          {tr('Shortcuts, editor view and other local preferences ({count} {count2}). Does not affect projects or assets.', { count: local.length, count2: local.length === 1 ? 'item' : tr('items') })}
        </p>
        {local.length > 0 && (
          <div className="mb-3 flex flex-wrap gap-1">{local.map((k) => <Badge key={k} variant="secondary" className="font-mono text-xs">{k}</Badge>)}</div>
        )}
        <Button
          size="sm"
          variant="outline"
          disabled={!local.length}
          onClick={async () => {
            if (!(await ask({ title: tr('Delete local preferences?'), description: tr('Shortcuts, editor view and other preferences of this browser. Projects and assets are not affected.'), confirmLabel: tr('Delete'), destructive: true }))) return
            try {
              local.forEach((k) => localStorage.removeItem(k))
            } catch {
              /* no storage */
            }
            bump((n) => n + 1)
            toast.success(tr('Local preferences deleted'))
          }}
        >
          <Trash2 />{' '}{tr('Delete local preferences')}
        </Button>
      </Section>
    </div>
  )
}
