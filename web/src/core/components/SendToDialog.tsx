// "Send to": imports the asset into an Unreal project, opens it in Blender, or starts the loop with the rigging tools.
import { useMemo, useState, type ReactElement } from 'react'
import { Link, useNavigate } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleAlert, CircleCheck, ExternalLink, Loader2, Send, X } from 'lucide-react'
import { toast } from 'sonner'
import type { AssetVersion, JsonSchema, Project } from '../api'
import { bridge, optionsFor, type BridgeStatus, type HandTool, type SendTask } from '../bridge'
import { SchemaForm, type Values } from '../SchemaForm'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import { tr } from '@/core/i18n'

const message = (e: unknown) => String(e instanceof Error ? e.message : e)

export function SendToDialog({ asset, project, trigger }: { asset: AssetVersion; project: Project; trigger: ReactElement }) {
  const [open, setOpen] = useState(false)
  const [target, setTarget] = useState('unreal')
  const status = useQuery({ queryKey: ['bridge'], queryFn: bridge.status, enabled: open })
  const targets = [
    { id: 'unreal', title: 'Unreal Engine' },
    ...(asset.modality === '3d'
      ? [{ id: 'blender', title: 'Blender' }, ...(status.data?.tools ?? []).map((t) => ({ id: t.id, title: t.title }))]
      : []),
  ]
  const tool = status.data?.tools.find((t) => t.id === target)
  const close = () => setOpen(false)
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={trigger} />
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{tr('Send {name} to', { name: asset.name || asset.slug })}</DialogTitle>
          <DialogDescription>{asset.ref}</DialogDescription>
        </DialogHeader>
        <div className="flex flex-wrap gap-1.5">
          {targets.map((t) => (
            <button
              key={t.id}
              type="button"
              aria-pressed={target === t.id}
              onClick={() => setTarget(t.id)}
              className={cn('rounded-md border px-2.5 py-1 text-sm', target === t.id ? 'border-primary bg-primary/10' : 'hover:bg-muted')}
            >
              {t.title}
            </button>
          ))}
        </div>
        {status.error && <p role="alert" className="text-sm text-destructive">{message(status.error)}</p>}
        {status.isLoading && <p className="text-sm text-muted-foreground">{tr('Looking for the tools on this computer…')}</p>}
        {status.data && target === 'unreal' && <UnrealPanel asset={asset} project={project} status={status.data} />}
        {status.data && target === 'blender' && <BlenderPanel asset={asset} project={project} status={status.data} close={close} />}
        {status.data && tool && <ToolPanel key={tool.id} asset={asset} project={project} tool={tool} status={status.data} close={close} />}
      </DialogContent>
    </Dialog>
  )
}

function SettingsLink() {
  return <Link to="/options?tab=tools" className="underline underline-offset-2">{tr('Options › Connected tools')}</Link>
}

/** A send goes on when the window is closed: opening it again shows how it went. */
const lastSend = new Map<string, string>()

const working = (t?: SendTask) => !t || t.status === 'queued' || t.status === 'running'

