import { Link, useParams, useSearchParams } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { api } from '../api'
import { Button } from '@/components/ui/button'
import { AssetGallery } from '../components/AssetGallery'
import { CreateHub } from '../components/CreateHub'
import { GeneratePanel } from '../components/GeneratePanel'
import { StyleSettings } from '../components/StyleSettings'
import { JobList } from '../components/JobList'
import { RefinePanel } from '../components/RefinePanel'
import { NsfwBadge } from '../components/Nsfw'
import { ChatPanel } from '../components/ChatPanel'
import { PageBar } from '../components/PageHeader'
import { ErrorState, LoadingState } from '../components/PageState'
import { placeOf } from '../tools'
import { tr } from '@/core/i18n'

const OLD_TABS: Record<string, string> = { gerar: 'generate', refinar: 'refine', estilo: 'style' } // links from before the internationalization

/** The sections of a project; the sidebar moves between them (AppNav). */
export default function ProjectPage() {
  const { project = '', tab: param = 'assets' } = useParams()
  const tab = OLD_TABS[param] ?? param
  const [search] = useSearchParams()
  const folder = search.get('f')
  const q = useQuery({ queryKey: ['project', project], queryFn: () => api.project(project) })
  const p = q.data

  if (q.isError) return <ErrorState error={q.error} back={{ to: '/', label: tr('Projects') }} retry={() => q.refetch()} />
  if (!p) return <LoadingState label={tr('Opening project…')} />
  if (tab === 'create') return <CreateHub project={p} />

  const home = { to: `/p/${project}`, label: p.name }
  const create = { to: `/p/${project}/create`, label: tr('Create') }
  const section = {
    chat: { title: tr('Assistant'), crumbs: [home], body: <ChatPanel project={p} /> },
    generate: { title: placeOf(search.get('pipeline')), crumbs: [home, create], body: <GeneratePanel project={p} /> },
    refine: { title: tr('Guided generation'), crumbs: [home, create], body: <RefinePanel project={p} /> },
    style: { title: tr('Style'), crumbs: [home], body: <div className="h-full overflow-auto"><StyleSettings project={p} /></div> },
    jobs: { title: tr('Activity'), crumbs: [home], body: <div className="h-full overflow-auto p-4 md:p-6"><JobList project={p.slug} /></div> },
  }[tab]

  return (
    <div className="flex h-full flex-col">
      {section ? (
        <PageBar crumbs={section.crumbs} title={<>{section.title} <NsfwBadge project={p} /></>} />
      ) : (
        <PageBar title={<>{p.name} <NsfwBadge project={p} /></>}
          actions={<Button nativeButton={false} render={<Link to={create.to + (folder && folder !== '/' ? `?folder=${encodeURIComponent(folder)}` : '')} />}><Plus />{' '}{tr('Create')}</Button>} />
      )}
      <div className="min-h-0 flex-1">{section ? section.body : <AssetGallery project={p} />}</div>
    </div>
  )
}
