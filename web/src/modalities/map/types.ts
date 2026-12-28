// Map document (asset-forge-map/1) and the map editor's HTTP API. Mirrors packages/forge_map/src/forge_map/doc.py.
export type Point = [number, number]

export type TerrainOp = {
  type: 'raise' | 'lower' | 'flatten' | 'smooth' | 'ramp'
  points: Point[]
  radius: number
  strength: number
  height?: number | null // flatten
  height_from?: number | null // ramp: 0..1 at the first point (empty = the ground there)
  height_to?: number | null // ramp: 0..1 at the last point
  feather?: number | null // ramp: meters of soft edge outside its width
}
export type Terrain = {
  resolution: number
  height_scale: number
  generator: 'flat' | 'hills' | 'mountains' | 'island' | 'valley' | 'plateaus'
  base: number
  relief: number
  feature_size: number
  water_level: number | null
  erosion: number
  ops: TerrainOp[]
  symmetry?: 'none' | 'point' | 'mirror_x' // of the generated hills
  canvas?: [number, number, number, number] | null // x, y, width, length the hills and the symmetry were made for (empty = the map)
}
export type MaterialRule = { height_min?: number | null; height_max?: number | null; slope_min?: number | null; slope_max?: number | null; noise: number; coverage: number }
export type Material = {
  id: string
  name: string
  preset: string
  color: string | null
  color2: string | null
  texture: string | null
  variants?: string[] // other textures made for it, to choose from
  tiling: number
  roughness: number
  rule: MaterialRule | null
  prompt: string
}
export type PaintStroke = { material: string; points: Point[]; radius: number; strength: number }
export const PATH_KINDS = ['lane', 'road', 'trail', 'river', 'stream', 'wall', 'fence'] as const
export type PathKind = (typeof PATH_KINDS)[number]
/** A stretch of a river, from `at` (0..1 of its length) to the next: its own size, and a waterfall where it starts. */
export type RiverSection = { at: number; width: number | null; depth: number | null; drop: number }
export type MapPath = {
  id: string
  name: string
  kind: PathKind
  points: Point[]
  width: number
  material: string | null
  flatten: boolean
  carve: number
  height?: number // wall: meters the terrain rises along the line
  // rivers: `carve` is the depth (absent in documents from before they existed)
  bank?: number
  sections?: RiverSection[]
  fords?: boolean
  water_material?: string | null
  water_opacity?: number
  flow?: number
  closed: boolean
  smooth: boolean
  team: string | null
  layer: string
}
export const REGION_KINDS = ['base', 'jungle', 'lane', 'river', 'water', 'forest', 'town', 'plaza', 'brush', 'spawn', 'objective', 'exclusion', 'custom'] as const
export type RegionKind = (typeof REGION_KINDS)[number]
export type Region = {
  id: string
  name: string
  kind: RegionKind
  polygon: Point[]
  material: string | null
  height: number | null
  feather: number
  // water: absent in documents from before they existed
  depth?: number
  bank?: number
  water_material?: string | null
  water_opacity?: number
  team: string | null
  layer: string
}
export type MapObject = {
  id: string
  name: string
  kind: string
  asset: string | null
  x: number
  y: number
  z: number
  rotation: number
  scale: number
  radius: number | null
  team: string | null
  layer: string
  props: Record<string, unknown>
  on?: string | null // island, bridge or tunnel it stands on (empty = the ground)
}
export type ScatterItem = { kind: string; asset: string | null; weight: number; scale_min: number; scale_max: number; radius: number | null }
export type ScatterRule = {
  id: string
  name: string
  items: ScatterItem[]
  density: number
  min_distance: number
  regions: string[]
  exclude_regions: string[]
  materials: string[]
  height_min: number | null
  height_max: number | null
  slope_max: number | null
  path_distance_min: number | null
  path_distance_max: number | null
  paths: string[]
  object_distance_min: number
  mode: 'area' | 'along_path' | 'falls'
  avoid_water: boolean
  align_to_path: boolean
  seed: number
  enabled: boolean
  layer: string
  on?: string[] // island ids or 'islands': fills the tops of floating islands instead of the ground
}
/** A floating island: a walkable top over a rock underside. */
export type Island = {
  id: string
  name: string
  polygon: Point[]
  altitude: number | null // meters of the top; null = just above the highest ground below it
  thickness: number
  relief: number
  roughness: number
  smooth: boolean
  material: string | null
  side_material: string | null
  seed: number
  team: string | null
  layer: string
}
export type Bridge = { id: string; name: string; points: Point[]; width: number; sag: number; rails: boolean; material: string | null; layer: string }
export type Tunnel = {
  id: string
  name: string
  points: Point[]
  width: number
  height: number
  cover: number
  max_slope: number
  smooth: boolean
  material: string | null
  wall_material: string | null
  layer: string
}
/** A circle of the shrinking safe area of a battle royale. */
export type Zone = { x: number; y: number; radius: number; wait: number; shrink: number; damage: number }
/** A terrain of the tile layer, keyed by one character of `TileLayer.grid`. */
export type TileTerrain = { id: string; name: string; material: string | null; color: string | null }
/** Square-cell terrain grid, auto-tiled by the server (corner/Wang tiles). Rows top to bottom, one char per cell, '.' = none. */
export type TileLayer = { cell: number; terrains: TileTerrain[]; grid: string[]; layer: string }
export type Layer = { id: string; name: string; visible: boolean; locked: boolean }
export type Team = { id: string; name: string; color: string }
export type Look = {
  tint: string
  ambient: number
  sun_azimuth: number
  sun_altitude: number
  relief: number
  vignette: number
  glow: number
  water_color: string
  colors: Record<string, string>
}
export type OutlineShape = 'rectangle' | 'circle' | 'triangle' | 'polygon' | 'ring' | 'custom'
/** A closed line in shares (0..1) of the map's width and length. */
export type OutlineRing = { points: Point[]; smooth: boolean }
/** The shape of the map seen from above (see shape.ts). */
export type Outline = { shape: OutlineShape; sides: number; angle: number; hole: number; rings: OutlineRing[]; source: string }
export type BodyKind = 'none' | 'plate' | 'block' | 'floating'
/** What is under the ground, and what is around the map. */
export type MapBody = { kind: BodyKind; thickness: number | null; material: string | null; bottom_material: string | null; around: 'void' | 'water'; spill: boolean }
/** An outline found in a picture, a drawing or a catalog. `ratio`: width divided by length. */
export type Traced = { outline: Outline; ratio: number; mode: string; points: number; pieces: number; holes: number }
export type TraceSource = { data?: string; name?: string; asset?: string; ready?: string }
export type TraceOptions = { mode: 'auto' | 'alpha' | 'background' | 'dark' | 'light'; tolerance: number; detail: number; smooth: boolean; holes: boolean; min_piece: number }
export type ReadyOutlines = { installed: boolean; size: number; license: string; entries: { id: string; title: string; group: string }[] }
export type ShapeInfo = { shape: OutlineShape; area_m2: number; pieces: number; body: BodyKind; thickness_m: number | null; outside: Record<string, string[]> }
export type MapDoc = {
  format: string
  name: string
  size: [number, number]
  // absent in documents from before they existed
  outline?: Outline | null
  body?: MapBody | null
  seed: number
  theme: string
  theme_preset: string | null
  template: string | null
  terrain: Terrain
  materials: Material[]
  paint: PaintStroke[]
  paths: MapPath[]
  regions: Region[]
  objects: MapObject[]
  scatter: ScatterRule[]
  tiles?: TileLayer | null // absent in documents from before tile layers
  // absent in documents from before they existed
  islands?: Island[]
  bridges?: Bridge[]
  tunnels?: Tunnel[]
  zones?: Zone[]
  layers: Layer[]
  teams: Team[]
  look: Look
  meta: Record<string, unknown>
}

