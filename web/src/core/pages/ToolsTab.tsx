// Options › Connected tools: Unreal installs and projects, Blender, and the folders watched for rigged files.
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Box, ExternalLink, FolderOpen, Gamepad2, PersonStanding, Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { bridge, type UnrealProject } from '../bridge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { ErrorState, LoadingState } from '../components/PageState'
import { tr } from '@/core/i18n'

type Run = (fn: () => Promise<unknown>, done?: string) => Promise<boolean>

export function ToolsTab() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['bridge'], queryFn: bridge.status })
  const [busy, setBusy] = useState(false)
  if (q.error) return <ErrorState error={q.error} retry={() => void q.refetch()} />
  if (!q.data) return <LoadingState label={tr('Looking for the tools on this computer…')} />
  const d = q.data
  const run: Run = async (fn, done) => {
    setBusy(true)
    try {
      await fn()
      await qc.invalidateQueries({ queryKey: ['bridge'] })
      if (done) toast.success(done)
      return true
    } catch (e) {
      toast.error(String(e instanceof Error ? e.message : e))
      return false
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-4">
      <section className="rounded-lg border bg-card p-4" aria-label="Unreal Engine">
        <h2 className="mb-1 flex flex-wrap items-center gap-2 text-sm font-medium">
          <Gamepad2 className="size-4" /> Unreal Engine
          {d.unreal.engines.map((e) => <Badge key={e.dir} variant="secondary" title={e.dir}>{e.full}</Badge>)}
          {!d.unreal.engines.length && <Badge variant="outline">{tr('not found')}</Badge>}
        </h2>
        <p className="max-w-prose text-xs text-muted-foreground">
          {tr('Projects that may receive assets. Nothing is written until you use “Send to” on an asset, and then only inside Content/AssetForge.')}
        </p>
        <ul className="mt-3 space-y-2">
          {d.unreal.projects.map((p) => <ProjectRow key={p.path} p={p} busy={busy} run={run} />)}
        </ul>
        <PathForm label={tr('Path of the .uproject file')} button={tr('Add project')} busy={busy} submit={(v) => run(() => bridge.addProject(v), tr('Project added'))} />
        <details className="mt-3" open={!d.unreal.engines.length}>
          <summary className="cursor-pointer text-xs text-muted-foreground">{tr('Unreal installed somewhere else?')}</summary>
          <PathForm label={tr('Folder of the engine (e.g. UE_5.9)')} button={tr('Add engine')} busy={busy} submit={(v) => run(() => bridge.addEngine(v))} />
        </details>
      </section>

      <section className="rounded-lg border bg-card p-4" aria-label="Blender">
        <h2 className="mb-1 flex flex-wrap items-center gap-2 text-sm font-medium">
          <Box className="size-4" /> Blender
          {d.blender ? <Badge variant="secondary">{d.blender.version}</Badge> : <Badge variant="outline">{tr('not found')}</Badge>}
          {d.blender && !d.blender.supported && <span className="text-xs text-destructive">{tr('too old: 4.2 or newer is needed')}</span>}
        </h2>
        <p className="max-w-prose text-xs text-muted-foreground">
          {tr('Free. Used to read and write FBX, and to edit an asset by hand and bring it back as a new version.')}{' '}
          <a href="https://www.blender.org/download/" target="_blank" rel="noreferrer" className="underline underline-offset-2">blender.org</a>
        </p>
        {d.blender && <p className="mt-2 font-mono text-xs break-all text-muted-foreground">{d.blender.path}</p>}
        <PathForm label={tr('Folder or program of another Blender (empty = find it)')} button={tr('Save')} busy={busy} allowEmpty
          submit={(v) => run(() => bridge.setBlender(v), tr('Saved'))} />
      </section>

      <section className="rounded-lg border bg-card p-4" aria-label={tr('Rigging and animation')}>
        <h2 className="mb-1 flex items-center gap-2 text-sm font-medium"><PersonStanding className="size-4" />{' '}{tr('Rigging and animation')}</h2>
        <p className="max-w-prose text-xs text-muted-foreground">
          {tr('These tools are used by hand: “Send to” writes the file they accept and attaches what comes back to the character.')}
        </p>
        <ul className="mt-3 space-y-1.5 text-sm">
          {d.tools.map((t) => (
            <li key={t.id} className="flex flex-wrap items-center gap-2">
              <a href={t.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline underline-offset-2">
                {t.title} <ExternalLink className="size-3" />
              </a>
              {t.app && <Badge variant="secondary">{tr('installed')}</Badge>}
              <span className="text-xs text-muted-foreground">{t.description}</span>
            </li>
          ))}
        </ul>
        <h3 className="mt-4 text-xs font-medium">{tr('Folders to watch')}</h3>
        <p className="max-w-prose text-xs text-muted-foreground">
          {tr('Optional. After you send a character to one of these tools, new FBX, BVH, DAE, GLB and BLEND files in these folders are offered in “Send to”.')}
        </p>
        <ul className="mt-2 space-y-1">
          {d.watched.map((f) => (
            <li key={f} className="flex items-center gap-2 text-xs">
              <FolderOpen className="size-4 text-muted-foreground" />
              <span className="min-w-0 flex-1 truncate font-mono">{f}</span>
              <Button size="icon-sm" variant="ghost" disabled={busy} aria-label={tr('Remove folder')} title={tr('Remove folder')}
                onClick={() => void run(() => bridge.setWatched(d.watched.filter((x) => x !== f)))}>
                <Trash2 />
              </Button>
            </li>
          ))}
        </ul>
        {d.suggested_folder && !d.watched.includes(d.suggested_folder) && (
          <Button size="sm" variant="outline" className="mt-2" disabled={busy}
            onClick={() => void run(() => bridge.setWatched([...d.watched, d.suggested_folder!]))}>
            <Plus />{' '}{tr('Watch the Downloads folder')}
          </Button>
        )}
        <PathForm label={tr('Path of the folder')} button={tr('Add folder')} busy={busy} submit={(v) => run(() => bridge.setWatched([...d.watched, v]))} />
      </section>
    </div>
  )
}

function PathForm({ label, button, busy, submit, allowEmpty }: {
  label: string; button: string; busy: boolean; submit: (v: string) => Promise<boolean>; allowEmpty?: boolean
}) {
  const [value, setValue] = useState('')
  return (
    <form className="mt-3 flex max-w-2xl items-center gap-2"
      onSubmit={(e) => { e.preventDefault(); void submit(value.trim()).then((ok) => ok && setValue('')) }}>
      <Input className="h-8" value={value} placeholder={label} aria-label={label} onChange={(e) => setValue(e.target.value)} />
      <Button size="sm" type="submit" disabled={busy || (!allowEmpty && !value.trim())}>{button}</Button>
    </form>
  )
}

function ProjectRow({ p, busy, run }: { p: UnrealProject; busy: boolean; run: Run }) {
  return (
    <li className="rounded-md border p-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">{p.name}</span>
        <Badge variant="outline">{p.engine ?? '?'}</Badge>
        {p.missing && <Badge variant="destructive">{tr('file not found')}</Badge>}
        {!p.missing && !p.engine_installed && <Badge variant="destructive">{tr('engine not installed')}</Badge>}
        {p.open && <Badge variant="secondary">{tr('open now')}</Badge>}
        <span className="flex-1" />
        <Button size="sm" variant="ghost" disabled={busy || p.missing || !p.engine_installed || p.open}
          onClick={() => void run(() => bridge.openProject(p.path), tr('Opening Unreal…'))}>
          <ExternalLink />{' '}{tr('Open')}
        </Button>
        <Button size="icon-sm" variant="ghost" disabled={busy} aria-label={tr('Remove from the list')} title={tr('Remove from the list')}
          onClick={() => void run(() => bridge.removeProject(p.path))}>
          <Trash2 />
        </Button>
      </div>
      <p className="mt-1 font-mono text-xs break-all text-muted-foreground">{p.path}</p>
      <div className="mt-2 flex items-start gap-2 text-xs">
        <Switch checked={!!p.live} disabled={busy} aria-label={tr('Send into the open editor')} onCheckedChange={(v) => void run(() => bridge.setLive(p.path, v))} />
        <div className="text-muted-foreground">
          <span className="text-foreground">{tr('Send into the open editor')}</span>{' '}
          {tr('Off: the project must be closed to receive assets. On: it also needs, in Unreal, Project Settings › Plugins › Python › Enable Remote Execution, which lets programs on this computer run Python in the editor.')}
          {p.live && !p.remote_execution && <span className="block text-amber-500">{tr('Remote execution is still off in this project.')}</span>}
        </div>
      </div>
    </li>
  )
}
