import { useNavigate, useParams } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { AssetGallery } from '../components/AssetGallery'
import { GeneratePanel } from '../components/GeneratePanel'
import { StyleSettings } from '../components/StyleSettings'
import { JobList } from '../components/JobList'
import { RefinePanel } from '../components/RefinePanel'
import { NsfwBadge } from '../components/Nsfw'
import { ChatPanel } from '../components/ChatPanel'
import { ErrorState, LoadingState } from '../components/PageState'
import { tr } from '@/core/i18n'

const OLD_TABS: Record<string, string> = { gerar: 'generate', refinar: 'refine', estilo: 'style' } // links from before the internationalization
const TABS = ['assets', 'chat', 'generate', 'refine', 'style', 'jobs'] as const

export default function ProjectPage() {
  const { project = '', tab: param = 'assets' } = useParams()
  const tab = OLD_TABS[param] ?? param
  const nav = useNavigate()
  const q = useQuery({ queryKey: ['project', project], queryFn: () => api.project(project) })
  const p = q.data

  if (q.isError) return <ErrorState error={q.error} back={{ to: '/', label: tr('Projects') }} retry={() => q.refetch()} />
  if (!p) return <LoadingState label={tr('Opening project…')} />

  return (
    <Tabs value={TABS.includes(tab as never) ? tab : 'assets'} onValueChange={(v) => nav(`/p/${project}/${v}`)} className="flex h-full flex-col gap-0">
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b px-4 py-3 md:px-6">
        <div className="min-w-0">
          <h1 className="flex items-center gap-2 truncate text-xl font-semibold tracking-tight">{p.name} <NsfwBadge project={p} /></h1>
          <p className="truncate text-xs text-muted-foreground" title={p.style.prompt}>{p.style.prompt || tr('no global style')}</p>
        </div>
        <TabsList className="ml-auto">
          <TabsTrigger value="assets">{tr('Assets')}</TabsTrigger>
          <TabsTrigger value="chat">{tr('Chat')}</TabsTrigger>
          <TabsTrigger value="generate">{tr('Generate')}</TabsTrigger>
          <TabsTrigger value="refine">{tr('Refine')}</TabsTrigger>
          <TabsTrigger value="style">{tr('Style')}</TabsTrigger>
          <TabsTrigger value="jobs">{tr('Jobs')}</TabsTrigger>
        </TabsList>
      </header>
      <TabsContent value="assets" className="min-h-0 flex-1">
        <AssetGallery project={p} />
      </TabsContent>
      <TabsContent value="chat" className="min-h-0 flex-1">
        <ChatPanel project={p} />
      </TabsContent>
      <TabsContent value="generate" className="min-h-0 flex-1">
        <GeneratePanel project={p} />
      </TabsContent>
      <TabsContent value="refine" className="min-h-0 flex-1">
        <RefinePanel project={p} />
      </TabsContent>
      <TabsContent value="style" className="min-h-0 flex-1 overflow-auto">
        <StyleSettings project={p} />
      </TabsContent>
      <TabsContent value="jobs" className="min-h-0 flex-1 overflow-auto p-6">
        <JobList project={p.slug} />
      </TabsContent>
    </Tabs>
  )
}
