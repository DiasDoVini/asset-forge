import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api } from '../api'
import { JobList, type JobFilter } from '../components/JobList'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ActivityHeader } from '../components/ActivityHeader'
import { PageBody } from '../components/PageHeader'
import { tr } from '@/core/i18n'

const FILTERS: { id: JobFilter; title: string }[] = [
  { id: 'all', title: tr('All') },
  { id: 'failed', title: tr('Failures') },
  { id: 'done', title: tr('Done') },
  { id: 'active', title: tr('In progress') },
]

export default function JobsPage() {
  const [filter, setFilter] = useState<JobFilter>('all')
  const [search, setSearch] = useSearchParams()
  const project = search.get('project') ?? ''   // the sidebar opens it filtered by the open project
  const setProject = (v: string) => setSearch(v ? { project: v } : {}, { replace: true })
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api.jobs({ limit: 300 }) })
  const qc = useQueryClient()
  const failedCount = (jobs.data ?? []).filter((j) => (j.status === 'error' || j.status === 'cancelled') && (!project || j.request.project === project)).length

  const clear = async (status: string) => {
    const r = await api.clearJobs({ status, project: project || undefined })
    qc.invalidateQueries({ queryKey: ['jobs'] })
    toast.success(tr('{deleted} jobs removed from history', { deleted: r.deleted }))
  }

  return (
    <PageBody>
        <ActivityHeader current="jobs" description={tr('Everything that was created or is in the queue, from the interface, the CLI and agents.')} />
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <Tabs value={filter} onValueChange={(v) => setFilter(v as JobFilter)}>
            <TabsList>
              {FILTERS.map((f) => (
                <TabsTrigger key={f.id} value={f.id}>
                  {f.title}{f.id === 'failed' && failedCount > 0 ? ` (${failedCount})` : ''}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
          <NativeSelect aria-label={tr('Project')} value={project} onChange={(e) => setProject(e.target.value)}>
            <option value="">{tr('All projects')}</option>
            {(projects.data ?? []).map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
          </NativeSelect>
          <div className="ml-auto flex gap-1">
            <Button size="sm" variant="ghost" onClick={() => clear('done')}>{tr('Clear done')}</Button>
            <Button size="sm" variant="ghost" onClick={() => clear('error,cancelled')}>{tr('Clear failures')}</Button>
          </div>
        </div>
        <JobList filter={filter} project={project || undefined} />
    </PageBody>
  )
}
