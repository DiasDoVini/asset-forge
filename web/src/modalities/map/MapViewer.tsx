// Viewer of a map asset (primary file map.json): top-down render (optionally with the navigation overlay nav.png) or
// the 3D terrain, with the validation summary.
// The "Edit map" tab opens the editor on the same document.
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Box, Expand, Footprints, Image as ImageIcon } from 'lucide-react'
import { api, type AssetVersion } from '@/core/api'
import { checker, ImageViewer } from '@/core/components/ImageViewer'
import type { PanelProps, ViewerProps } from '@/core/registry'
import { useJobNav } from '@/core/useJobNav'
import { Button } from '@/components/ui/button'
import { tr } from '@/core/i18n'
import { Map3DView } from './Map3DView'
import { MapEditor } from './MapEditor'
import { ReportPanel } from './panels'
import type { MapDoc, MapReport } from './types'

type Summary = { ok: boolean; errors: number; warnings: number; checks: number } & Record<string, unknown>

export function MapViewer({ asset, project }: ViewerProps) {
  const [mode, setMode] = useState<'top' | '3d'>('top')
  const [showNav, setShowNav] = useState(false)
  const top = asset.files.find((f) => f.path === 'topdown.png')
  const navPng = asset.files.find((f) => f.path === 'nav.png')
  const glb = asset.files.find((f) => f.path === 'terrain.glb')
  const v = asset.extra?.validation as Summary | undefined
  const m = asset.extra?.map as { size?: number[]; objects?: number; scatter?: number; max_height_m?: number; template?: string; theme?: string; nav?: { walkable_ratio?: number; components?: number } } | undefined
  const navOn = mode === 'top' && showNav && !!navPng && !!top
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b px-3 py-1.5 text-xs">
        <Button size="xs" variant={mode === 'top' ? 'secondary' : 'ghost'} onClick={() => setMode('top')}><ImageIcon />{' '}{tr('Top-down')}</Button>
        {glb && <Button size="xs" variant={mode === '3d' ? 'secondary' : 'ghost'} onClick={() => setMode('3d')}><Box />{' '}{tr('3D terrain')}</Button>}
        {navPng && top && mode === 'top' && (
          <Button size="xs" variant={showNav ? 'secondary' : 'ghost'} aria-pressed={showNav} onClick={() => setShowNav(!showNav)}
            title={tr('Show the walkable area (green), blocked cells (red) and water (blue) over the map')}>
            <Footprints />{' '}{tr('Navigation')}
          </Button>
        )}
        {navOn && m?.nav?.walkable_ratio !== undefined && (
          <span className="text-muted-foreground">{tr('{percent}% walkable · {count} regions', { percent: Math.round(m.nav.walkable_ratio * 100), count: m.nav.components ?? 0 })}</span>
        )}
        {m?.size && <span className="text-muted-foreground">{m.size[0]}×{m.size[1]} m · {tr('{objects} objects · {scatter} scattered', { objects: m.objects ?? 0, scatter: m.scatter ?? 0 })}</span>}
        {v && (
          <span className={v.ok ? 'ml-auto text-emerald-500' : 'ml-auto text-destructive'}>
            {v.ok ? tr('Validators pass ({count} checks)', { count: v.checks }) : tr('{errors} errors, {warnings} warnings', { errors: v.errors, warnings: v.warnings })}
          </span>
        )}
      </div>
      <div className="min-h-0 flex-1">
        {mode === '3d' && glb ? <Map3DView asset={asset} project={project.slug} />
          : navOn ? <NavOverlay top={top!.url} nav={navPng!.url} alt={asset.name} />
          : top ? <ImageViewer url={top.url} file={top} asset={asset} project={project} />
            : <p className="p-4 text-sm text-muted-foreground">{tr('No render.')}</p>}
      </div>
    </div>
  )
}

/** topdown.png with nav.png (same pixel size) on top at 50% opacity, fitted to the panel. */
function NavOverlay({ top, nav, alt }: { top: string; nav: string; alt: string }) {
  return (
    <div className={`relative h-full min-h-0 ${checker}`}>
      <div className="absolute inset-4">
        <img src={top} alt={alt} draggable={false} className="absolute inset-0 size-full select-none object-contain" />
        <img src={nav} alt={tr('Navigation')} draggable={false}
          className="pointer-events-none absolute inset-0 size-full select-none object-contain opacity-50"
          style={{ imageRendering: 'pixelated' }} />
      </div>
    </div>
  )
}

