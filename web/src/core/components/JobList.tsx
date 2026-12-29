import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, ChevronDown, ChevronRight, CircleX, Clock, Dices, Loader2, Pencil, RotateCcw, Square, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { api, type Job } from '../api'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { cn } from '@/lib/utils'
import { DiagnoseButton } from './DiagnoseDialog'
import { pipelineTitle } from '../i18n/pipelines'
import { language, tr } from '@/core/i18n'

const ICON = {
  queued: <Clock className="size-4 text-muted-foreground" />,
  running: <Loader2 className="size-4 animate-spin text-sky-500" />,
  done: <CheckCircle2 className="size-4 text-emerald-500" />,
  error: <CircleX className="size-4 text-destructive" />,
  cancelled: <Square className="size-4 text-muted-foreground" />,
}

function summary(j: Job) {
  const p = j.request.params
  return String(p.prompt ?? p.instruction ?? p.input_asset ?? '')
}

const refLink = (project: string, ref: string) => `/p/${project}/a/${ref.split('@')[0]}/${parseInt(ref.split('@v')[1], 10)}`

/** Written by the job store (jobstore.py), always in English. */
const INTERRUPTED = 'interrupted (server restarted or process ended)'

export type JobFilter = 'all' | 'failed' | 'done' | 'active'

export function JobList({ project, compact, limit, filter = 'all' }: { project?: string; compact?: boolean; limit?: number; filter?: JobFilter }) {
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.jobs({ limit: 300 }), refetchInterval: 15_000 })
  let list = (jobs.data ?? []).filter((j) => !project || j.request.project === project)
  if (filter === 'failed') list = list.filter((j) => j.status === 'error' || j.status === 'cancelled')
  if (filter === 'done') list = list.filter((j) => j.status === 'done')
  if (filter === 'active') list = list.filter((j) => j.status === 'running' || j.status === 'queued')
  if (limit) list = list.slice(0, limit)
  if (jobs.isLoading) return <p className="px-1 text-sm text-muted-foreground">{tr('Loading…')}</p>
  if (!list.length) return <p className="rounded-lg border border-dashed px-3 py-6 text-center text-sm text-muted-foreground">{filter === 'failed' ? tr('No failures.') : filter === 'active' ? tr('Nothing running right now.') : tr('No jobs yet.')}</p>

  return (
    <div className="space-y-2">
      {list.map((j) => <JobCard key={j.id} job={j} compact={compact} showProject={!project} />)}
    </div>
  )
}

const rel = new Intl.RelativeTimeFormat(language(), { numeric: 'auto', style: 'short' })
/** "5 min ago"; older than a week, the date. */
function ago(iso: string) {
  const min = (Date.parse(iso) - Date.now()) / 60_000
  if (min > -1) return tr('now')
  if (min > -60) return rel.format(Math.round(min), 'minute')
  if (min > -1440) return rel.format(Math.round(min / 60), 'hour')
  if (min > -10080) return rel.format(Math.round(min / 1440), 'day')
  return new Date(iso).toLocaleDateString(language())
}

