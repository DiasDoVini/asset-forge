// 3D view of a map asset: the version's document and scatter in the shared 3D scene (HD splat terrain, water,
// generated models or stand-ins, orbit / top / walk-fly cameras). Editing in 3D lives in the map editor.
import { useQuery } from '@tanstack/react-query'
import type { AssetVersion } from '@/core/api'
import { tr } from '@/core/i18n'
import { MapScene } from './scene3d/MapScene'
import type { Instance } from './scene3d/props'
import type { MapDoc } from './types'

export function Map3DView({ asset, project }: { asset: AssetVersion; project: string }) {
  const file = (p: string) => asset.files.find((f) => f.path === p)
  const docUrl = file('map.json')?.url
  const scatterUrl = file('scatter.json')?.url
  const docQ = useQuery({
    queryKey: ['map-doc', asset.ref],
    queryFn: async () => (await (await fetch(docUrl!)).json()) as MapDoc,
    enabled: !!docUrl,
  })
  const scatterQ = useQuery({
    queryKey: ['map-scatter', asset.ref],
    queryFn: async () => (await (await fetch(scatterUrl!)).json()) as Instance[],
    enabled: !!scatterUrl,
  })
  if (!docUrl) return <p className="p-4 text-sm text-muted-foreground">{tr('No 3D terrain in this version.')}</p>
  if (!docQ.data) return null
  return <MapScene project={project} doc={docQ.data} mapRef={asset.ref} scatter={scatterQ.data ?? []} />
}
