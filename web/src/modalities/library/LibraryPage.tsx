import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { api, type Project } from '@/core/api'
import { CreateProjectDialog } from '@/core/components/CreateProjectDialog'
import { PageBody, PageHeader } from '@/core/components/PageHeader'
import { ErrorState, LoadingState } from '@/core/components/PageState'
import { tr } from '@/core/i18n'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { BrowseTab } from './BrowseTab'
import { LicensesTab } from './LicensesTab'
import { PacksTab } from './PacksTab'
import { libraryApi } from './api'

const KEY = 'forge.library.project'

function lastProject(): string {
  try {
    return localStorage.getItem(KEY) ?? ''
  } catch {
    return ''
  }
}

export default function LibraryPage() {
  const [params, setParams] = useSearchParams()
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const sources = useQuery({ queryKey: ['library-sources'], queryFn: libraryApi.sources, staleTime: Infinity })
  const [last, setLast] = useState(lastProject)
  const wanted = params.get('project') ?? last
  const project: Project | undefined = projects.data?.find((p) => p.slug === wanted) ?? projects.data?.[0]
  const tab = params.get('tab') ?? 'browse'

  const patch = (values: Record<string, string>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(values)) if (v) next.set(k, v)
    else next.delete(k)
    setParams(next, { replace: true })
  }
  const choose = (slug: string) => {
    setLast(slug)
    try {
      localStorage.setItem(KEY, slug)
    } catch {
      /* storage unavailable: only for this visit */
    }
    patch({ project: slug })
  }

  return (
    <PageBody wide>
      <PageHeader
        title={tr('Asset library')}
        description={tr('Free, ready-made models, materials and skies. What you add becomes an ordinary asset of the project, with its source and license recorded.')}
        actions={projects.data && (project ? (
          <label className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground">{tr('Add to')}</span>
            <NativeSelect aria-label={tr('Project')} value={project.slug} onChange={(e) => choose(e.target.value)} wrapperClassName="max-w-56">
              {projects.data.map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
            </NativeSelect>
          </label>
        ) : <CreateProjectDialog trigger={<Button size="sm">{tr('New project')}</Button>} />)}
      />
      {sources.isError && <ErrorState error={sources.error} retry={() => sources.refetch()} />}
      {sources.isLoading && <LoadingState />}
      {sources.data && (
        <Tabs value={tab} onValueChange={(v) => patch({ tab: v === 'browse' ? '' : String(v) })}>
          <TabsList className="mb-4 max-w-full overflow-x-auto overflow-y-hidden">
            <TabsTrigger value="browse">{tr('Browse')}</TabsTrigger>
            <TabsTrigger value="packs">{tr('Import a pack')}</TabsTrigger>
            <TabsTrigger value="licenses">{tr('Licenses and credits')}</TabsTrigger>
          </TabsList>
          <TabsContent value="browse"><BrowseTab sources={sources.data} project={project} params={params} patch={patch} /></TabsContent>
          <TabsContent value="packs"><PacksTab sources={sources.data} project={project} /></TabsContent>
          <TabsContent value="licenses"><LicensesTab sources={sources.data} project={project} /></TabsContent>
        </Tabs>
      )}
    </PageBody>
  )
}