function UnrealPanel({ asset, project, status }: { asset: AssetVersion; project: Project; status: BridgeStatus }) {
  const [path, setPath] = useState('')
  const [values, setValues] = useState<Values>({})
  const [taskId, setTaskId] = useState<string | null>(lastSend.get(`${project.slug}/${asset.ref}`) ?? null)
  const [busy, setBusy] = useState(false)
  const full = useQuery({ queryKey: ['bridge-unreal-options'], queryFn: bridge.unrealOptions })
  const schema = useMemo<JsonSchema | undefined>(() => {
    if (!full.data) return undefined
    const keep = optionsFor(asset)
    return { ...full.data, properties: Object.fromEntries(Object.entries(full.data.properties ?? {}).filter(([k]) => keep.includes(k))) }
  }, [full.data, asset])
  const task = useQuery({
    queryKey: ['bridge-task', taskId],
    queryFn: () => bridge.task(taskId!),
    enabled: !!taskId,
    refetchInterval: (q) => (working(q.state.data) ? 1000 : false),
  })
  const running = !!taskId && !task.error && working(task.data)
  const chosen = status.unreal.projects.find((p) => p.path === path)

  const send = async () => {
    setBusy(true)
    try {
      const { id } = await bridge.send(project.slug, [asset.ref], path, values)
      lastSend.set(`${project.slug}/${asset.ref}`, id)
      setTaskId(id)
    } catch (e) {
      toast.error(message(e))
    } finally {
      setBusy(false)
    }
  }

  if (!status.unreal.engines.length || !status.unreal.projects.length) {
    return (
      <p className="text-sm text-muted-foreground">
        {status.unreal.engines.length
          ? tr('No Unreal project can receive assets yet. Add one in')
          : tr('Unreal Engine 5 was not found. If it is installed, add its folder in')}{' '}
        <SettingsLink />.
      </p>
    )
  }
  return (
    <div className="grid gap-4">
      <label className="grid gap-1 text-sm">
        {tr('Unreal project')}
        <select value={path} onChange={(e) => setPath(e.target.value)} disabled={running} className="h-9 rounded-md border bg-background px-2 text-sm">
          <option value="">{tr('Choose the project…')}</option>
          {status.unreal.projects.map((p) => (
            <option key={p.path} value={p.path} disabled={p.missing || !p.engine_installed}>
              {p.name} · {p.engine ?? '?'}{p.missing ? ` (${tr('file not found')})` : p.open ? ` (${tr('open now')})` : ''}
            </option>
          ))}
        </select>
        <span className="text-xs text-muted-foreground">
          {chosen?.open && !chosen.live
            ? tr('This project is open in Unreal: close it first, or allow sending into the open editor in the options.')
            : tr('Everything goes to the Content/AssetForge folder. Sending again updates the same assets; nothing else in the project is touched.')}
        </span>
      </label>
      {schema && <SchemaForm schema={schema} value={values} onChange={setValues} />}
      <div className="flex gap-2">
        <Button onClick={send} disabled={!path || busy || running}>
          {running || busy ? <Loader2 className="animate-spin" /> : <Send />}{' '}{tr('Send')}
        </Button>
        {running && taskId && <Button variant="outline" onClick={() => void bridge.cancel(taskId)}><X />{' '}{tr('Cancel')}</Button>}
      </div>
      {task.data && <SendProgress task={task.data} />}
    </div>
  )
}

function SendProgress({ task }: { task: SendTask }) {
  return (
    <div className="space-y-2 rounded-md border p-3 text-sm" aria-live="polite">
      <p className={cn(task.status === 'error' && 'text-destructive')}>{task.message}</p>
      {task.result?.items.map((i) => (
        <div key={i.ref} className="space-y-1">
          <p className="flex items-center gap-1.5">
            {i.ok ? <CircleCheck className="size-4 text-emerald-500" /> : <CircleAlert className="size-4 text-destructive" />} {i.ref}
          </p>
          {i.error && <p className="text-xs text-destructive">{i.error}</p>}
          {i.warnings?.map((w) => <p key={w} className="text-xs text-amber-500">{w}</p>)}
          <ul className="max-h-40 overflow-y-auto font-mono text-xs text-muted-foreground">
            {i.assets.map((a) => <li key={a.path}>{a.path}</li>)}
          </ul>
        </div>
      ))}
      <details>
        <summary className="cursor-pointer text-xs text-muted-foreground">{tr('Log')}</summary>
        <pre className="max-h-48 overflow-auto text-xs whitespace-pre-wrap">{task.log.join('\n')}</pre>
      </details>
    </div>
  )
}

/** Runs the calls of a panel one at a time and goes to the version they create. */
function useActions(project: Project, close: () => void) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    try {
      await fn()
    } catch (e) {
      toast.error(message(e))
    } finally {
      setBusy(false)
    }
  }
  const saved = (r: { ref: string; slug: string }) => {
    void qc.invalidateQueries({ queryKey: ['assets', project.slug] })
    void qc.invalidateQueries({ queryKey: ['versions', project.slug, r.slug] })
    toast.success(tr('Saved as {ref}', { ref: r.ref }))
    close()
    nav(`/p/${project.slug}/a/${r.slug}`)
  }
  return { busy, run, saved }
}