export type Kind = { id: string; title: string; category: string; radius: number; height: number; shape: string; icon: string; color: string; blocks: boolean }
export type TemplateInfo = { id: string; title: string; description: string; default_size: number; min_size?: number; follows_outline?: boolean; lanes: number[]; options: { id: string; title: string; choices: { id: string; title: string }[] }[] }
export type ThemeInfo = { id: string; title: string; description: string }
export type MapCatalog = {
  templates: TemplateInfo[]
  themes: ThemeInfo[]
  kinds: Kind[]
  materials: { id: string; title: string; color: string; color2: string }[]
  fill_presets: { id: string; title: string; keywords: string[] }[]
  shapes: { id: OutlineShape; title: string }[]
  bodies: { id: BodyKind; title: string }[]
}
export type ScatterInstance = { rule: string; kind: string; asset: string | null; x: number; y: number; rotation: number; scale: number; radius: number; on?: string | null }
export type MapCheck = { id: string; ok: boolean; message: string; level: 'error' | 'warning' | 'info' }
export type MapReport = { ok: boolean; checks: MapCheck[]; stats: Record<string, unknown> }
export type Evaluation = { image: string; width: number; height: number; scatter: ScatterInstance[]; height_range_m: number; report?: MapReport }
/** Meshes and surfaces of the islands, bridges and tunnels, as the server sends them (arrays in base64). */
export type VolumesData = {
  volumes: { id: string; kind: 'island' | 'bridge' | 'tunnel' | 'body'; layer: string; parts: { material: string | null; role: string; color: string; position: string; normal: string; uv: string; index: string }[] }[]
  islands: { id: string; x0: number; y0: number; cell: number; rows: number; cols: number; altitude: number; bottom: number; top: string; edge: string }[]
  bridges: { id: string; width: number; line: [number, number, number][] }[]
  tunnels: { id: string; width: number; height: number; roof: [number, number] | null; line: [number, number, number][]; s: number[] }[]
  holes: [number, number][] // terrain cells (row, column) left out at the tunnel mouths
}
/** Rivers, waterfalls and lakes as the server makes them (arrays in base64, v grows along the flow). */
export type WaterData = {
  bodies: { id: string; kind: 'river' | 'lake' | 'sea'; opacity: number; flow: number; parts: { material: string; role: 'water' | 'fall'; position: string; normal: string; uv: string; index: string }[] }[]
  materials: Record<string, { albedo_url: string; normal_url: string; tiling: number; roughness: number; glow: boolean }>
  level: { rows: number; cols: number; step: number; data: string } | null
  rivers: { id: string; reversed: boolean; missing: number; length: number; depth: number; falls: { x: number; y: number; height: number }[] }[]
  lakes: { id: string; missing: number; level: number }[]
}
export type FillPlan = { rules: ScatterRule[]; look: Partial<Look> | null; notes: string[] }
type KitJob = { pipeline: string; asset: string; folder: string; category: string; params: Record<string, unknown> }
/** One 3D model the map needs: a picture to approve first (`concept`), then the model made from it. */
export type KitItem = {
  id: string
  kind: string
  team: string | null
  title: string
  count: number
  asset: string
  depends_on: string | null // its picture is an edit of that item's picture
  concept: KitJob
  model: KitJob
  concept_ref: string | null
  concept_url: string | null
  model_ref: string | null
  model_url: string | null
}
export type AssetJob = {
  id: string
  kind: string
  team: string | null
  title: string
  count: number
  target: '2d' | '3d'
  pipeline: string
  asset: string
  folder: string
  category: string
  params: Record<string, unknown>
  depends_on: string | null
}
export type ModelKit = { id: string; title: string; description: string; project: string; license: string; license_url: string; author: string; source: string; size: number; pack: boolean; installed: boolean; kinds: string[] }
export type ResolvedRef = { project: string; slug: string; version: number; modality: string; kind: string; name: string; is_3d: boolean; preview_url: string | null; image_url: string | null; top_url?: string | null; top_radius?: number | null; mesh_url: string | null; lod_urls?: string[]; lods_pending?: boolean }

