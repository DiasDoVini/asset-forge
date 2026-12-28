import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Cpu, Sparkles, Zap } from 'lucide-react'
import { toast } from 'sonner'
import { api, type PipelineInfo, type Project } from '../api'
import { SchemaForm, type Values } from '../SchemaForm'
import { allFields } from '../registry'
import { PromptField } from './PromptField'
import { SoulRefsStrip } from './SoulAttach'
import { AssetPicker } from './AssetPicker'
import { CategorySelect, FolderSelect } from './Organize'
import { JobList } from './JobList'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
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
  const [folder, setFolder] = useState<string | undefined>(undefined) // undefined = automatic (inherits from the input)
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
  const inputFields = Object.entries(allFields()).filter(([n, f]) => f.placement === 'input' && pipeline?.params_schema.properties?.[n])

  return (
    <div className="grid h-full grid-cols-1 overflow-auto md:grid-cols-[200px_minmax(0,1fr)] xl:grid-cols-[220px_minmax(0,1fr)_340px] xl:overflow-hidden">
      <nav aria-label={tr('Pipelines')} className="hidden border-b p-3 md:block md:overflow-auto md:border-r md:border-b-0">
        {(modalities.data ?? []).map((m) => (
          <div key={m.name} className="mb-4">
            <div className="px-2 pb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">{m.title}</div>
            {m.pipelines.map((p) => (
              <button
                key={p.id}
                onClick={() => choose(p.id)}
                className={cn('flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted', pipeline?.id === p.id && 'bg-muted font-medium')}
              >
                {p.resources.includes('gpu') ? <Zap className="size-3.5 shrink-0 text-amber-500" /> : <Cpu className="size-3.5 shrink-0 text-sky-500" />}
                <span className="truncate">{pipelineTitle(p)}</span>
              </button>
            ))}
          </div>
        ))}
      </nav>

      <section className="p-4 md:p-6 xl:overflow-auto">
        <div className="mb-4 md:hidden">
          <Label htmlFor="pipeline-select" className="mb-1.5">{tr('Pipeline')}</Label>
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
        {pipeline && (
          <form
            className="mx-auto max-w-2xl space-y-5"
            onSubmit={(e) => {
              e.preventDefault()
              submit.mutate()
            }}
          >
            <div>
              <h2 className="text-lg font-semibold">{pipelineTitle(pipeline)}</h2>
              <p className="text-sm text-muted-foreground">{pipeline.description}</p>
            </div>

            {pipeline.accepts_input && (
              <div>
                <Label className="mb-1.5">{tr('Input')}{pipeline.requires_input && <span className="text-destructive">*</span>}</Label>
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
              schema={pipeline.params_schema}
              value={values}
              onChange={setValues}
              hidden={['input_asset', ...inputFields.flatMap(([n, f]) => [n, ...f.hides])]}
              custom={{
                prompt: ({ value, set, schema, required }) => (
                  <div className="grid gap-2">
                    <PromptField project={project.slug} pipeline={pipeline.id} value={(value as string | undefined) ?? ''} set={set}
                      label={tr('Prompt')} description={schema.description} required={required} />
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

            <div className="flex items-center gap-3">
              <Button type="submit" disabled={submit.isPending || missing.length > 0 || Boolean(needsInput)}>
                <Sparkles />{' '}{tr('Run')}
              </Button>
              {(missing.length > 0 || needsInput) && (
                <span role="alert" className="text-xs text-destructive">{tr('Fill in: {value}', { value: [...(needsInput ? [tr('input')] : []), ...missing].join(', ') })}</span>
              )}
              <span className="ml-auto text-xs text-muted-foreground">{tr('project style applied automatically')}</span>
            </div>
          </form>
        )}
      </section>

      <aside className="border-t p-3 md:col-span-2 xl:col-span-1 xl:overflow-auto xl:border-t-0 xl:border-l">
        <div className="px-1 pb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">{tr('Recent jobs')}</div>
        <JobList project={project.slug} compact limit={12} />
      </aside>
    </div>
  )
}