function BlenderPanel({ asset, project, status, close }: { asset: AssetVersion; project: Project; status: BridgeStatus; close: () => void }) {
  const { busy, run, saved } = useActions(project, close)
  const back = useQuery({
    queryKey: ['bridge-returned', project.slug, asset.slug],
    queryFn: () => bridge.blenderReturned(project.slug, asset.slug),
    refetchInterval: 3000,
  })
  if (!status.blender) {
    return (
      <p className="text-sm text-muted-foreground">
        {tr('Blender was not found. It is free; if it is installed, choose its folder in')}{' '}<SettingsLink />.
      </p>
    )
  }
  const open = async () => {
    await bridge.openBlender(project.slug, asset.ref)
    toast.success(tr('Opening Blender…'))
  }
  return (
    <div className="grid gap-3 text-sm">
      <p className="text-muted-foreground">
        {tr('Opens this version in Blender {version}. When you finish, press N in Blender, open the Asset Forge tab and click “Send back”: it comes back here as a new version.', { version: status.blender.version })}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => void run(open)}><ExternalLink />{' '}{tr('Open in Blender')}</Button>
        <Button variant="outline" disabled={busy || !back.data?.length} onClick={() => void run(async () => saved(await bridge.bringBack(project.slug, asset.slug)))}>
          {tr('Bring back as a new version')}
        </Button>
      </div>
      {!!back.data?.length && (
        <p className="text-xs">{tr('Something came back from Blender at {time}.', { time: new Date(back.data[0].at * 1000).toLocaleTimeString() })}</p>
      )}
    </div>
  )
}

function ToolPanel({ asset, project, tool, status, close }: {
  asset: AssetVersion; project: Project; tool: HandTool; status: BridgeStatus; close: () => void
}) {
  const { busy, run, saved } = useActions(project, close)
  const [inPlace, setInPlace] = useState(false)
  const box = useQuery({ queryKey: ['bridge-inbox', project.slug], queryFn: () => bridge.inbox(project.slug), refetchInterval: 3000 })
  const sent = box.data?.open.find((h) => h.slug === asset.slug && h.tool === tool.id)
  const files = sent ? box.data!.files : []
  const handOff = async () => {
    await bridge.handOff(project.slug, asset.ref, tool.id)
    await box.refetch()
  }
  const dismiss = async (file: string) => {
    await bridge.dismiss(project.slug, file)
    await box.refetch()
  }
  return (
    <div className="grid gap-3 text-sm">
      <p className="text-muted-foreground">{tool.description}.</p>
      <ol className="list-decimal space-y-1 pl-5">{tool.steps.map((s) => <li key={s}>{s}</li>)}</ol>
      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={busy || !status.blender} onClick={() => void run(handOff)}>
          {busy ? <Loader2 className="animate-spin" /> : <ExternalLink />}{' '}
          {sent ? tr('Write the file again') : tr('Write the file and open {tool}', { tool: tool.title })}
        </Button>
        {!status.blender && <span className="text-xs text-muted-foreground">{tr('Writing FBX needs Blender (free).')}{' '}<SettingsLink /></span>}
        {tool.needs_app && !tool.app && (
          <span className="text-xs text-muted-foreground">{tr('{tool} was not found on this computer: its site opens instead.', { tool: tool.title })}</span>
        )}
      </div>
      {sent && (
        <div className="space-y-2 rounded-md border p-3">
          <p className="text-xs text-muted-foreground">{tr('File to use:')}{' '}<span className="font-mono break-all">{sent.file}</span></p>
          <p className="text-xs text-muted-foreground">{tr('Return folder:')}{' '}<span className="font-mono break-all">{sent.return}</span></p>
          {!status.watched.length && (
            <p className="text-xs text-muted-foreground">{tr('To find your downloads by itself, choose a folder to watch in')}{' '}<SettingsLink />.</p>
          )}
          {files.length === 0 && <p>{tr('Waiting for the file to come back…')}</p>}
          {files.length > 0 && (
            <label className="flex items-center gap-2 text-xs">
              <input type="checkbox" checked={inPlace} onChange={(e) => setInPlace(e.target.checked)} />
              {tr('Remove the travel of walks and runs (in place)')}
            </label>
          )}
          {files.map((f) => (
            <div key={f.file} className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate" title={f.file}>{f.name}</span>
              <Button size="sm" disabled={busy}
                onClick={() => void run(async () => saved(await bridge.attach(project.slug, f.file, asset.slug, inPlace ? { in_place: true } : {})))}>
                {tr('Attach')}
              </Button>
              <Button size="icon-sm" variant="ghost" disabled={busy} aria-label={tr('Ignore this file')} title={tr('Ignore this file')}
                onClick={() => void run(() => dismiss(f.file))}>
                <X />
              </Button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
