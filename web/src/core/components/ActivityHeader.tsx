// Activity has two pages (the jobs and the graphs sent to the generators) under one title.
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { PageHeader } from './PageHeader'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { tr } from '@/core/i18n'

export function ActivityHeader({ current, description, actions }: { current: 'jobs' | 'workflows'; description: ReactNode; actions?: ReactNode }) {
  const nav = useNavigate()
  return (
    <>
      <PageHeader title={tr('Activity')} description={description} actions={actions} />
      <Tabs value={current} onValueChange={(v) => nav(`/${v}`)} className="mb-5">
        <TabsList variant="line" className="w-full justify-start border-b">
          <TabsTrigger value="jobs" className="flex-none">{tr('Creations')}</TabsTrigger>
          <TabsTrigger value="workflows" className="flex-none">{tr('Generator workflows')}</TabsTrigger>
        </TabsList>
      </Tabs>
    </>
  )
}
