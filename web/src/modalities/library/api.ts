// Types and calls of the asset library (forge_core/library_server.py).
import { req } from '@/core/api'
import { tr } from '@/core/i18n'

export type Use = 'open' | 'credit' | 'restricted' | 'noncommercial' | 'unknown'
export type License = { id: string; name: string; url: string; note: string; use: Use; attribution: boolean }
export type ItemType = 'model' | 'material' | 'hdri' | 'pack' | 'sound' | 'image'

export type LibraryItem = {
  id: string; type: ItemType; title: string; author: string; url: string; style: string; tags: string[]; description: string; provider: string
  group: string; license: License; thumb: string | null; pack_picture: boolean; previewable: boolean; count: number; polygons: number; size_mm: number[]
}
export type LibraryDetail = LibraryItem & { default_variant: string; variants: { id: string; label: string; size: number; files: number }[] }
export type SearchResult = { items: LibraryItem[]; total: number; more: boolean; errors: Record<string, string>; offset: number; limit: number }

export type Provider = {
  id: string; title: string; home: string; description: string; license: License; credit: string; types: ItemType[]; styles: string[]
  groups: { id: string; title: string; count?: number; description?: string }[]
}
export type HandSource = { id: string; title: string; home: string; description: string; why: string; license: License; types: ItemType[]; styles: string[] }
export type Collection = { id: string; title: string; description: string; style: string; style_prompt: string; cover: string; sources: string[] }
export type Sources = { search: Provider[]; import: HandSource[]; collections: Collection[]; licenses: License[] }

export type Inspected = {
  file: string; path: string; source: string; title: string; author: string; license: string; url: string
  groups: { type: ItemType; count: number; samples: string[]; default: boolean }[]
}

export type Flag = 'noncommercial' | 'unknown' | 'credit' | 'restricted'
export type LicenseRow = {
  ref: string; slug: string; version: number; name: string; modality: string; kind: string; folder: string; own: boolean; preview_url: string | null; flags: Flag[]
  sources: { title: string; author: string; license: string; license_name: string; license_url: string; url: string; use: Use; note: string; provider: string }[]
  ai: { model: string; license: string; use: Use; note: string; url: string }[]
}
export type LicenseReport = { assets: LicenseRow[]; counts: Record<Flag | 'third_party' | 'ai' | 'total', number>; warnings: string[] }

export type Filters = { q: string; type: string; style: string; source: string; collection: string }

const enc = encodeURIComponent
/** Ids look like "kaykit:dungeon/chest": the slash stays in the path. */
const path = (id: string) => id.split('/').map(enc).join('/')

export const PAGE = 24
export const searchParams = (f: Filters, offset: number) =>
  new URLSearchParams(Object.entries({ ...f, q: f.q.trim(), offset: offset ? String(offset) : '', limit: String(PAGE) }).filter(([, v]) => v))

export const libraryApi = {
  sources: () => req<Sources>('GET', '/api/library/sources'),
  search: (f: Filters, offset = 0) => req<SearchResult>('GET', `/api/library/search?${searchParams(f, offset)}`),
  item: (id: string) => req<LibraryDetail>('GET', `/api/library/items/${path(id)}`),
  previewUrl: (id: string) => `/api/library/preview/${path(id)}`,
  cache: () => req<{ path: string; bytes: number; files: number }>('GET', '/api/library/cache'),
  clearCache: () => req<{ freed: number }>('DELETE', '/api/library/cache'),
  inspect: (project: string, file: string) => req<Inspected>('POST', `/api/projects/${enc(project)}/library/inspect`, { path: file }),
  licenses: (project: string) => req<LicenseReport>('GET', `/api/projects/${enc(project)}/licenses`),
  creditsUrl: (project: string, format: 'md' | 'txt') => `/api/projects/${enc(project)}/licenses/credits?format=${format}`,
  setSource: (project: string, ref: string, body: { title: string; author: string; license: string; url: string; license_name?: string }) =>
    req('PUT', `/api/projects/${enc(project)}/licenses/${enc(ref)}`, body),
}

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
export const TYPE_LABEL: Record<ItemType, string> = {
  model: capital(tr('3D model')), material: tr('Material'), hdri: tr('Sky (HDRI)'), pack: tr('Pack'), sound: tr('Sound'), image: tr('Image'),
}
export const STYLE_LABEL: Record<string, string> = { lowpoly: 'Low poly', realistic: tr('Realistic'), pixel: 'Pixel art', other: tr('Other') }

/** "0.56 × 0.56 × 0.88 m" */
export function dimensions(mm: number[]): string {
  if (!mm.length) return ''
  const small = Math.max(...mm) < 1000
  return `${mm.map((x) => (small ? x / 10 : x / 1000).toFixed(small ? 0 : 2)).join(' × ')} ${small ? 'cm' : 'm'}`
}
