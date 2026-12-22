// "map" modality: top-down game maps (terrain, materials, paths, regions, objects, rule-based scatter), edited in the
// browser and exported to Godot, Unity, Unreal and Tiled by the server.
import { Link } from 'react-router'
import { Map as MapIcon, MapPlus } from 'lucide-react'
import { registerModality } from '@/core/registry'
import { Button } from '@/components/ui/button'
import { tr } from '@/core/i18n'
import { EditMapPage, MapEditorTab, MapReportPanel, MapViewer } from './MapViewer'
import { NewMapPage } from './NewMapPage'

registerModality({
  name: 'map',
  title: tr('Maps'),
  icon: MapIcon,
  viewers: [{ id: 'map', match: (f) => f.role === 'primary' && f.path === 'map.json', component: MapViewer, priority: 30 }],
  panels: [
    { id: 'map-edit', title: tr('Edit map'), placement: 'tab', component: MapEditorTab, when: (a) => a.modality === 'map' },
    { id: 'map-report', title: tr('Validators'), placement: 'inspector', component: MapReportPanel, when: (a) => a.modality === 'map' },
  ],
  routes: [
    { path: '/p/:project/map/new', element: <NewMapPage /> },
    { path: '/p/:project/map/edit/:asset', element: <EditMapPage /> },
    { path: '/p/:project/map/edit/:asset/:version', element: <EditMapPage /> },
  ],
})

/** Button that opens the map generator/editor to create a new map. */
export function NewMapButton({ project, folder, size = 'sm', variant = 'outline' }: {
  project: string
  folder?: string
  size?: 'sm' | 'default' | 'xs'
  variant?: 'outline' | 'default' | 'secondary' | 'ghost'
}) {
  const qs = folder ? `?folder=${encodeURIComponent(folder)}` : ''
  return (
    <Button size={size} variant={variant} nativeButton={false} render={<Link to={`/p/${encodeURIComponent(project)}/map/new${qs}`} />}>
      <MapPlus />{' '}{tr('New map')}
    </Button>
  )
}
