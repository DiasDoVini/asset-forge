// Setup and preparation: everything Asset Forge needs (tools, accounts, ComfyUI, models per feature, LLMs),
// with the state of each item, background download/installation and a "set up the essentials" action.
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, ExternalLink, FolderOpen, KeyRound, PackageCheck, RefreshCw, Sparkles } from 'lucide-react'
import { toast } from 'sonner'
import { api, type SetupItem, type SetupOverview } from '../api'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { fmtBytes, TaskProgress, useSetupTasks } from '../components/SetupTasks'
import { useConfirm } from '../components/ConfirmDialog'
import { PageBody, PageHeader } from '../components/PageHeader'
import { ErrorState } from '../components/PageState'
import { tr } from '@/core/i18n'

/** What each item is for: the server sends it in English, with tool ids. */
const USED_IN: Record<string, string> = {
  '2D, video, audio': tr('images, video and audio'), '2d.animate, video with end frame, regen_segment': tr('sprite animation and videos with a last frame'),
  '2d.edit, image2d, frame-by-frame animation, 3d.ai_edit': tr('editing images and models with AI'), '2d.enhance, 2d.remove_bg, remove_bg in all pipelines': tr('enlarging images and removing the background'),
  '2d.remove_bg with model=lucida': tr('removing the background with the Lucida model'), '2d.text2d / text2pixel with engine=qwen-image-2.1': tr('images and pixel art with Qwen Image 2.1'),
  '2d.text2d, pixel art, Souls, VFX textures, text→3D': tr('images, pixel art, Souls, effect textures and 3D from text'), '3D from multiple views': tr('3D from several views'), '3D with TRELLIS.2': tr('3D models with TRELLIS.2'),
  '3D: image→mesh, AI texturing': tr('3D models from images and AI textures'), '3d.image_to_3d, text_to_3d, ai_edit': tr('3D models from images and text'), '3d.texture_ai': tr('AI textures for 3D models'),
  'Souls with LoRA, 2d.checkpoint': tr('Souls with LoRA and your own checkpoints'), 'TRELLIS.2 weights': tr('downloading the TRELLIS.2 models'), 'advanced generation, AI VFX, 3d.animate': tr('guided generation, effects and animations with AI'),
  'audio.sfx (high quality)': tr('high quality sound effects'), 'audio.sfx, audio.music, audio.variation': tr('sound effects and music'), 'engine=qwen-image-2.1-full': tr('images with the full Qwen Image 2.1'),
  'install the 3D instances': tr('installing the 3D generators'), 'map editor, starting models': tr('models of the map editor'), 'prompt assistant': tr('prompt assistant'), 'prompt assistant (+18)': tr('prompt assistant (18+)'),
  'prompt assistant (✨), 18+ projects': tr('prompt assistant and 18+ projects'), 'video, export animation as video': tr('video and exporting animations as video'), 'video.generate/animate/extend': tr('creating, animating and extending videos'),
}
/** The server sends these labels in English. */
const INSTALL: Record<string, string> = { Install: tr('Install'), Download: tr('Download'), 'Download and convert': tr('Download and convert'), 'Connect models folder': tr('Connect models folder') }

const STATE: Record<SetupItem['state'], { label: string; tone: string; icon: ReactNode }> = {
  ok: { label: tr('Ready'), tone: 'text-emerald-300', icon: <CheckCircle2 className="size-4 text-emerald-500" /> },
  partial: { label: tr('Incomplete'), tone: 'text-amber-300', icon: <AlertTriangle className="size-4 text-amber-500" /> },
  missing: { label: tr('Missing'), tone: 'text-muted-foreground', icon: <CircleDashed className="size-4 text-muted-foreground" /> },
  manual: { label: '—', tone: 'text-muted-foreground', icon: <CircleDashed className="size-4 text-muted-foreground" /> },
}

// Checking takes several seconds: the last answer stays on screen meanwhile.
const LAST = 'forge.setup-last'
function lastSetup(): SetupOverview | undefined {
  try {
    const d = JSON.parse(localStorage.getItem(LAST) ?? 'null') as SetupOverview | null
    return d?.items && d.groups ? { ...d, items: d.items.map((i) => ({ ...i, task: null })) } : undefined
  } catch {
    return undefined
  }
}
function saveLast(d: SetupOverview) {
  try {
    localStorage.setItem(LAST, JSON.stringify(d))
  } catch { /* no space or private mode: only the shortcut is lost */ }
}

