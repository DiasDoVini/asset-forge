// License register of a project: what came from others, what each license asks for, and the credits file.
import { useState } from 'react'
import { Link } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, FileText, Loader2, Pencil, ScrollText } from 'lucide-react'
import { toast } from 'sonner'
import type { Project } from '@/core/api'
import { EmptyState, ErrorState, LoadingState } from '@/core/components/PageState'
import { tr } from '@/core/i18n'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { NativeSelect } from '@/components/ui/native-select'
import { Picture } from './BrowseTab'
import { LicenseBadge } from './LicenseBadge'
import { libraryApi, type Flag, type LicenseRow, type Sources } from './api'
import { filterRows } from './rows'

const FLAGS: { id: Flag; label: string }[] = [
  { id: 'noncommercial', label: tr('No commercial use') },
  { id: 'unknown', label: tr('License not recorded') },
  { id: 'credit', label: tr('Needs credit') },
  { id: 'restricted', label: tr('With conditions') },
]
const safe = (url: string) => /^https?:\/\//i.test(url)

export function LicensesTab({ sources, project }: { sources: Sources; project?: Project }) {
  const report = useQuery({ queryKey: ['licenses', project?.slug], queryFn: () => libraryApi.licenses(project!.slug), enabled: Boolean(project) })
  const [flag, setFlag] = useState('')
  const [q, setQ] = useState('')
  const [editing, setEditing] = useState<LicenseRow | null>(null)

  if (!project) return <EmptyState icon={<ScrollText />} title={tr('Create a project first: assets live in a project.')} />
  if (report.isError) return <ErrorState error={report.error} retry={() => report.refetch()} />
  if (!report.data) return <LoadingState />
  const { counts, warnings, assets } = report.data
  const rows = filterRows(assets, flag, q)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start gap-3 rounded-lg border bg-card p-4 text-sm">
        <div className="min-w-0 flex-1 space-y-1">
          {warnings.length ? warnings.map((w) => <p key={w} className="flex items-start gap-2"><AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-500" />{w}</p>)
            : <p className="flex items-center gap-2"><CheckCircle2 className="size-4 text-emerald-500" />{tr('No license problem found in what is recorded.')}</p>}
          <p className="text-xs text-muted-foreground">
            {tr('{third} asset(s) with third-party parts · {ai} made with AI. The credits file also goes inside the engine exports. This is a record, not legal advice.', { third: counts.third_party, ai: counts.ai })}
          </p>
        </div>
        <a className={buttonVariants({ size: 'sm' })} href={libraryApi.creditsUrl(project.slug, 'md')} download><FileText />{' '}THIRD_PARTY.md</a>
        <a className={buttonVariants({ size: 'sm', variant: 'outline' })} href={libraryApi.creditsUrl(project.slug, 'txt')} download>CREDITS.txt</a>
      </div>

      {!assets.length ? (
        <EmptyState icon={<ScrollText />} title={tr('Nothing to declare yet')} description={tr('Assets from the library, imported files and what was made with AI models show up here.')} />
      ) : (
        <>
          <div className="flex flex-wrap gap-2">
            <Input className="w-60" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Search asset, author, license…')} aria-label={tr('Search the register')} />
            <NativeSelect aria-label={tr('Filter')} value={flag} onChange={(e) => setFlag(e.target.value)}>
              <option value="">{tr('All ({n})', { n: assets.length })}</option>
              {FLAGS.map((f) => <option key={f.id} value={f.id}>{f.label} ({counts[f.id]})</option>)}
              <option value="third">{tr('From other people')} ({counts.third_party})</option>
              <option value="ai">{tr('Made with AI')} ({counts.ai})</option>
            </NativeSelect>
          </div>
          <ul className="divide-y rounded-lg border bg-card text-sm">
            {rows.map((r) => (
              <li key={r.ref} className="flex items-start gap-3 p-3">
                <Picture src={r.preview_url} type={r.modality === '3d' ? 'model' : r.modality === 'audio' ? 'sound' : 'image'} className="size-12 shrink-0 rounded-md" />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link to={`/p/${project.slug}/a/${r.slug}/${r.version}`} className="font-medium hover:underline">{r.name}</Link>
                    {r.folder && <span className="text-xs text-muted-foreground">/{r.folder}</span>}
                    {!r.sources.length && r.flags.includes('unknown') && <Badge variant="outline" className="text-red-300">{tr('license not recorded')}</Badge>}
                  </div>
                  {r.sources.map((s, i) => (
                    <div key={i} className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                      <LicenseBadge license={{ name: s.license_name, use: s.use, note: s.note }} />
                      <span>{safe(s.url) ? <a href={s.url} target="_blank" rel="noreferrer" className="hover:underline">{s.title}</a> : s.title}{s.author && ` · ${s.author}`}</span>
                      {!r.own && <span>{tr('(used in this asset)')}</span>}
                      {s.note && <span>{s.note}</span>}
                    </div>
                  ))}
                  {r.ai.map((a) => (
                    <div key={a.model} className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                      <LicenseBadge license={{ name: a.license, use: a.use, note: a.note }} />
                      <span>{tr('AI model: {model}', { model: a.model })}</span>
                    </div>
                  ))}
                </div>
                {(!r.sources.length || r.sources[0].provider === 'manual') && !r.ai.length && (
                  <Button size="sm" variant="ghost" onClick={() => setEditing(r)}><Pencil />{' '}{tr('Record the source')}</Button>
                )}
              </li>
            ))}
            {!rows.length && <li className="p-6 text-center text-muted-foreground">{tr('Nothing found')}</li>}
          </ul>
        </>
      )}
      {editing && <SourceDialog row={editing} sources={sources} project={project} onClose={() => setEditing(null)} />}
    </div>
  )
}

function SourceDialog({ row, sources, project, onClose }: { row: LicenseRow; sources: Sources; project: Project; onClose: () => void }) {
  const qc = useQueryClient()
  const was = row.sources[0]
  const [form, setForm] = useState({ title: was?.title ?? row.name, author: was?.author ?? '', license: was?.license ?? '', url: was?.url ?? '' })
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try {
      await libraryApi.setSource(project.slug, row.ref, form)
      await qc.invalidateQueries({ queryKey: ['licenses', project.slug] })
      onClose()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{tr('Where did {name} come from?', { name: row.name })}</DialogTitle>
          <DialogDescription>{tr('It goes into the register and, when the license asks, into the credits file.')}</DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <div className="space-y-1">
            <Label htmlFor="src-license">{tr('License')}</Label>
            <NativeSelect id="src-license" wrapperClassName="w-full" value={form.license} onChange={(e) => setForm({ ...form, license: e.target.value })}>
              <option value="">{tr('Choose the license…')}</option>
              {sources.licenses.filter((l) => l.id !== 'unknown').map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </NativeSelect>
          </div>
          {form.license !== 'own' && ([['title', tr('Original name')], ['author', tr('Author')], ['url', tr('Page it came from')]] as const).map(([k, label]) => (
            <div key={k} className="space-y-1">
              <Label htmlFor={`src-${k}`}>{label}</Label>
              <Input id={`src-${k}`} value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
            </div>
          ))}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{tr('Cancel')}</Button>
          <Button disabled={busy || !form.license} onClick={save}>{busy && <Loader2 className="animate-spin" />}{tr('Save')}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
