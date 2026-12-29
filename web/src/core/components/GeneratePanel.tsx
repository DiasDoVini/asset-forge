import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { useMutation, useQuery } from '@tanstack/react-query'
import { ImageIcon, LayoutGrid, Loader2, Sparkles } from 'lucide-react'
import { toast } from 'sonner'
import { api, type PipelineInfo, type Project } from '../api'
import { Disclosure, SchemaForm, type Values } from '../SchemaForm'
import { fieldLabel } from '../fields'
import { modVars } from '../modality'
import { essentialFields, isGuided, siblings, toolUrl } from '../tools'
import { AssetThumb } from './AssetThumb'
import { readableSchema, toolSummary } from '../toolText'
import { GpuHint } from './CreateHub'
import { allFields } from '../registry'
import { PromptField } from './PromptField'
import { SoulRefsStrip } from './SoulAttach'
import { AssetPicker } from './AssetPicker'
import { CategorySelect, FolderSelect } from './Organize'
import { JobList } from './JobList'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Progress } from '@/components/ui/progress'
import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'
import { pipelineTitle } from '../i18n/pipelines'
import { NativeSelect } from '@/components/ui/native-select'
import { tr } from '@/core/i18n'

export function GeneratePanel({ project }: { project: Project }) {
  const [search, setSearch] = useSearchParams()
  const modalities = useQuery({ queryKey: ['modalities'], queryFn: api.modalities })
  const pipelines = useMemo(() => (modalities.data ?? []).flatMap((m) => m.pipelines).filter((p) => !['library.add', 'library.import_pack'].includes(p.id)), [modalities.data])
  const [pid, setPid] = useState<string>(search.get('pipeline') ?? '')
  const [values, setValues] = useState<Values>(() => (search.get('input') ? { input_asset: search.get('input')! } : {}))
  const [asset, setAsset] = useState('')
  const [folder, setFolder] = useState<string | undefined>(() => search.get('folder') || undefined) // undefined = automatic (inherits from the input)
  const [category, setCategory] = useState<string | null | undefined>(undefined)
  const [formKey, setFormKey] = useState(0) // remounts uncontrolled fields after prefilling
  const [fromJob, setFromJob] = useState<{ id: string; error: string | null } | null>(null)
  const pipeline: PipelineInfo | undefined = pipelines.find((p) => p.id === pid) ?? pipelines[0]

  // "Edit and retry": ?job=<id> fills in pipeline, parameters and target asset
  const jobId = search.get('job')
  useEffect(() => {
    if (!jobId) return
    api.job(jobId).then(
      (j) => {
        setPid(j.request.pipeline)
        setValues(j.request.params ?? {})
        setAsset(j.request.asset ?? '')
        setFolder((j.request as { folder?: string }).folder ?? undefined)
        setCategory((j.request as { category?: string }).category ?? undefined)
        setFormKey((k) => k + 1)
        setFromJob({ id: j.id, error: j.error })
        const s = new URLSearchParams(search)
        s.delete('job')
        s.set('pipeline', j.request.pipeline)
        setSearch(s, { replace: true })
      },
      (e) => toast.error(`Job ${jobId}: ${e}`),
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId])

  useEffect(() => {
    if (!pid && pipelines[0]) setPid(pipelines[0].id)
  }, [pid, pipelines])

  const choose = (id: string) => {
    setPid(id)
    setFromJob(null)
    setFormKey((k) => k + 1)
    // keeps input and prompt when switching pipeline
    setValues((v) => Object.fromEntries(Object.entries(v).filter(([k]) => ['input_asset', 'prompt'].includes(k))))
    search.set('pipeline', id)
    setSearch(search, { replace: true })
  }

  const submit = useMutation({
    mutationFn: () => api.submitJob({ project: project.slug, pipeline: pipeline!.id, params: values, asset: asset || undefined,
      folder, category: category ?? undefined }),
    onSuccess: (j) => toast.success(tr('Job {id} queued', { id: j.id }), { description: pipeline ? pipelineTitle(pipeline) : undefined }),
    onError: (e) => toast.error(String(e)),
  })

  const missing = (pipeline?.params_schema.required ?? []).filter((k) => values[k] === undefined || values[k] === '')
  const needsInput = pipeline?.requires_input && !values.input_asset
  const around = useMemo(() => pipeline && siblings(pipeline, pipelines), [pipeline, pipelines])
  const essential = useMemo(() => (pipeline ? essentialFields(pipeline) : undefined), [pipeline])
  const schema = useMemo(() => pipeline && readableSchema(pipeline, (n) => n in allFields()), [pipeline])
  const saveHint = pipeline?.same_asset && !asset
    ? (values.input_asset ? tr('new version of {asset}', { asset: String(values.input_asset).split('@')[0] }) : tr('new version of the starting asset'))
    : `${asset || tr('automatic name')} · ${folder ? `/${folder}` : tr('automatic folder')}`
  const inputFields = Object.entries(allFields()).filter(([n, f]) => f.placement === 'input' && pipeline?.params_schema.properties?.[n])

  return (
    <div className="grid h-full grid-cols-1 grid-rows-[minmax(100%,auto)_auto] content-start overflow-auto xl:grid-rows-1 xl:content-stretch md:grid-cols-[200px_minmax(0,1fr)] xl:grid-cols-[220px_minmax(0,1fr)_340px] xl:overflow-hidden">
      <nav aria-label={tr('Tools')} className="hidden border-r p-3 md:block md:overflow-auto">
        {around && (
          <>
            <div className="px-2 pb-2 text-xs font-medium text-muted-foreground">{around.title}</div>
            {around.tools.map((t) => (
              <button key={t.id} onClick={() => choose(t.id)} aria-current={pipeline?.id === t.id ? 'true' : undefined} style={modVars(pipeline!.modality)}
                className={cn('mb-0.5 flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  pipeline?.id === t.id ? 'bg-mod/12 font-medium' : 'text-foreground/75 hover:bg-foreground/6 hover:text-foreground')}>
                <span className={cn('size-2 shrink-0 rounded-full', pipeline?.id === t.id ? 'bg-mod' : 'bg-foreground/20')} />
                <span className="min-w-0">{t.title}</span>
              </button>
            ))}
          </>
        )}
        <Link to={`/p/${project.slug}/create`} className="mt-3 flex items-center gap-2 rounded-lg px-2.5 py-2 text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
          <LayoutGrid className="size-4" />{tr('Other tools')}
        </Link>
      </nav>

      <section className="flex min-w-0 flex-col xl:min-h-0">
        <div className="flex-1 p-4 md:p-6 xl:min-h-0 xl:overflow-auto">
        <div className="mb-4 md:hidden">
          <Label htmlFor="pipeline-select" className="mb-1.5">{tr('Tool')}</Label>
          <NativeSelect id="pipeline-select" wrapperClassName="w-full" value={pipeline?.id ?? ''} onChange={(e) => choose(e.target.value)}>
            {(modalities.data ?? []).map((m) => (
              <optgroup key={m.name} label={m.title}>
                {m.pipelines.map((p) => <option key={p.id} value={p.id}>{pipelineTitle(p)}</option>)}
              </optgroup>
            ))}
          </NativeSelect>
        </div>
        {/* a link asked for a pipeline this server does not know (e.g. added after it started): say so instead of
            silently showing another form */}
        {pid && modalities.data && !pipelines.some((p) => p.id === pid) && (
          <div className="mb-4 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
            {tr('The pipeline')}{' '}<code className="font-mono">{pid}</code>{' '}{tr('is not available on this server. If it was just added, restart the Asset Forge server (')}<code className="font-mono">{tr('forge serve')}</code>).
          </div>
        )}
        {pipeline && isGuided(pipeline.id) && (
          <div className="mx-auto mb-4 flex max-w-2xl flex-wrap items-center gap-3 rounded-lg border bg-mod/8 p-3 text-sm" style={modVars(pipeline.modality)}>
            <p className="min-w-0 flex-1">{values.input_asset
              ? tr('Build it on the guided screen: you see each part and approve it or ask for another one.')
              : tr('Choose the concept picture below to open the guided screen, where you see and approve each part.')}</p>
            {!!values.input_asset && (
              <Button size="sm" nativeButton={false} render={<Link to={toolUrl(project.slug, pipeline.id, String(values.input_asset))} />}>{tr('Open the guided screen')}</Button>
            )}
          </div>
        )}
        {pipeline && (
          <form
            id="tool-form"
            className="mx-auto max-w-2xl space-y-5"
            onSubmit={(e) => {
              e.preventDefault()
              submit.mutate()
            }}
          >
            <div>
              <h2 className="text-[22px] leading-tight font-semibold tracking-tight">{pipelineTitle(pipeline)}</h2>
              <p className="mt-1 text-sm text-muted-foreground">{toolSummary(pipeline)}</p>
              {toolSummary(pipeline) !== pipeline.description && (
                <details key={pipeline.id} className="mt-1 text-xs text-muted-foreground"><summary className="w-fit cursor-pointer rounded hover:text-foreground">{tr('How it works')}</summary><p className="mt-1 leading-relaxed">{pipeline.description}</p></details>
              )}
            </div>

            {pipeline.accepts_input && (
              <div>
                <Label className="mb-1.5">{tr('Starting from')}{pipeline.requires_input && <span className="text-destructive">*</span>}</Label>
                <AssetPicker project={project.slug} value={values.input_asset as string | undefined} onChange={(v) => setValues({ ...values, input_asset: v })} />
              </div>
            )}

            {inputFields.map(([name, f]) => (
              <div key={name}>
                {f.render({
                  name,
                  schema: pipeline.params_schema.properties![name],
                  value: values[name],
                  set: (v) => {
                    const next = { ...values }
                    if (v === undefined) delete next[name]
                    else next[name] = v
                    setValues(next)
                  },
                  required: (pipeline.params_schema.required ?? []).includes(name),
                  project: project.slug,
                  root: pipeline.params_schema,
                  values,
                  setField: (field, v) => {
                    const next = { ...values }
                    if (v === undefined) delete next[field]
                    else next[field] = v
                    setValues(next)
                  },
                })}
              </div>
            ))}

            {fromJob && (
              <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-2.5 text-xs">
                {tr('Filled in from job')}{' '}<b>{fromJob.id}</b>{tr('. Adjust whatever you like and run it again.')}
                {fromJob.error && <p className="mt-1 break-words text-destructive">{tr('Previous error: {error}', { error: fromJob.error })}</p>}
              </div>
            )}

            <SchemaForm
              key={formKey}
              schema={schema!}
              essential={essential}
              value={values}
              onChange={setValues}
              hidden={['input_asset', ...inputFields.flatMap(([n, f]) => [n, ...f.hides])]}
              custom={{
                prompt: ({ value, set, schema, required }) => (
                  <div className="grid gap-2">
                    <PromptField project={project.slug} pipeline={pipeline.id} value={(value as string | undefined) ?? ''} set={set}
                      label={tr('Description')} description={schema.description} required={required} />
                    {(pipeline.id === '2d.soul' || pipeline.id === '2d.image2d') && (
                      <SoulRefsStrip project={project} prompt={String(value ?? '')}
                        picked={pipeline.id === '2d.soul' ? ((values.references as string[] | undefined) ?? []) : undefined}
                        onPick={pipeline.id === '2d.soul' ? (r) => {
                          const cur = (values.references as string[] | undefined) ?? []
                          const next = cur.includes(r) ? cur.filter((x) => x !== r) : [...cur, r].slice(-2)
                          setValues({ ...values, references: next })
                        } : undefined} />
                    )}
                  </div>
                ),
                ...Object.fromEntries(Object.entries(allFields()).map(([k, f]) => [k, (ctx: Parameters<typeof f.render>[0]) => f.render({ ...ctx, project: project.slug })])),
                mask: ({ value, set }) => (
                  <div>
                    <Label className="mb-1.5">{tr('Mask')}{' '}<span className="text-xs font-normal text-muted-foreground">{tr('white = editable area (paint it in the asset editor)')}</span></Label>
                    <AssetPicker project={project.slug} value={value as string | undefined} onChange={set} placeholder={tr('no mask (whole image)')} />
                  </div>
                ),
                reference_assets: ({ value, set }) => {
                  const refs = (value as string[] | undefined) ?? []
                  return (
                    <div>
                      <Label className="mb-1.5">{tr('Extra references')}{' '}<span className="text-xs font-normal text-muted-foreground">{tr('up to 2')}</span></Label>
                      <div className="grid gap-2">
                        {[0, 1].map((i) => (
                          <AssetPicker
                            key={i}
                            project={project.slug}
                            value={refs[i]}
                            placeholder={tr('reference {i}', { i: i + 1 })}
                            onChange={(v) => {
                              const next = [...refs]
                              if (v) next[i] = v
                              else next.splice(i, 1)
                              set(next.filter(Boolean).length ? next.filter(Boolean) : undefined)
                            }}
                          />
                        ))}
                      </div>
                    </div>
                  )
                },
              }}
            />

            <Disclosure title={tr('Save to')} hint={saveHint}>
              <div className="grid gap-5">
                {pipeline.same_asset ? (
                  <div className="grid gap-1.5">
                    <label className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={asset !== ''} onChange={(e) => setAsset(e.target.checked ? `${String(values.input_asset ?? 'asset').split('@')[0].split(/[\\/]/).pop()}-variacao` : '')} />
                      {tr('Save as')}{' '}<b>{tr('new asset')}</b>{' '}{tr('(derived variation)')}
                      <span className="text-xs text-muted-foreground">{tr('— unchecked: new version of the input asset')}</span>
                    </label>
                    {asset !== '' && <Input value={asset} onChange={(e) => setAsset(e.target.value)} placeholder={tr('new asset name')} />}
                  </div>
                ) : (
                  <div>
                    <Label className="mb-1.5">{tr('Asset name')}{' '}<span className="text-xs font-normal text-muted-foreground">{tr('optional; if it exists, becomes a new version')}</span></Label>
                    <Input value={asset} onChange={(e) => setAsset(e.target.value)} placeholder={tr('generated from the prompt')} />
                  </div>
                )}

                <div className="grid gap-1.5">
                  <Label>{tr('Organization')}{' '}<span className="text-xs font-normal text-muted-foreground">{tr('derived assets inherit the input\'s folder and category')}</span></Label>
                  <div className="flex flex-wrap gap-2">
                    <FolderSelect project={project} value={folder} onChange={setFolder} allowKeep={tr('Folder: automatic')} />
                    <CategorySelect project={project} value={category} onChange={setCategory} allowKeep={tr('Category: automatic')} />
                  </div>
                </div>
              </div>
            </Disclosure>
          </form>
        )}
        </div>
        {pipeline && (
          <div className="glass sticky bottom-0 z-10 border-t px-4 py-3 md:px-6">
            <div className="mx-auto flex max-w-2xl flex-wrap items-center gap-x-4 gap-y-2">
              <Button type="submit" form="tool-form" size="lg" className="px-5" disabled={submit.isPending || missing.length > 0 || Boolean(needsInput)}>
                <Sparkles />{' '}{tr('Generate')}
              </Button>
              {missing.length > 0 || needsInput ? (
                <span role="status" className="text-sm text-warning">{tr('Still missing: {value}', { value: [...(needsInput ? [tr('the starting asset')] : []), ...missing.map((k) => fieldLabel(k).toLowerCase())].join(', ') })}</span>
              ) : <GpuHint tool={pipeline} label />}
              {project.style.prompt && 'use_style' in (pipeline.params_schema.properties ?? {}) && (
                <Link to={`/p/${project.slug}/style`} className="ml-auto text-xs text-muted-foreground hover:text-foreground">{tr('The project style is applied')}</Link>
              )}
            </div>
          </div>
        )}
      </section>

      <aside className="border-t p-4 has-data-empty:hidden md:col-span-2 xl:has-data-empty:block xl:col-span-1 xl:overflow-auto xl:border-t-0 xl:border-l">
        <Results project={project} />
      </aside>
    </div>
  )
}

/** What came out: the job being run or the latest result, large, and the earlier ones below. */
function Results({ project }: { project: Project }) {
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.jobs({ limit: 300 }), refetchInterval: 15_000 })
  const assets = useQuery({ queryKey: ['assets', project.slug, 'all'], queryFn: () => api.assets(project.slug, {}) })
  const mine = (jobs.data ?? []).filter((j) => j.request.project === project.slug)
  const running = mine.find((j) => j.status === 'running' || j.status === 'queued')
  const done = mine.find((j) => j.status === 'done' && j.result)
  const row = done && assets.data?.find((a) => a.slug === done.result!.split('@')[0])
  return (
    <div className="space-y-4">
      <h2 className="text-[15px] font-semibold">{tr('Result')}</h2>
      {running ? (
        <div className="flex aspect-square max-h-72 w-full flex-col items-center justify-center gap-3 rounded-2xl border bg-foreground/3 p-6 text-center text-sm">
          <Loader2 className="size-6 animate-spin text-primary" />
          <div><p className="font-medium">{running.status === 'queued' ? tr('Waiting in line') : pipelineTitle(running.request.pipeline)}</p>
            {running.message && <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{running.message}</p>}</div>
          <Progress value={running.progress * 100} className="max-w-48" />
        </div>
      ) : row ? (
        <Link to={`/p/${project.slug}/a/${row.slug}`} className="block overflow-hidden rounded-2xl border outline-none hover:border-primary/50 focus-visible:ring-2 focus-visible:ring-ring">
          <AssetThumb asset={row} className="aspect-square max-h-72 w-full" />
          <span className="flex items-center gap-2 border-t px-3 py-2 text-sm"><span className="min-w-0 flex-1 truncate font-medium">{row.name || row.slug}</span><span className="text-xs text-primary">{tr('Open')}</span></span>
        </Link>
      ) : (
        <div data-empty className="flex aspect-square max-h-72 w-full flex-col items-center justify-center gap-2 rounded-2xl border border-dashed p-6 text-center text-sm text-muted-foreground">
          <ImageIcon className="size-6 opacity-60" />{tr('The result shows up here.')}
        </div>
      )}
      {mine.length > 0 && (
        <div>
          <h3 className="mb-2 text-sm font-medium text-muted-foreground">{tr('Recent')}</h3>
          <JobList project={project.slug} compact limit={12} />
        </div>
      )}
    </div>
  )
}