export default function SetupPage() {
  const { confirm: ask } = useConfirm()
  const qc = useQueryClient()
  const tasks = useSetupTasks()
  const running = (tasks.data ?? []).some((t) => t.status === 'running' || t.status === 'queued')
  const setup = useQuery({ queryKey: ['setup'], queryFn: api.setup, refetchInterval: running ? 3_000 : 30_000, placeholderData: lastSetup })
  const d = setup.data
  useEffect(() => { if (d && !setup.isPlaceholderData) saveLast(d) }, [d, setup.isPlaceholderData])

  const install = async (it: SetupItem) => {
    const blocked = it.depends.map((id) => d?.items.find((x) => x.id === id)).filter((x) => x && x.state !== 'ok' && x.id !== 'huggingface')
    if (blocked.length && !(await ask({ title: tr('{title} depends on other items', { title: it.title }), description: tr('Not ready yet: {blocked}. Continue anyway?', { blocked: blocked.map((x) => x!.title).join(', ') }), confirmLabel: tr('Continue') }))) return
    if (it.install_label === 'Install' && it.group === 'tools' && !(await ask({ title: tr('Install {title} with winget?', { title: it.title }), description: tr('The installer accepts the package license on your behalf.'), confirmLabel: tr('Install') }))) return
    try {
      await api.setupInstall(it.id)
      toast.success(tr('{title}: started', { title: it.title }))
    } catch (e) {
      toast.error(`${it.title}: ${e instanceof Error ? e.message : e}`)
    }
    qc.invalidateQueries({ queryKey: ['setup'] })
    qc.invalidateQueries({ queryKey: ['setup-tasks'] })
  }

  const essentials = useMemo(() => (d?.items ?? []).filter((i) => i.required && i.state !== 'ok' && i.can_install && !i.task), [d])
  const essentialBytes = essentials.reduce((s, i) => s + Math.max(0, i.size - (i.have ?? 0)), 0)
  const prepareAll = async () => {
    if (!(await ask({ title: tr('Set up {count} essential item(s)?', { count: essentials.length }), description: <>{tr('About {fmtBytes} to download/install:', { fmtBytes: fmtBytes(essentialBytes) })}<ul className="mt-2 list-disc pl-5">{essentials.map((i) => <li key={i.id}>{i.title}</li>)}</ul></>, confirmLabel: tr('Set up') }))) return
    for (const it of essentials) {
      try {
        await api.setupInstall(it.id)
      } catch (e) {
        toast.error(`${it.title}: ${e instanceof Error ? e.message : e}`)
      }
    }
    qc.invalidateQueries({ queryKey: ['setup'] })
    qc.invalidateQueries({ queryKey: ['setup-tasks'] })
  }

  const total = d?.items.length ?? 0
  const ready = d?.items.filter((i) => i.state === 'ok').length ?? 0
  const reqMissing = d?.items.filter((i) => i.required && i.state !== 'ok') ?? []

  return (
    <PageBody>
        <PageHeader
          title={tr('Models & setup')}
          description={tr('Everything Asset Forge uses to work, showing what is already ready on this machine.')}
          actions={
            <Button variant="ghost" size="sm" onClick={() => { qc.invalidateQueries({ queryKey: ['setup'] }); qc.invalidateQueries({ queryKey: ['setup-tasks'] }) }}>
              <RefreshCw className={cn(setup.isFetching && 'animate-spin')} />{' '}{tr('Check again')}
            </Button>
          }
        />
        {setup.isError && <ErrorState error={setup.error} retry={() => setup.refetch()} />}
        {!d && !setup.isError && (
          <div role="status">
            <p className="mb-4 text-sm text-muted-foreground">{tr('Checking what is installed…')}</p>
            <div className="mb-6 h-20 animate-pulse rounded-2xl bg-foreground/5" />
            <div className="divide-y overflow-hidden rounded-2xl border">{[0, 1, 2, 3, 4, 5].map((i) => <div key={i} className="flex h-16 items-center gap-3 px-4"><div className="size-4 rounded-full bg-foreground/8" /><div className="h-3 w-1/3 animate-pulse rounded bg-foreground/8" /></div>)}</div>
          </div>
        )}
        {setup.isPlaceholderData && <p role="status" className="mb-3 flex items-center gap-2 text-sm text-muted-foreground"><RefreshCw className="size-3.5 animate-spin" />{tr('Showing the last check; checking again…')}</p>}
        {d && (
          <>
            <div className="mb-5 grid gap-3 rounded-2xl border bg-card/60 p-4 md:grid-cols-[1fr_auto]">
              <div className="space-y-1 text-sm">
                <div className="flex items-center gap-2">
                  {reqMissing.length ? <AlertTriangle className="size-4 text-amber-500" /> : <PackageCheck className="size-4 text-emerald-500" />}
                  <span className="font-medium">
                    {tr('{value} · {ready} of {total} items ready', { value: reqMissing.length ? tr('{count} essential item(s) missing', { count: reqMissing.length }) : tr('The essentials are ready'), ready, total })}
                  </span>
                </div>
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <FolderOpen className="size-3.5" />{' '}{tr('Models in')}{' '}<code className="wrap-anywhere">{d.models_dir}</code>
                  {!d.models_dir_exists && <span className="text-amber-300">{tr('(doesn\'t exist yet; it will be created)')}</span>}
                  {d.disk_free !== null && <span>{tr('· {fmtBytes} free', { fmtBytes: fmtBytes(d.disk_free) })}</span>}
                </div>
                {!d.winget && <p className="text-xs text-amber-300">{tr('winget not found: the tools need to be installed from the links.')}</p>}
              </div>
              <div className="flex items-center">
                <Button onClick={prepareAll} disabled={!essentials.length} title={tr('Installs/downloads everything marked as essential that is missing')}>
                  <Sparkles />{' '}{tr('Set up the essentials{value}', { value: essentials.length ? ` (~${fmtBytes(essentialBytes)})` : '' })}
                </Button>
              </div>
            </div>

            {(tasks.data ?? []).length > 0 && (
              <section className="mb-5 space-y-1.5">
                <div className="flex items-center gap-2">
                  <h2 className="text-sm font-medium">{tr('Tasks')}</h2>
                  <Button size="xs" variant="ghost" className="ml-auto" onClick={async () => { await api.setupClear(); qc.invalidateQueries({ queryKey: ['setup-tasks'] }) }}>
                    {tr('Clear done')}
                  </Button>
                </div>
                {tasks.data!.slice(0, 8).map((t) => <TaskProgress key={t.id} task={t} />)}
              </section>
            )}

            {d.groups.map((g) => (
              <section key={g.id} className="mb-6">
                <h2 className="text-base font-medium">{g.title}</h2>
                <p className="mb-2 text-xs text-muted-foreground">{g.description}{g.id === 'llm' && <>{' '}{tr('· choose the active model in')}{' '}<Link className="underline" to="/options?tab=models">{tr('Settings > Models')}</Link></>}</p>
                <div className="divide-y rounded-2xl border bg-card/60">
                  {d.items.filter((i) => i.group === g.id).map((it) => <ItemRow key={it.id} it={it} d={d} onInstall={install} tasks={tasks.data} />)}
                </div>
              </section>
            ))}
          </>
        )}
    </PageBody>
  )
}