async function req<T>(method: string, url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const r = await fetch(url, { method, signal, body: body === undefined ? undefined : JSON.stringify(body), headers: body === undefined ? undefined : { 'Content-Type': 'application/json' } })
  if (!r.ok) {
    let msg = r.statusText
    try {
      const j = await r.json()
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j)
    } catch {
      /* non-JSON body */
    }
    throw new Error(msg)
  }
  return r.json() as Promise<T>
}

const enc = encodeURIComponent

export const mapApi = {
  catalog: () => req<MapCatalog>('GET', '/api/map/catalog'),
  template: (project: string, body: { template: string; theme: string; size?: number | null; seed?: number; lanes?: number | null; options?: Record<string, string>; density?: number; use_palette?: boolean; kit?: string; length?: number | null; outline?: Outline | null; body?: Partial<MapBody> | null }) =>
    req<{ doc: MapDoc }>('POST', `/api/projects/${enc(project)}/map/template`, body),
  trace: (project: string, source: TraceSource, options: TraceOptions, signal?: AbortSignal) =>
    req<Traced>('POST', `/api/projects/${enc(project)}/map/outline/trace`, { ...source, ...options }, signal),
  readyOutlines: (project: string) => req<ReadyOutlines>('GET', `/api/projects/${enc(project)}/map/outline/ready`),
  /** The document with another shape, body or size (not saved), and what falls outside. */
  reshape: (project: string, doc: MapDoc, change: { outline?: Outline | null; body?: Partial<MapBody> | null; size?: [number, number]; keep?: 'place' | 'stretch'; remove_outside?: boolean }) =>
    req<{ doc: MapDoc; info: ShapeInfo }>('POST', `/api/projects/${enc(project)}/map/shape`, { doc, ...change }),
  kits: (project: string) => req<ModelKit[]>('GET', `/api/projects/${enc(project)}/map/kits`),
  useKit: (project: string, doc: MapDoc, kit: string, overwrite = false) =>
    req<{ doc: MapDoc; count: number }>('POST', `/api/projects/${enc(project)}/map/kit`, { doc, kit, overwrite }),
  evaluate: (project: string, doc: MapDoc, size = 1024, signal?: AbortSignal, map?: string | null) =>
    req<Evaluation>('POST', `/api/projects/${enc(project)}/map/evaluate`, { doc, size, map }, signal),
  volumes: (project: string, doc: MapDoc, signal?: AbortSignal) =>
    req<VolumesData>('POST', `/api/projects/${enc(project)}/map/volumes`, { doc }, signal),
  water: (project: string, doc: MapDoc, map?: string | null, signal?: AbortSignal) =>
    req<WaterData>('POST', `/api/projects/${enc(project)}/map/water`, { doc, map }, signal),
  fillPlan: (project: string, doc: MapDoc, prompt: string, replace = false, use_llm = false) =>
    req<{ plan: FillPlan; doc: MapDoc }>('POST', `/api/projects/${enc(project)}/map/fill-plan`, { doc, prompt, replace, use_llm }),
  assetPlan: (project: string, doc: MapDoc, target: 'auto' | '2d' | '3d' = 'auto', kinds?: string[]) =>
    req<{ souls: boolean; needed: Record<string, number>; jobs: AssetJob[] }>('POST', `/api/projects/${enc(project)}/map/asset-plan`, { doc, target, kinds }),
  kitPlan: (project: string, doc: MapDoc) => req<{ items: KitItem[] }>('POST', `/api/projects/${enc(project)}/map/kit-plan`, { doc }),
  resolve: (project: string, refs: string[]) => req<Record<string, ResolvedRef | null>>('POST', `/api/projects/${enc(project)}/map/resolve`, { refs }),
  swatchUrl: (preset: string, color?: string | null, color2?: string | null) => {
    const q = new URLSearchParams({ size: '64' })
    if (color) q.set('color', color)
    if (color2) q.set('color2', color2)
    return `/api/map/material/${enc(preset)}.png?${q}`
  },
}

/** Asset references of the document (objects and scatter items), for previews. */
export function docRefs(doc: MapDoc): string[] {
  const s = new Set<string>()
  for (const o of doc.objects) if (o.asset) s.add(o.asset)
  for (const r of doc.scatter) for (const it of r.items) if (it.asset) s.add(it.asset)
  return [...s]
}
