// Client of the connected tools (forge_core/bridge_server.py): Unreal, Blender and the rigging tools.
import { req, type JsonSchema } from './api'

export type UnrealProject = {
  path: string; name: string; missing: boolean; engine: string | null; engine_installed: boolean
  open?: boolean; live?: boolean; remote_execution?: boolean
}
export type HandTool = { id: string; title: string; url: string; description: string; steps: string[]; app: string | null; needs_app: boolean }
export type BridgeStatus = {
  unreal: { engines: { version: string; full: string; dir: string }[]; projects: UnrealProject[] }
  blender: { path: string; version: string; source: string; supported: boolean } | null
  tools: HandTool[]
  watched: string[]
  suggested_folder: string | null
}
export type SendItem = { ref: string; ok: boolean; error?: string | null; warnings?: string[]; assets: { path: string; class: string; role: string }[] }
export type SendTask = {
  id: string; title: string; status: 'queued' | 'running' | 'done' | 'error' | 'cancelled'; message: string; log: string[]
  result: { name: string; ok: boolean; items: SendItem[] } | null
}
export type Returned = { file: string; name: string; size: number; at: number; ref: string; slug: string; tool: string }
export type HandOff = { id: string; ref: string; slug: string; tool: string; at: number; file: string; folder: string; return: string }
type Ref = { ref: string; slug: string; version: number }

const p = (project: string) => `/api/projects/${encodeURIComponent(project)}/bridge`

export const bridge = {
  status: () => req<BridgeStatus>('GET', '/api/bridge'),
  unrealOptions: () => req<JsonSchema>('GET', '/api/bridge/unreal/options'),
  addEngine: (path: string) => req<unknown>('POST', '/api/bridge/unreal/engines', { path }),
  addProject: (path: string) => req<UnrealProject>('POST', '/api/bridge/unreal/projects', { path }),
  removeProject: (path: string) => req<unknown>('DELETE', `/api/bridge/unreal/projects?path=${encodeURIComponent(path)}`),
  setLive: (path: string, live: boolean) => req<UnrealProject>('PUT', '/api/bridge/unreal/live', { path, live }),
  openProject: (path: string) => req<unknown>('POST', '/api/bridge/unreal/open', { path }),
  send: (project: string, refs: string[], uproject: string, options: Record<string, unknown>) =>
    req<SendTask>('POST', `${p(project)}/unreal/send`, { refs, uproject, options }),
  task: (id: string) => req<SendTask>('GET', `/api/bridge/tasks/${id}`),
  cancel: (id: string) => req<unknown>('POST', `/api/bridge/tasks/${id}/cancel`),
  setBlender: (path: string) => req<BridgeStatus['blender']>('PUT', '/api/bridge/blender', { path }),
  openBlender: (project: string, ref: string) => req<{ blend: string }>('POST', `${p(project)}/blender/open`, { ref }),
  blenderReturned: (project: string, slug: string) =>
    req<{ file: string; at: number }[]>('GET', `${p(project)}/blender/returned?slug=${encodeURIComponent(slug)}`),
  bringBack: (project: string, ref: string) => req<Ref>('POST', `${p(project)}/blender/bring-back`, { ref }),
  setWatched: (folders: string[]) => req<string[]>('PUT', '/api/bridge/watched', { folders }),
  handOff: (project: string, ref: string, tool: string) => req<HandOff & { steps: string[] }>('POST', `${p(project)}/hand-off`, { ref, tool }),
  inbox: (project: string) => req<{ open: HandOff[]; files: Returned[] }>('GET', `${p(project)}/inbox`),
  attach: (project: string, file: string, slug: string, options: Record<string, unknown>) =>
    req<Ref>('POST', `${p(project)}/inbox/attach`, { file, slug, options }),
  dismiss: (project: string, file: string) => req<unknown>('POST', `${p(project)}/inbox/dismiss`, { file }),
}

/** Unreal import options that make sense for each type of asset. */
export function optionsFor(asset: { modality: string; kind: string }): string[] {
  if (asset.modality === '3d') {
    return asset.kind === 'animation' ? ['character', 'ik_rig', 'scale', 'mannequin_animations'] : ['collision', 'nanite', 'lods', 'scale']
  }
  if (asset.modality === 'audio') return ['loop_sound']
  if (asset.modality === 'vfx') return ['flipbook_frames']
  return ['pixels_per_unit']
}