function useMapDoc(asset: AssetVersion) {
  const src = asset.files.find((f) => f.path === 'map.json')
  return useQuery({
    queryKey: ['map-doc', asset.ref],
    enabled: !!src,
    queryFn: async () => {
      const r = await fetch(src!.url)
      if (!r.ok) throw new Error(`map.json: HTTP ${r.status}`)
      return (await r.json()) as MapDoc
    },
  })
}

const fullPageUrl = (project: string, asset: AssetVersion) => `/p/${encodeURIComponent(project)}/map/edit/${encodeURIComponent(asset.slug)}/${asset.version}`

export function MapEditorTab({ asset, project }: PanelProps) {
  const q = useMapDoc(asset)
  const { submit, busy } = useJobNav(project, tr('Saving map…'))
  if (q.isError) return <p className="p-4 text-sm text-destructive">{String(q.error)}</p>
  if (!q.data) return <p className="p-4 text-sm text-muted-foreground">{tr('loading…')}</p>
  return (
    <MapEditor key={asset.ref} project={project} initial={q.data} saving={busy} compact mapRef={asset.ref}
      onSave={(doc) => submit('map.build', { input_asset: asset.ref, doc })}
      onTextures={(doc, variations) => submit('map.textures', { input_asset: asset.ref, doc, variations }, undefined, tr('Making the textures…'))}
      extraActions={(
        <Button size="icon-sm" variant="ghost" title={tr('Open the editor in full page')} aria-label={tr('Open the editor in full page')} nativeButton={false}
          render={<Link to={fullPageUrl(project.slug, asset)} />}>
          <Expand />
        </Button>
      )} />
  )
}

/** Full-page editor of a saved map: /p/:project/map/edit/:asset/:version. */
export function EditMapPage() {
  const { project = '', asset = '', version } = useParams()
  const p = useQuery({ queryKey: ['project', project], queryFn: () => api.project(project) })
  const versions = useQuery({ queryKey: ['versions', project, asset], queryFn: () => api.versions(project, asset) })
  const av = versions.data?.find((v) => String(v.version) === version) ?? versions.data?.[versions.data.length - 1]
  if (p.isError || versions.isError) return <div className="p-8 text-destructive">{String(p.error ?? versions.error)}</div>
  if (!p.data || !av) return <div className="p-8 text-muted-foreground">{tr('Loading…')}</div>
  return <EditMapInner project={p.data} asset={av} />
}

function EditMapInner({ project, asset }: { project: PanelProps['project']; asset: AssetVersion }) {
  const q = useMapDoc(asset)
  const { submit, busy } = useJobNav(project, tr('Saving map…'))
  if (q.isError) return <p className="p-4 text-sm text-destructive">{String(q.error)}</p>
  if (!q.data) return <p className="p-4 text-sm text-muted-foreground">{tr('loading…')}</p>
  return (
    <div className="flex h-[100dvh] min-h-0 flex-col">
      <div className="flex items-center gap-2 border-b px-3 py-1.5 text-sm">
        <Button size="icon-sm" variant="ghost" aria-label={tr('Back')} nativeButton={false} render={<Link to={`/p/${encodeURIComponent(project.slug)}/a/${encodeURIComponent(asset.slug)}/${asset.version}`} />}><ArrowLeft /></Button>
        <span className="font-medium">{asset.name || asset.slug}</span>
        <span className="font-mono text-xs text-muted-foreground">{asset.ref}</span>
      </div>
      <div className="min-h-0 flex-1">
        <MapEditor key={asset.ref} project={project} initial={q.data} saving={busy} mapRef={asset.ref}
          onSave={(doc) => submit('map.build', { input_asset: asset.ref, doc })}
      onTextures={(doc, variations) => submit('map.textures', { input_asset: asset.ref, doc, variations }, undefined, tr('Making the textures…'))} />
      </div>
    </div>
  )
}

export function MapReportPanel({ asset }: PanelProps) {
  const rep = useQuery({
    queryKey: ['map-report', asset.ref],
    queryFn: async () => {
      const f = asset.files.find((x) => x.path === 'report.json')
      if (!f) return null
      const r = await fetch(f.url)
      return r.ok ? ((await r.json()) as MapReport) : null
    },
  })
  if (rep.data === null) return <p className="text-xs text-muted-foreground">{tr('No validation report.')}</p>
  return <ReportPanel report={rep.data} stale={false} />
}