function JobCard({ job: j, compact, showProject }: { job: Job; compact?: boolean; showProject?: boolean }) {
  const [open, setOpen] = useState(false)
  const qc = useQueryClient()
  const nav = useNavigate()
  const detail = useQuery({ queryKey: ['job', j.id], queryFn: () => api.job(j.id), enabled: open })
  const active = j.status === 'running' || j.status === 'queued'
  const failed = j.status === 'error' || j.status === 'cancelled'

  const retry = async (newSeed = false) => {
    try {
      const n = await api.retryJob(j.id, { new_seed: newSeed })
      toast.success(newSeed ? tr('Variation queued') : tr('Retrying job'), { description: `${n.request.pipeline} · ${n.id}` })
      qc.invalidateQueries({ queryKey: ['jobs'] })
    } catch (e) {
      toast.error(String(e))
    }
  }
  const remove = async () => {
    await api.deleteJob(j.id)
    qc.setQueryData<Job[]>(['jobs'], (old) => (old ?? []).filter((x) => x.id !== j.id))
  }

  return (
    <div className={cn('rounded-xl border bg-card/40 p-3 text-sm', j.status === 'error' && 'border-destructive/40')}>
      <div className="flex items-center gap-2">
        {ICON[j.status]}
        <button className="flex min-w-0 items-center gap-1 font-medium" onClick={() => setOpen(!open)} title={tr('Details')} aria-expanded={open}>
          {open ? <ChevronDown className="size-3.5 shrink-0" /> : <ChevronRight className="size-3.5 shrink-0" />}
          <span className="truncate" title={j.request.pipeline}>{pipelineTitle(j.request.pipeline)}</span>
        </button>
        {showProject && <span className="truncate text-xs text-muted-foreground">{j.request.project}</span>}
        {!compact && j.source && j.source !== 'server' && <Badge variant="outline" className="px-1 py-0 text-xs">{j.source}</Badge>}
        {j.retry_of && <Badge variant="outline" className="px-1 py-0 text-xs" title={tr('retry of {retry_of}', { retry_of: j.retry_of })}>{tr('retry')}</Badge>}
        <time dateTime={j.created} className="ml-auto shrink-0 text-xs text-muted-foreground" title={new Date(j.created).toLocaleString(language())}>{ago(j.created)}</time>
        {active && (
          <Button size="icon-xs" variant="ghost" title={tr('Cancel')} aria-label={tr('Cancel job')} onClick={() => api.cancelJob(j.id)}>
            <Square />
          </Button>
        )}
      </div>
      {summary(j) && <p className={cn('mt-1 text-xs text-muted-foreground', compact && 'line-clamp-2')}>{summary(j)}</p>}
      {j.status === 'running' && (
        <div className="mt-2 flex items-center gap-2">
          <Progress value={j.progress * 100} className="flex-1" />
          <span className="w-10 text-right text-xs tabular-nums">{Math.round(j.progress * 100)}%</span>
        </div>
      )}
      {(j.status === 'running' || j.status === 'cancelled') && j.message && <p className="mt-1 text-xs text-muted-foreground">{j.message}</p>}
      {j.error && <p className={cn('mt-1 text-xs break-words text-destructive', compact && !open && 'line-clamp-3')}>{j.error === INTERRUPTED ? tr('interrupted (server restarted or process ended)') : j.error}</p>}
      {j.result && (
        <Link to={refLink(j.request.project, j.result)} className="mt-1 inline-block text-xs text-primary underline-offset-2 hover:underline">
          {tr('Open {asset}', { asset: j.result.split('@')[0] })} →
        </Link>
      )}

      {!active && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1">
          {failed && (
            <Button size="xs" variant="secondary" onClick={() => retry(false)} title={tr('Same parameters')}><RotateCcw />{' '}{tr('Try again')}</Button>
          )}
          {j.status === 'error' && <DiagnoseButton job={j} />}
          {j.status === 'done' && (
            <Button size="xs" variant="ghost" onClick={() => retry(true)} title={tr('Same parameters, new seed')}><Dices />{' '}{tr('Variation')}</Button>
          )}
          <Button size="xs" variant="ghost" onClick={() => nav(`/p/${j.request.project}/generate?job=${j.id}`)} title={tr('Open the filled-in form')}>
            <Pencil />{' '}{tr('Edit and retry')}
          </Button>
          <Button size="icon-xs" variant="ghost" className="ml-auto" onClick={remove} title={tr('Remove from history')} aria-label={tr('Remove from history')}><Trash2 /></Button>
        </div>
      )}

      {open && (
        <div className="mt-2 space-y-2">
          <pre className="max-h-48 overflow-auto rounded bg-muted/50 p-2 text-xs">{JSON.stringify({ ...j.request.params, ...(j.request.asset ? { _asset: j.request.asset } : {}) }, null, 2)}</pre>
          {(detail.data?.logs?.length ?? 0) > 0 && (
            <pre className="max-h-48 overflow-auto rounded bg-muted/50 p-2 text-xs whitespace-pre-wrap">{detail.data!.logs.join('\n')}</pre>
          )}
          <p className="text-xs text-muted-foreground">job {j.id}{j.retry_of ? tr(' · retry of {retry_of}', { retry_of: j.retry_of }) : ''}</p>
        </div>
      )}
      {!compact && !open && j.log_tail.length > 0 && j.status === 'running' && (
        <pre className="mt-2 max-h-32 overflow-auto rounded bg-muted/50 p-2 text-xs whitespace-pre-wrap">{j.log_tail.join('\n')}</pre>
      )}
    </div>
  )
}
