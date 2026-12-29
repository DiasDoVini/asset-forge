import { useEffect, useRef } from 'react'
import { Route, Routes, useLocation, useNavigate } from 'react-router'
import { SoulDetailPage, SoulsPage } from './pages/SoulsPage'
import { toast } from 'sonner'
import { onForgeEvent, useForgeEvents } from './events'
import { pipelineTitle } from './i18n/pipelines'
import { allRoutes } from './registry'
import HomePage from './pages/HomePage'
import ProjectPage from './pages/ProjectPage'
import AssetPage from './pages/AssetPage'
import JobsPage from './pages/JobsPage'
import OptionsPage from './pages/OptionsPage'
import SetupPage from './pages/SetupPage'
import WorkflowsPage from './pages/WorkflowsPage'
import { MobileBar, Sidebar } from './components/AppNav'
import { ErrorState } from './components/PageState'
import { tr } from '@/core/i18n'

/** Notifies when a UI job finishes (with a shortcut to the result), on any screen. */
function useJobToasts() {
  const nav = useNavigate()
  const loc = useLocation()
  const seen = useRef(new Set<string>())
  useEffect(
    () =>
      onForgeEvent((e) => {
        if (e.type !== 'job' || e.job.source === 'chat') return   // the chat shows the result in the conversation
        const j = e.job
        if (j.status === 'queued' || j.status === 'running') {
          seen.current.add(j.id)
          return
        }
        if (!seen.current.delete(j.id)) return
        const title = pipelineTitle(j.request.pipeline)
        if (j.status === 'done' && j.result) {
          const [slug, v] = j.result.split('@v')
          const to = `/p/${j.request.project}/a/${slug}/${parseInt(v, 10)}`
          if (loc.pathname.startsWith(`/p/${j.request.project}/a/${slug}`)) return
          toast.success(tr('Done: {title}', { title }), { description: j.result, action: { label: tr('Open'), onClick: () => nav(to) } })
        } else if (j.status === 'error') {
          toast.error(tr('Failed: {title}', { title }), { description: (j.error ?? '').slice(0, 160), action: { label: tr('View'), onClick: () => nav('/jobs') } })
        }
      }),
    [nav, loc.pathname],
  )
}

export default function App() {
  useForgeEvents()
  useJobToasts()
  return (
    <div className="flex h-svh flex-col overflow-hidden md:flex-row">
      <Sidebar />
      <MobileBar />
      <main className="min-h-0 min-w-0 flex-1 overflow-hidden">
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="/options" element={<OptionsPage />} />
          <Route path="/setup" element={<SetupPage />} />
          <Route path="/workflows" element={<WorkflowsPage />} />
          <Route path="/souls" element={<SoulsPage />} />
          <Route path="/souls/:soul" element={<SoulDetailPage />} />
          <Route path="/p/:project" element={<ProjectPage />} />
          <Route path="/p/:project/:tab" element={<ProjectPage />} />
          <Route path="/p/:project/a/:asset" element={<AssetPage />} />
          <Route path="/p/:project/a/:asset/:version" element={<AssetPage />} />
          {allRoutes().map((r) => (
            <Route key={r.path} path={r.path} element={r.element} />
          ))}
          <Route path="*" element={<ErrorState error={tr('Page not found.')} back={{ to: '/', label: tr('Projects') }} />} />
        </Routes>
      </main>
    </div>
  )
}
