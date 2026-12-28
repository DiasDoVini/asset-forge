// One item: picture or 3D preview, facts, resolution, folder and the button that adds it to the project.
import { lazy, Suspense, useState } from 'react'
import { Link } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { CheckCircle2, Download, ExternalLink, Loader2, Rotate3d } from 'lucide-react'
import { toast } from 'sonner'
import { api, type Project } from '@/core/api'
import { FolderSelect } from '@/core/components/Organize'
import { fmtBytes } from '@/core/components/SetupTasks'
import { language, tr } from '@/core/i18n'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { NativeSelect } from '@/components/ui/native-select'
import { Progress } from '@/components/ui/progress'
import { Picture } from './BrowseTab'
import { LicenseBadge, USE } from './LicenseBadge'
import { dimensions, libraryApi, STYLE_LABEL, TYPE_LABEL, type LibraryItem, type Provider } from './api'

const MeshViewer = lazy(() => import('../3d/MeshViewer'))

export function ItemDialog({ item, provider, project, onClose }: { item: LibraryItem; provider?: Provider; project?: Project; onClose: () => void }) {
  const detail = useQuery({ queryKey: ['library-item', item.id], queryFn: () => libraryApi.item(item.id), staleTime: 10 * 60_000 })
  const [chosen, setChosen] = useState('')
  const [folder, setFolder] = useState<string | undefined>('')
  const [solid, setSolid] = useState(false)
  const [jobId, setJobId] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.jobs(), enabled: Boolean(jobId) })
  const job = jobs.data?.find((j) => j.id === jobId)
  const busy = sending || (Boolean(jobId) && (!job || job.status === 'queued' || job.status === 'running'))
  const d = detail.data
  const variant = d?.variants.find((v) => v.id === (chosen || d.default_variant))
  const lightest = d?.variants.find((v) => v.id === d.default_variant)
  const [slug, version] = job?.status === 'done' && job.result ? job.result.split('@v') : []

  const add = async () => {
    if (!project || !variant) return
    setSending(true)
    try {
      const j = await api.submitJob({
        project: project.slug, pipeline: 'library.add', params: { item: item.id, variant: variant.id, folder: folder ?? '' }, tags: ['library'], folder: folder || undefined,
      })
      setJobId(j.id)
      void jobs.refetch()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    } finally {
      setSending(false)
    }
  }

  const facts: [string, string][] = [
    [tr('Author'), item.author],
    [tr('Style'), STYLE_LABEL[item.style] ?? item.style],
    [tr('Size'), dimensions(item.size_mm)],
    [tr('Polygons'), item.polygons ? item.polygons.toLocaleString(language()) : ''],
  ]

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[92svh] overflow-auto sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>{item.title}</DialogTitle>
          <DialogDescription>{item.type === 'pack' ? tr('Pack · {n} models', { n: item.count }) : TYPE_LABEL[item.type]} · {provider?.credit || provider?.title}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-5 md:grid-cols-[1.2fr_1fr]">
          <div className="space-y-2">
            {solid ? (
              <Suspense fallback={<div className="flex aspect-square items-center justify-center"><Loader2 className="animate-spin" /></div>}>
                <MeshViewer url={libraryApi.previewUrl(item.id)} file={{ path: 'model.glb' }} className="aspect-square h-auto" />
              </Suspense>
            ) : <Picture src={item.thumb} type={item.type} className="aspect-square rounded-lg [&_img]:object-contain" />}
            {item.pack_picture && item.type !== 'pack' && !solid && <p className="text-xs text-muted-foreground">{tr('The picture shows the whole pack. Load the 3D preview to see this piece.')}</p>}
            {item.previewable && !solid && lightest && (
              <Button size="sm" variant="outline" onClick={() => setSolid(true)}>
                <Rotate3d />{' '}{tr('Load the 3D preview ({size})', { size: fmtBytes(lightest.size) })}
              </Button>
            )}
          </div>
          <div className="space-y-4 text-sm">
            {item.description && <p className="text-muted-foreground">{item.description}</p>}
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
              {facts.filter(([, v]) => v).map(([k, v]) => [<dt key={k} className="text-muted-foreground">{k}</dt>, <dd key={`${k}v`}>{v}</dd>])}
              <dt className="text-muted-foreground">{tr('License')}</dt>
              <dd className="flex flex-wrap items-center gap-2"><LicenseBadge license={item.license} /><span className="text-xs text-muted-foreground">{USE[item.license.use].label}</span></dd>
            </dl>
            {item.tags.length > 0 && <div className="flex flex-wrap gap-1">{item.tags.slice(0, 10).map((t) => <Badge key={t} variant="secondary">{t}</Badge>)}</div>}
            <a href={item.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs underline-offset-2 hover:underline">
              {tr('Page of the author')} <ExternalLink className="size-3" />
            </a>

            <div className="space-y-3 rounded-lg border p-3">
              {detail.isLoading && <p className="flex items-center gap-2 text-muted-foreground"><Loader2 className="size-4 animate-spin" />{' '}{tr('Checking the versions…')}</p>}
              {detail.isError && <p role="alert" className="text-destructive">{detail.error.message}</p>}
              {d && !d.variants.length && <p className="text-muted-foreground">{tr('The source has no version of this item that can be used here.')}</p>}
              {variant && d && (
                <>
                  {d.variants.length > 1 && (
                    <div className="space-y-1">
                      <Label htmlFor="library-variant">{tr('Resolution')}</Label>
                      <NativeSelect id="library-variant" wrapperClassName="w-full" value={variant.id} onChange={(e) => setChosen(e.target.value)}>
                        {d.variants.map((v) => <option key={v.id} value={v.id}>{v.label} · {fmtBytes(v.size)}{v.id === d.default_variant ? ` · ${tr('recommended')}` : ''}</option>)}
                      </NativeSelect>
                    </div>
                  )}
                  {project ? (
                    <div className="space-y-1">
                      <Label>{tr('Folder in {project}', { project: project.name })}</Label>
                      <FolderSelect project={project} value={folder} onChange={setFolder} className="w-full" />
                      {item.type === 'pack' && !folder && <p className="text-xs text-muted-foreground">{tr('Without a folder, the pieces go to Library/{name}.', { name: item.title })}</p>}
                    </div>
                  ) : <p className="text-muted-foreground">{tr('Create a project first: assets live in a project.')}</p>}
                  {slug && project ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <span role="status" className="flex items-center gap-1.5 text-emerald-300"><CheckCircle2 className="size-4" />{' '}{tr('Added to {project}', { project: project.name })}</span>
                      <Link to={`/p/${project.slug}/a/${slug}/${parseInt(version, 10)}`} className={buttonVariants({ size: 'sm', variant: 'outline', className: 'ml-auto' })}>{tr('Open')}</Link>
                    </div>
                  ) : (
                    <Button className="w-full" disabled={!project || busy} onClick={add}>
                      {busy ? <Loader2 className="animate-spin" /> : <Download />}
                      {item.type === 'pack' ? tr('Download and add all pieces ({size})', { size: fmtBytes(variant.size) }) : tr('Download and add ({size})', { size: fmtBytes(variant.size) })}
                    </Button>
                  )}
                  {busy && job && (
                    <div className="space-y-1">
                      <Progress value={job.progress * 100} aria-label={tr('Progress')} />
                      <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                        <span className="truncate">{job.message ?? tr('In the queue')}</span>
                        <Button size="xs" variant="ghost" onClick={() => api.cancelJob(job.id).catch((e) => toast.error(String(e)))}>{tr('Cancel')}</Button>
                      </div>
                    </div>
                  )}
                  {job?.status === 'error' && <p role="alert" className="text-xs text-destructive">{(job.error ?? '').split('\n')[0]}</p>}
                </>
              )}
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
