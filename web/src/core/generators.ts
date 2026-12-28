// State of the generation servers in words about what works: the sidebar and Home read the same answer.
import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import { tr } from '@/core/i18n'

export function useGenerators() {
  const q = useQuery({ queryKey: ['comfy-instances'], queryFn: api.comfyInstances, refetchInterval: 20_000 })
  const all = q.data ?? []
  const present = all.filter((i) => i.installed || i.ready)
  const ready = (name: string) => all.some((i) => i.name === name && i.ready)
  const warnings: string[] = []
  if (q.data && !ready('desktop')) warnings.push(tr('Images and video are off: start the image generator.'))
  if (q.data && !ready('3d') && !ready('trellis') && present.some((i) => i.name !== 'desktop')) warnings.push(tr('3D creation is off: start one of the 3D generators.'))
  return { data: q.data, total: present.length, up: present.filter((i) => i.ready).length, warnings }
}