const LICENSE: Record<string, { label: () => string; tone: string }> = {
  open: { label: () => tr('commercial use OK'), tone: 'text-emerald-300' },
  restricted: { label: () => tr('commercial use with conditions'), tone: 'text-amber-300' },
  noncommercial: { label: () => tr('no commercial use'), tone: 'text-red-300' },
}

function ItemRow({ it, d, onInstall, tasks }: { it: SetupItem; d: SetupOverview; onInstall: (i: SetupItem) => void; tasks: ReturnType<typeof useSetupTasks>['data'] }) {
  const [open, setOpen] = useState(false)
  const st = STATE[it.state]
  const task = (tasks ?? []).find((t) => t.item === it.id && (t.status === 'running' || t.status === 'queued'))
  const last = (tasks ?? []).find((t) => t.item === it.id)
  const remaining = Math.max(0, it.size - (it.have ?? 0))
  const deps = it.depends.map((id) => d.items.find((x) => x.id === id)).filter((x) => x && x.state !== 'ok')
  const isPath = /^([a-z]:)?[\\/]/i.test(it.detail ?? '')
  const expandable = !!it.files?.length || !!it.manual || !!it.license_note || it.id === 'huggingface' || isPath
  return (
    <div className="px-4 py-3">
      <div className="flex flex-wrap items-start gap-3">
        <div className="mt-0.5">{st.icon}</div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <button className={cn('flex items-center gap-1 font-medium', !expandable && 'cursor-default')} onClick={() => expandable && setOpen(!open)}>
              {expandable && (open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />)}
              {it.title}
            </button>
            {it.required && <Badge variant="secondary">{tr('essential')}</Badge>}
            {it.license_use && <Badge variant="outline" className={LICENSE[it.license_use].tone} title={[it.license, it.license_note].filter(Boolean).join(': ')}>{LICENSE[it.license_use].label()}</Badge>}
            <span className={cn('min-w-0 text-xs wrap-anywhere', st.tone)}>{st.label}{it.detail && !isPath ? ` · ${it.detail}` : ''}</span>
          </div>
          <p className="text-xs text-muted-foreground">{it.description}</p>
          {it.needed_for && <p className="text-xs text-muted-foreground/80">{tr('Used in: {needed_for}', { needed_for: USED_IN[it.needed_for] ?? it.needed_for })}</p>}
          {deps.length > 0 && it.state !== 'ok' && <p className="text-xs text-amber-300/90">{tr('Needs first: {deps}', { deps: deps.map((x) => x!.title).join(', ') })}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {it.size > 0 && it.state !== 'ok' && <span className="text-xs text-muted-foreground tabular-nums">{fmtBytes(remaining || it.size)}</span>}
          {it.link && (
            <a href={it.link} target="_blank" rel="noreferrer" className={buttonVariants({ size: 'sm', variant: 'ghost' })} title={it.link}><ExternalLink /></a>
          )}
          {it.can_install && it.state !== 'ok' && !task && (
            <Button size="sm" variant={it.required ? 'default' : 'outline'} onClick={() => onInstall(it)}>
              {it.state === 'partial' && it.files ? tr('Complete') : INSTALL[it.install_label] ?? it.install_label}
            </Button>
          )}
          {it.can_install && it.state === 'ok' && it.group === 'comfy' && !task && it.id !== 'comfy-desktop' && (
            <Button size="sm" variant="ghost" onClick={() => onInstall(it)} title={tr('Runs the installer again (updates/repairs)')}>{tr('Reinstall')}</Button>
          )}
        </div>
      </div>
      {task && <div className="mt-2 pl-7"><TaskProgress task={task} /></div>}
      {!task && last && last.status === 'error' && <div className="mt-2 pl-7"><TaskProgress task={last} /></div>}
      {open && (
        <div className="mt-2 space-y-2 pl-7 text-xs">
          {isPath && <p className="text-muted-foreground">{tr('Installed in')} <code className="wrap-anywhere">{it.detail}</code></p>}
          {it.manual && <p className="text-muted-foreground">{it.manual}</p>}
          {it.license && <p className="text-muted-foreground">{tr('License: {license}', { license: it.license })}{it.license_note ? `. ${it.license_note}` : ''}</p>}
          {it.id === 'huggingface' && <HfToken />}
          {it.files && (
            <table className="w-full">
              <tbody>
                {it.files.map((f) => (
                  <tr key={f.folder + f.name} className="border-t border-border/50">
                    <td className="py-1 pr-2"><code>{f.folder}/{f.name}</code></td>
                    <td className="py-1 pr-2 text-right tabular-nums text-muted-foreground">{fmtBytes(f.size)}</td>
                    <td className={cn('py-1 text-right', f.state === 'ok' ? 'text-emerald-400' : f.state === 'missing' ? 'text-muted-foreground' : 'text-amber-300')}>
                      {{ ok: 'ok', missing: tr('missing'), partial: tr('partial (.part)'), mismatch: tr('wrong size') }[f.state]}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}

function HfToken() {
  const qc = useQueryClient()
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  return (
    <form
      className="flex max-w-xl items-center gap-2"
      onSubmit={async (e) => {
        e.preventDefault()
        setBusy(true)
        try {
          const r = await api.setupHfToken(token)
          toast.success(tr('Token saved (account {user})', { user: r.user }))
          setToken('')
          qc.invalidateQueries({ queryKey: ['setup'] })
        } catch (err) {
          toast.error(String(err instanceof Error ? err.message : err))
        } finally {
          setBusy(false)
        }
      }}
    >
      <KeyRound className="size-4 shrink-0 text-muted-foreground" />
      <Input type="password" autoComplete="off" placeholder={tr('hf_… (read token)')} value={token} onChange={(e) => setToken(e.target.value)} className="h-8" />
      <Button size="sm" type="submit" disabled={busy || token.trim().length < 8}>{tr('Save')}</Button>
    </form>
  )
}
