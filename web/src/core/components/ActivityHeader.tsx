// Activity has two pages (the jobs and the graphs sent to the generators) under one title.
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { PageHeader } from './PageHeader'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { tr } from '@/core/i18n'

/** How many are running or waiting: the sidebar badge shows the first that has any. */
function Count({ n }: { n: number }) {
  return n > 0 ? <span className="ml-1 rounded-full bg-primary/15 px-1.5 text-xs font-medium text-primary tabular-nums">{n}</span> : null
}

export function ActivityHeader({ current, description, actions }: { current: 'jobs' | 'workflows'; description: ReactNode; actions?: ReactNode }) {
  const nav = useNavigate()
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.jobs() })
  const flows = useQuery({ queryKey: ['workflows'], queryFn: api.workflows, refetchInterval: 10_000 })
  const active = {
    jobs: (jobs.data ?? []).filter((j) => j.status === 'running' || j.status === 'queued').length,
    workflows: (flows.data?.items ?? []).filter((w) => w.status === 'running' || w.status === 'pending').length,
  }
  return (
    <>
      <PageHeader title={tr('Activity')} description={description} actions={actions} />
      <Tabs value={current} onValueChange={(v) => nav(`/${v}`)} className="mb-5">
        <TabsList variant="line" className="w-full justify-start border-b">
          <TabsTrigger value="jobs" className="flex-none">{tr('Creations')}<Count n={active.jobs} /></TabsTrigger>
          <TabsTrigger value="workflows" className="flex-none">{tr('Generator workflows')}<Count n={active.workflows} /></TabsTrigger>
        </TabsList>
      </Tabs>
    </>
  )
}
