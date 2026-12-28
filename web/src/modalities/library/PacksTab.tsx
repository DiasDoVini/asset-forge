// Sources without an official way in for programs: a link to the page and the import of the zip the user downloaded there.
import { useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ExternalLink, FileArchive, Loader2, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { api, type Project } from '@/core/api'
import { useConfirm } from '@/core/components/ConfirmDialog'
import { fmtBytes } from '@/core/components/SetupTasks'
import { tr } from '@/core/i18n'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { NativeSelect } from '@/components/ui/native-select'
import { cn } from '@/lib/utils'
import { LicenseBadge } from './LicenseBadge'
import { libraryApi, STYLE_LABEL, TYPE_LABEL, type Inspected, type ItemType, type Sources } from './api'

export function PacksTab({ sources, project }: { sources: Sources; project?: Project }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [busy, setBusy] = useState(false)
  const [found, setFound] = useState<Inspected | null>(null)

  const read = async (file: File | undefined) => {
    if (!file || !project || busy) return
    setBusy(true)
    try {
      const up = await api.uploadTemp(project.slug, file, file.name)
      const r = await libraryApi.inspect(project.slug, up.path)
      if (r.groups.length) setFound(r)
      else toast.error(tr('No model (GLB, glTF, OBJ), picture, sound or sky was found in {file}', { file: file.name }))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-6">
      <button type="button" disabled={!project || busy} onClick={() => input.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void read(e.dataTransfer.files[0]) }}
        className={cn('flex w-full flex-col items-center gap-2 rounded-lg border border-dashed p-8 text-center hover:border-primary disabled:opacity-60', over && 'border-primary bg-primary/5')}>
        {busy ? <Loader2 className="size-8 animate-spin text-muted-foreground" /> : <FileArchive className="size-8 text-muted-foreground" />}
        <span className="text-sm font-medium">{busy ? tr('Reading the pack…') : tr('Drop the .zip you downloaded, or click to choose')}</span>
        <span className="max-w-lg text-xs text-muted-foreground">
          {project ? tr('The author and the license are recognised from the files of the pack. You check them before importing.') : tr('Create a project first: assets live in a project.')}
        </span>
      </button>
      <input ref={input} type="file" accept=".zip,.glb,.gltf,.obj,.hdr,.exr,.wav,.ogg,.mp3,.flac,.png,.jpg" className="hidden" aria-label={tr('Pack file')}
        onChange={(e) => { void read(e.target.files?.[0]); e.target.value = '' }} />

      <section>
        <h2 className="text-base font-medium">{tr('Good places to download from')}</h2>
        <p className="mb-2 text-xs text-muted-foreground">{tr('These sites cannot be searched from here. Open the page, download the pack in the browser and drop it above.')}</p>
        <div className="grid gap-3 md:grid-cols-2">
          {sources.import.map((s) => (
            <div key={s.id} className="flex flex-col gap-2 rounded-lg border bg-card p-3 text-sm">
              <div className="flex items-center gap-2">
                <span className="font-medium">{s.title}</span>
                <LicenseBadge license={s.license} />
                <a href={s.home} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs underline-offset-2 hover:underline">{tr('Open the site')} <ExternalLink className="size-3" /></a>
              </div>
              <p className="text-muted-foreground">{s.description}</p>
              <p className="text-xs text-muted-foreground/80">{s.why}</p>
              <div className="mt-auto flex flex-wrap gap-1">
                {s.types.map((t) => <Badge key={t} variant="secondary">{TYPE_LABEL[t]}</Badge>)}
                {s.styles.filter((x) => x !== 'other').map((x) => <Badge key={x} variant="outline">{STYLE_LABEL[x]}</Badge>)}
              </div>
            </div>
          ))}
        </div>
      </section>
      <CacheLine />
      {found && project && <ImportPackDialog found={found} sources={sources} project={project} onClose={() => setFound(null)} />}
    </div>
  )
}

function CacheLine() {
  const { confirm: ask } = useConfirm()
  const cache = useQuery({ queryKey: ['library-cache'], queryFn: libraryApi.cache })
  if (!cache.data?.bytes) return null
  const clear = async () => {
    if (!(await ask({ title: tr('Clear the library cache?'), description: tr('Frees {size}. What you added to the projects stays; adding it again downloads it again.', { size: fmtBytes(cache.data.bytes) }), confirmLabel: tr('Clear') }))) return
    await libraryApi.clearCache()
    void cache.refetch()
  }
  return (
    <p className="flex items-center gap-2 text-xs text-muted-foreground">
      {tr('Downloaded files kept for reuse: {size}', { size: fmtBytes(cache.data.bytes) })}
      <Button size="xs" variant="ghost" onClick={clear}><Trash2 />{' '}{tr('Clear')}</Button>
    </p>
  )
}

export function ImportPackDialog({ found, sources, project, onClose }: { found: Inspected; sources: Sources; project: Project; onClose: () => void }) {
  const [form, setForm] = useState({ title: found.title, author: found.author, license: found.license, url: found.url, folder: `Library/${found.title}`, match: '' })
  const [types, setTypes] = useState<ItemType[]>(found.groups.filter((g) => g.default).map((g) => g.type))
  const [busy, setBusy] = useState(false)
  const license = sources.licenses.find((l) => l.id === form.license)
  const total = found.groups.filter((g) => types.includes(g.type)).reduce((s, g) => s + g.count, 0)
  const field = (k: keyof typeof form, label: string, hint?: string) => (
    <div className="space-y-1">
      <Label htmlFor={`pack-${k}`}>{label}</Label>
      <Input id={`pack-${k}`} value={form[k]} placeholder={hint} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
    </div>
  )

  const run = async () => {
    setBusy(true)
    try {
      await api.submitJob({ project: project.slug, pipeline: 'library.import_pack', params: { file: found.path, types, ...form }, tags: ['library'], folder: form.folder || undefined })
      toast.success(tr('Importing {name}: follow it in the job queue', { name: form.title }))
      onClose()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92svh] overflow-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{tr('Import {name}', { name: found.title || found.file })}</DialogTitle>
          <DialogDescription>
            {found.source ? tr('Recognised as a pack of {source}. Check the details below.', { source: found.author }) : tr('The source was not recognised: fill in who made it and the license shown on the page.')}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <fieldset className="space-y-1.5">
            <legend className="mb-1 font-medium">{tr('What to import')}</legend>
            {found.groups.map((g) => (
              <label key={g.type} className="flex items-start gap-2">
                <Checkbox checked={types.includes(g.type)} onCheckedChange={(v) => setTypes(v ? [...types, g.type] : types.filter((t) => t !== g.type))} />
                <span>{TYPE_LABEL[g.type]} · {g.count} <span className="text-xs text-muted-foreground">({g.samples.join(', ')}{g.count > g.samples.length ? '…' : ''})</span></span>
              </label>
            ))}
          </fieldset>
          <div className="grid gap-3 sm:grid-cols-2">
            {field('title', tr('Name of the pack'))}
            {field('author', tr('Author'))}
            <div className="space-y-1">
              <Label htmlFor="pack-license">{tr('License')}</Label>
              <NativeSelect id="pack-license" wrapperClassName="w-full" value={form.license} onChange={(e) => setForm({ ...form, license: e.target.value })}>
                <option value="">{tr('Choose the license…')}</option>
                {sources.licenses.filter((l) => l.id !== 'unknown').map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </NativeSelect>
            </div>
            {field('url', tr('Page it came from'), 'https://')}
            {field('folder', tr('Folder'))}
            {field('match', tr('Only files with this in the name'), tr('optional'))}
          </div>
          {license && <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground"><LicenseBadge license={license} />{license.note}</p>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{tr('Cancel')}</Button>
          <Button disabled={busy || !types.length || !form.license} onClick={run}>{busy && <Loader2 className="animate-spin" />}{tr('Import up to {n} asset(s)', { n: Math.min(total, 200) })}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
