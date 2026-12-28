// Top-down map editor: the server evaluates the document (terrain, materials, scatter, render, validators) and the
// browser draws the editable layers on top. Tools: select/move, place object, draw path, draw region, sculpt terrain,
// paint material, paint tiles (auto-tiled terrain cells), pan. Symmetric editing mirrors objects and strokes (MOBA maps are point-symmetric).
// The 3D view (toolbar 2D/3D) edits the same document in place: select and drag objects over the ground, place
// objects, sculpt and paint with a brush on the terrain, and walk or fly through the map.
import { useCallback, useEffect, useMemo, useRef, useState, useDeferredValue } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Cable, Eye, EyeOff, Grid3x3, Hand, Layers, LayoutGrid, Loader2, Maximize, Mountain, MousePointer2, Paintbrush, PanelRightClose, PanelRightOpen,
  Cloud, CircleDashed, Shapes, Pentagon, Redo2, Save, Spline, Tag, TrainFrontTunnel, Undo2, MapPin, Box, Square,
} from 'lucide-react'
import { toast } from 'sonner'
import type { Project } from '@/core/api'
import { Button } from '@/components/ui/button'
import { NativeSelect } from '@/components/ui/native-select'
import { cn } from '@/lib/utils'
import { tr } from '@/core/i18n'
import { drawMap, objectRadius, type Selection } from './draw'
import {
  blob, clampToMap, fitView, hitTest, insertVertex, islandAt, mirrorFrame, mirrorPoint, mirrorRotation, moveIsland, newId, otherTeam, round2,
  rotationToward, shapePoints, snap, standOn, thinStroke, toWorld, withShape, zoomAt, type ShapeType, type Symmetry, type View,
} from './geometry'
import { useHistory } from './history'
import { AssetsPanel, InspectorPanel, LayersPanel, ReportPanel, ScatterPanel } from './panels'
import { shownName } from './names'
import { ShapeToolbar, useShapeTool } from './ShapeTool'
import { onMap, outlineLines } from './shape'
import { defaultCell, MAX_TILE_BRUSH, paintTiles, TILE_EMPTY, tileTerrains } from './tiles'
import { MapScene, type Edit3D } from './scene3d/MapScene'
import type { SculptMode } from './scene3d/terrain'
import { docRefs, mapApi, PATH_KINDS, REGION_KINDS, type Evaluation, type Bridge, type Island, type Kind, type MapDoc, type MapObject, type PathKind, type Point, type RegionKind, type ResolvedRef, type Tunnel } from './types'

export type Tool = 'select' | 'object' | 'path' | 'region' | 'island' | 'bridge' | 'tunnel' | 'sculpt' | 'paint' | 'tiles' | 'shape' | 'pan'
export type ToolOptions = {
  kind: string
  team: string | null
  pathKind: PathKind
  pathWidth: number
  regionKind: RegionKind
  sculpt: SculptMode
  brush: number
  strength: number
  material: string
  tileTerrain: string // terrain id, or '.' to erase
  tileBrush: number // cells, 1..8
  islandAltitude: number // meters, 0 = just above the ground
  islandPad: boolean // adds a jump pad that throws the hero onto the new island
  bridgeWidth: number
  tunnelWidth: number
  tunnelHeight: number
  symmetry: Symmetry
  snap: number
}

type Drag =
  | { mode: 'pan'; sx: number; sy: number; view: View }
  | { mode: 'move'; ids: string[]; start: Point; orig: Record<string, Point>; mirror: boolean }
  | { mode: 'vertex'; type: ShapeType; id: string; index: number }
  | { mode: 'shape'; type: ShapeType; id: string; start: Point; doc: MapDoc }
  | { mode: 'span'; start: Point; end: Point } // island (center to edge), bridge or tunnel (end to end)
  | { mode: 'stroke'; points: Point[] }
  | { mode: 'tiles'; doc: MapDoc; last: Point }

const TOOLS: { id: Tool; icon: typeof Hand; label: string; key: string }[] = [
  { id: 'select', icon: MousePointer2, label: tr('Select and move (V)'), key: 'v' },
  { id: 'object', icon: MapPin, label: tr('Place object (O)'), key: 'o' },
  { id: 'path', icon: Spline, label: tr('Draw path: lane, road, river, wall (P)'), key: 'p' },
  { id: 'region', icon: Pentagon, label: tr('Draw region: base, jungle, water, exclusion (G)'), key: 'g' },
  { id: 'island', icon: Cloud, label: tr('Floating island: drag from the center to the edge (I)'), key: 'i' },
  { id: 'bridge', icon: Cable, label: tr('Bridge: drag from one end to the other (U)'), key: 'u' },
  { id: 'tunnel', icon: TrainFrontTunnel, label: tr('Tunnel: drag from mouth to mouth, or click a winding route (N)'), key: 'n' },
  { id: 'sculpt', icon: Mountain, label: tr('Sculpt terrain (S)'), key: 's' },
  { id: 'paint', icon: Paintbrush, label: tr('Paint material (B)'), key: 'b' },
  { id: 'tiles', icon: LayoutGrid, label: tr('Paint tiles: auto-tiled terrain cells (T)'), key: 't' },
  { id: 'shape', icon: Shapes, label: tr('Shape of the map: move its points, draw pieces and holes (M)'), key: 'm' },
  { id: 'pan', icon: Hand, label: tr('Pan (H, or middle button / Space)'), key: 'h' },
]

const SIDE_TABS = ['inspector', 'scatter', 'assets', 'report', 'layers'] as const
type SideTab = (typeof SIDE_TABS)[number]
const SIDE_LABEL: Record<SideTab, string> = {
  inspector: tr('Properties'), scatter: tr('Fill'), assets: tr('Assets'), report: tr('Report'), layers: tr('Layers'),
}

export function useMapCatalog() {
  return useQuery({ queryKey: ['map-catalog'], queryFn: mapApi.catalog, staleTime: Infinity })
}

/** Loads the previews of asset references (any project) as images for the canvas. */
function useRefImages(project: string, doc: MapDoc, onLoad: () => void) {
  const refs = useMemo(() => docRefs(doc).sort(), [doc])
  const key = refs.join('|')
  const q = useQuery({ queryKey: ['map-refs', project, key], queryFn: () => mapApi.resolve(project, refs), enabled: refs.length > 0, staleTime: 30_000 })
  const cache = useRef(new Map<string, HTMLImageElement>())
  return useMemo(() => {
    const out = new Map<string, { ref: ResolvedRef; img: HTMLImageElement | null }>()
    for (const [r, info] of Object.entries(q.data ?? {})) {
      if (!info) continue
      const url = info.top_url ?? info.preview_url ?? info.image_url
      let img: HTMLImageElement | null = null
      if (url) {
        img = cache.current.get(url) ?? null
        if (!img) {
          img = new Image()
          img.onload = onLoad
          img.src = url
          cache.current.set(url, img)
        }
      }
      out.set(r, { ref: info, img })
    }
    return out
  }, [q.data, onLoad])
}

const TOOLS_3D: Tool[] = ['select', 'object', 'island', 'bridge', 'tunnel', 'sculpt', 'paint']
const VOLUME_LAYERS: Record<string, string> = { islands: 'Islands', tunnels: 'Tunnels' }

/** `doc` with a layer for its first island or tunnel. */
const withLayer = (doc: MapDoc, id: string): MapDoc =>
  doc.layers.some((l) => l.id === id) ? doc : { ...doc, layers: [...doc.layers, { id, name: VOLUME_LAYERS[id], visible: true, locked: false }] }

export function MapEditor({ project, initial, onSave, onTextures, saving, saveLabel = tr('Save version'), extraActions, compact, mapRef }: {
  project: Project
  mapRef?: string | null // the map version being edited (its file: textures, for the 3D view)
  initial: MapDoc
  onSave: (doc: MapDoc) => void
  /** Saves the map with AI textures for its materials (only for a map that exists). */
  onTextures?: (doc: MapDoc, variations: number) => void
  saving?: boolean
  saveLabel?: string
  extraActions?: React.ReactNode
  compact?: boolean // narrow host (asset page tab): side panel starts closed
}) {
  const catalog = useMapCatalog()
  const kinds = useMemo(() => new Map<string, Kind>((catalog.data?.kinds ?? []).map((k) => [k.id, k])), [catalog.data])
  const hist = useHistory(initial)
  const doc = hist.value
  const [tool, setTool] = useState<Tool>('select')
  const [opts, setOpts] = useState<ToolOptions>(() => ({
    kind: 'tower', team: initial.teams[0]?.id ?? null, pathKind: 'road', pathWidth: 5, regionKind: 'jungle', sculpt: 'raise',
    brush: Math.max(3, initial.size[0] / 40), strength: 0.5, material: initial.materials[0]?.id ?? '', snap: 0,
    tileTerrain: tileTerrains(initial)[0]?.id ?? TILE_EMPTY, tileBrush: 1,
    islandAltitude: 0, islandPad: true, bridgeWidth: 3, tunnelWidth: 5, tunnelHeight: 4,
    symmetry: initial.terrain.symmetry && initial.terrain.symmetry !== 'none' ? initial.terrain.symmetry : initial.template === 'moba' ? 'point' : 'none',
  }))
  const [selection, setSelection] = useState<Selection>(null)
  const [view3d, setView3d] = useState(false)
  const scene3d = useDeferredValue(view3d)   // the loading message is painted before the heavy 3D scene mounts
  const move3d = useRef<{ ids: string[]; mirror: boolean; doc: MapDoc; sel: NonNullable<Selection>; start: Point } | null>(null)
  const [side, setSide] = useState<SideTab>('inspector')
  const [panel, setPanel] = useState(!compact)
  const [labels, setLabels] = useState(false)
  const [grid, setGrid] = useState(false)
  const [zones, setZones] = useState(true)
  const [hidden, setHidden] = useState<Set<string>>(new Set())
  const [draft, setDraft] = useState<Point[] | null>(null)
  const [cursor, setCursor] = useState<Point | null>(null)
  const [view, setView] = useState<View | null>(null)
  const [evalState, setEvalState] = useState<{ data: Evaluation | null; img: HTMLImageElement | null; key: string; busy: boolean; error: string | null }>({ data: null, img: null, key: '', busy: false, error: null })
  const [, force] = useState(0)
  const redraw = useCallback(() => force((n) => n + 1), [])
  const refs = useRefImages(project.slug, doc, redraw)
  const box = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const drag = useRef<Drag | null>(null)
  const space = useRef(false)
  const [size, setSize] = useState({ w: 800, h: 600 })
  const autoFit = useRef(true) // keep fitting on resize until the user pans or zooms

  const shape = useShapeTool(doc, hist, tool === 'shape')

  // ---- canvas size and initial fit
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    setSize({ w: el.clientWidth, h: el.clientHeight })
    return () => ro.disconnect()
  }, [])
  useEffect(() => {
    if ((!view || autoFit.current) && size.w > 50) setView(fitView(size.w, size.h, doc.size[0], doc.size[1]))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [size, doc.size])

  // ---- evaluation (debounced; objects only matter through scatter exclusion, labels do not)
  const evalKey = useMemo(() => JSON.stringify({ ...doc, objects: doc.objects.map((o) => [o.kind, o.x, o.y, o.radius, o.scale, o.layer, o.on, o.props.target]) }), [doc])
  useEffect(() => {
    if (evalKey === evalState.key) return
    const ctl = new AbortController()
    const t = setTimeout(() => {
      setEvalState((s) => ({ ...s, busy: true }))
      mapApi.evaluate(project.slug, doc, Math.min(2048, Math.max(768, Math.round(Math.max(size.w, size.h) * 1.25))), ctl.signal, mapRef)
        .then((data) => {
          const img = new Image()
          img.onload = () => setEvalState({ data, img, key: evalKey, busy: false, error: null })
          img.src = data.image
        })
        .catch((e: unknown) => {
          if (!ctl.signal.aborted) setEvalState((s) => ({ ...s, busy: false, error: String(e instanceof Error ? e.message : e) }))
        })
    }, 450)
    return () => {
      clearTimeout(t)
      ctl.abort()
      // an aborted request never clears `busy` (e.g. undo back to the rendered state before it returned)
      setEvalState((s) => (s.busy ? { ...s, busy: false } : s))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [evalKey, project.slug])
  const stale = evalKey !== evalState.key
  const terrains = tileTerrains(doc)
  const tileTerrain = opts.tileTerrain === TILE_EMPTY || terrains.some((t) => t.id === opts.tileTerrain) ? opts.tileTerrain : terrains[0]?.id ?? TILE_EMPTY
  const tileCell = doc.tiles?.cell ?? defaultCell(doc.size)
  // painted cells are shown as an overlay until the server render catches up
  const tileColors = useMemo(() => {
    if (!stale || !doc.tiles) return null
    const presets = new Map((catalog.data?.materials ?? []).map((m) => [m.id, m.color]))
    return new Map(doc.tiles.terrains.map((t) => {
      const m = doc.materials.find((x) => x.id === t.material)
      return [t.id, t.color ?? m?.color ?? (m ? presets.get(m.preset) : undefined) ?? '#7a9a5a'] as [string, string]
    }))
  }, [stale, doc.tiles, doc.materials, catalog.data])

  // ---- draw
  useEffect(() => {
    const c = canvas.current
    if (!c || !view) return
    const dpr = window.devicePixelRatio || 1
    if (c.width !== Math.round(size.w * dpr) || c.height !== Math.round(size.h * dpr)) {
      c.width = Math.round(size.w * dpr)
      c.height = Math.round(size.h * dpr)
    }
    const ctx = c.getContext('2d')
    if (!ctx) return
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    const extra = selection?.type === 'object' && drag.current?.mode === 'move' ? drag.current.ids.filter((i) => i !== selection.id) : []
    drawMap(ctx, {
      doc, view, base: evalState.img, scatter: null, kinds, refs, selection, extraSelection: extra, draft: tool === 'shape' ? shape.draft : draft,
      shape: outlineLines(doc) || tool === 'shape' ? { lines: outlineLines(doc) ?? [[[0, 0], [doc.size[0], 0], doc.size, [0, doc.size[1]]]], ...shape.handles } : null,
      draftClosed: tool === 'region' || tool === 'shape', cursor: tool === 'shape' && !shape.pointing ? null : cursor, stale, zones,
      draftWidth: tool === 'tunnel' ? opts.tunnelWidth : tool === 'bridge' ? opts.bridgeWidth : 0,
      circle: tool === 'island' && drag.current?.mode === 'span' ? { at: drag.current.start, radius: Math.hypot(drag.current.end[0] - drag.current.start[0], drag.current.end[1] - drag.current.start[1]) } : null, brush: tool === 'sculpt' || tool === 'paint' ? opts.brush : tool === 'tiles' ? (opts.tileBrush * tileCell) / 2 : null, grid, labels, hidden, tileColors,
    }, size.w, size.h)
  })

  // ---- helpers
  const world = (e: { clientX: number; clientY: number }): Point => {
    const r = canvas.current!.getBoundingClientRect()
    const p = toWorld(view!, e.clientX - r.left, e.clientY - r.top)
    return opts.snap > 0 ? [snap(p[0], opts.snap), snap(p[1], opts.snap)] : p
  }
  const locked = useMemo(() => new Set(doc.layers.filter((l) => l.locked).map((l) => l.id)), [doc.layers])
  const hiddenLayers = useMemo(() => new Set([...hidden, ...doc.layers.filter((l) => !l.visible).map((l) => l.id)]), [hidden, doc.layers])
  const tolerance = () => 8 / (view?.scale ?? 1)

  /** The mirrored partner of an object: same kind at the symmetric point (within 1.5 m). */
  const partnerOf = (o: MapObject): MapObject | null => {
    const m = mirrorPoint([o.x, o.y], mirrorFrame(doc), opts.symmetry)
    if (!m) return null
    const near = doc.objects.filter((x) => x.id !== o.id && x.kind === o.kind && Math.hypot(x.x - m[0], x.y - m[1]) < 1.5)
    return near[0] ?? null
  }

  const placeObject = (p: Point, on: string | null = islandAt(doc, p[0], p[1])?.id ?? null) => {
    if (!on && !onMap(doc, p[0], p[1])) {
      toast.message(tr('There is no ground there: it is outside the shape of the map.'))
      return
    }
    const k = kinds.get(opts.kind)
    const base: MapObject = {
      id: newId('obj-'), name: '', kind: opts.kind, asset: null, x: round2(p[0]), y: round2(p[1]), z: 0, rotation: 0, scale: 1,
      radius: null, team: k && ['structure', 'spawn'].includes(k.category) || opts.kind === 'shop' ? opts.team : null, layer: 'objects', props: {}, on,
    }
    // face the map center by default
    base.rotation = Math.round(rotationToward(base.x, base.y, doc.size[0] / 2, doc.size[1] / 2))
    const add = [base]
    const m = mirrorPoint(p, mirrorFrame(doc), opts.symmetry)
    if (m && Math.hypot(m[0] - p[0], m[1] - p[1]) > 1 && (on || onMap(doc, m[0], m[1]))) {
      add.push({ ...base, id: newId('obj-'), x: round2(m[0]), y: round2(m[1]), rotation: Math.round(mirrorRotation(base.rotation, opts.symmetry)), team: otherTeam(doc, base.team),
        on: base.on ? islandAt(doc, m[0], m[1])?.id ?? null : null })
    }
    hist.commit({ ...doc, objects: [...doc.objects, ...add] })
    setSelection({ type: 'object', id: base.id })
  }

  const rounded = (pts: Point[]) => pts.map((p) => [round2(p[0]), round2(p[1])] as Point)

  /** A floating island around `at`, with a jump pad next to it when asked. A plain click makes one of 8% of the map. */
  const addIsland = (at: Point, radius: number) => {
    const r = Math.min(Math.max(doc.size[0], doc.size[1]) / 2, radius >= 2 ? radius : Math.max(5, Math.max(...doc.size) * 0.08))
    const seed = Math.floor(Math.random() * 1000)
    const base: Island = {
      id: newId('island-'), name: '', polygon: blob(at[0], at[1], r, seed), altitude: opts.islandAltitude > 0 ? opts.islandAltitude : null,
      thickness: round2(Math.max(4, r * 0.75)), relief: 0.6, roughness: 0.5, smooth: true, material: null, side_material: null, seed, team: null, layer: 'islands',
    }
    const islands = [base]
    const m = mirrorPoint(at, mirrorFrame(doc), opts.symmetry)
    if (m && Math.hypot(m[0] - at[0], m[1] - at[1]) > r) {
      islands.push({ ...base, id: newId('island-'), polygon: rounded(base.polygon.map((q) => mirrorPoint(q, mirrorFrame(doc), opts.symmetry)!)) })
    }
    const pads: MapObject[] = []
    if (opts.islandPad) {
      // on the ground, next to the island on the side of the map center
      const c: Point = [doc.size[0] / 2, doc.size[1] / 2]
      const d = Math.hypot(c[0] - at[0], c[1] - at[1])
      const dir: Point = d > r ? [(c[0] - at[0]) / d, (c[1] - at[1]) / d] : [0, 1]
      const from = clampToMap([at[0] + dir[0] * (r * 1.25 + 4), at[1] + dir[1] * (r * 1.25 + 4)], doc.size)
      const pad = (id: string, p: Point, to: Point): MapObject => ({
        id, name: '', kind: 'jump_pad', asset: null, x: round2(p[0]), y: round2(p[1]), z: 0, rotation: Math.round(rotationToward(p[0], p[1], to[0], to[1])),
        scale: 1, radius: null, team: null, layer: 'objects', props: { target: rounded([to])[0] }, on: null,
      })
      pads.push(pad(newId('obj-'), from, at))
      if (islands.length > 1) pads.push(pad(newId('obj-'), mirrorPoint(from, mirrorFrame(doc), opts.symmetry)!, m!))
    }
    hist.commit(withLayer({ ...doc, islands: [...(doc.islands ?? []), ...islands], objects: [...doc.objects, ...pads] }, 'islands'))
    setSelection({ type: 'island', id: base.id })
  }

  /** A bridge or a tunnel along the points, and its mirrored copy. */
  const addLine = (kind: 'bridge' | 'tunnel', pts: Point[]) => {
    if (pts.length < 2 || Math.hypot(pts[0][0] - pts[pts.length - 1][0], pts[0][1] - pts[pts.length - 1][1]) < 2) return
    const mp = pts.map((p) => mirrorPoint(p, mirrorFrame(doc), opts.symmetry))
    const lines = [rounded(pts)]
    // a line through the center is its own mirror image
    if (mp.every(Boolean) && Math.hypot(mp[0]![0] - pts[pts.length - 1][0], mp[0]![1] - pts[pts.length - 1][1]) > 2) lines.push(rounded(mp as Point[]))
    if (kind === 'bridge') {
      const add = lines.map((points): Bridge => ({ id: newId('bridge-'), name: '', points, width: opts.bridgeWidth, sag: 0, rails: true, material: null, layer: 'islands' }))
      hist.commit(withLayer({ ...doc, bridges: [...(doc.bridges ?? []), ...add] }, 'islands'))
      setSelection({ type: 'bridge', id: add[0].id })
    } else {
      const add = lines.map((points): Tunnel => ({
        id: newId('tunnel-'), name: '', points, width: opts.tunnelWidth, height: opts.tunnelHeight, cover: 1, max_slope: 18, smooth: true,
        material: null, wall_material: null, layer: 'tunnels',
      }))
      hist.commit(withLayer({ ...doc, tunnels: [...(doc.tunnels ?? []), ...add] }, 'tunnels'))
      setSelection({ type: 'tunnel', id: add[0].id })
    }
  }

  const finishDraft = () => {
    if (!draft) return
    const pts = draft
    setDraft(null)
    if (tool === 'tunnel' || tool === 'bridge') return addLine(tool, pts)
    if (tool === 'path' && pts.length >= 2) {
      const id = newId('path-')
      const water = opts.pathKind === 'river' || opts.pathKind === 'stream'
      const path = {
        id, name: '', kind: opts.pathKind, points: pts.map((p) => [round2(p[0]), round2(p[1])] as Point), width: opts.pathWidth,
        material: null, flatten: !water && opts.pathKind !== 'wall' && opts.pathKind !== 'fence', carve: water ? Math.round(Math.max(0.6, opts.pathWidth * 0.2) * 10) / 10 : 0,
        closed: false, smooth: true, team: null, layer: 'paths',
      }
      const paths = [...doc.paths, path]
      const mp = pts.map((p) => mirrorPoint(p, mirrorFrame(doc), opts.symmetry))
      if (mp.every(Boolean) && opts.pathKind !== 'lane') paths.push({ ...path, id: newId('path-'), points: (mp as Point[]).map((p) => [round2(p[0]), round2(p[1])] as Point) })
      hist.commit({ ...doc, paths })
      setSelection({ type: 'path', id })
    } else if (tool === 'region' && pts.length >= 3) {
      const id = newId('region-')
      const region = {
        id, name: '', kind: opts.regionKind, polygon: pts.map((p) => [round2(p[0]), round2(p[1])] as Point), material: null,
        height: null, feather: 4, team: opts.regionKind === 'base' ? opts.team : null, layer: 'regions',
      }
      const regions = [...doc.regions, region]
      const mp = pts.map((p) => mirrorPoint(p, mirrorFrame(doc), opts.symmetry))
      if (mp.every(Boolean)) regions.push({ ...region, id: newId('region-'), polygon: (mp as Point[]).map((p) => [round2(p[0]), round2(p[1])] as Point), team: otherTeam(doc, region.team) })
      hist.commit({ ...doc, regions })
      setSelection({ type: 'region', id })
    }
  }

  const finishStroke = (pts: Point[], sculpt: ToolOptions['sculpt'] = opts.sculpt, height: number | null = null) => {
    let line = thinStroke(pts, Math.max(0.5, opts.brush / 3)).map((p) => [round2(p[0]), round2(p[1])] as Point)
    if (!line.length) return
    if (tool === 'sculpt' && sculpt === 'ramp') {
      // straight from where the drag starts to where it ends, joining the ground heights there
      line = [line[0], line[line.length - 1]]
      if (Math.hypot(line[1][0] - line[0][0], line[1][1] - line[0][1]) < 1) return
    }
    const mirrored = line.map((p) => mirrorPoint(p, mirrorFrame(doc), opts.symmetry))
    const both = mirrored.every(Boolean) ? [line, (mirrored as Point[]).map((p) => [round2(p[0]), round2(p[1])] as Point)] : [line]
    if (tool === 'sculpt') {
      const ops = both.map((points) => ({ type: sculpt, points, radius: opts.brush, strength: opts.strength, height: sculpt === 'flatten' ? height : null }))
      hist.commit({ ...doc, terrain: { ...doc.terrain, ops: [...doc.terrain.ops, ...ops] } })
    } else if (tool === 'paint' && opts.material) {
      const strokes = both.map((points) => ({ material: opts.material, points, radius: opts.brush, strength: opts.strength }))
      hist.commit({ ...doc, paint: [...doc.paint, ...strokes] })
    }
  }

  // ---- pointer
  const onPointerDown = (e: React.PointerEvent) => {
    if (!view) return
    canvas.current!.setPointerCapture(e.pointerId)
    const p = world(e)
    if (e.button === 1 || tool === 'pan' || space.current) {
      drag.current = { mode: 'pan', sx: e.clientX, sy: e.clientY, view }
      return
    }
    if (e.button !== 0) return
    if (tool === 'shape') return shape.down(p, tolerance(), e.altKey)
    if (tool === 'object') return placeObject(clampToMap(p, doc.size))
    if (tool === 'path' || tool === 'region') {
      setDraft((d) => [...(d ?? []), clampToMap(p, doc.size)])
      return
    }
    if (tool === 'island' || tool === 'bridge' || tool === 'tunnel') {
      const q = clampToMap(p, doc.size)
      drag.current = { mode: 'span', start: q, end: q }
      return
    }
    if (tool === 'sculpt' || tool === 'paint') {
      drag.current = { mode: 'stroke', points: [p] }
      return
    }
    if (tool === 'tiles') {
      if (locked.has(doc.tiles?.layer ?? 'regions')) return
      hist.checkpoint()
      const next = paintTiles(doc, null, p, tileTerrain, opts.tileBrush, opts.symmetry)
      drag.current = { mode: 'tiles', doc: next, last: p }
      if (next !== doc) hist.live(next)
      return
    }
    // select
    const hit = hitTest(doc, p[0], p[1], { radiusOf: (o) => objectRadius(o, kinds), tolerance: tolerance(), selected: selection?.id, hidden: hiddenLayers, locked })
    if (!hit) {
      setSelection(null)
      return
    }
    setSelection({ type: hit.type, id: hit.id })
    if (side !== 'inspector') setSide('inspector')
    hist.checkpoint()
    if (hit.type === 'object') {
      const o = doc.objects.find((x) => x.id === hit.id)!
      const partner = e.altKey ? null : partnerOf(o)
      const ids = partner ? [o.id, partner.id] : [o.id]
      drag.current = { mode: 'move', ids, start: p, orig: Object.fromEntries(ids.map((id) => { const ob = doc.objects.find((x) => x.id === id)!; return [id, [ob.x, ob.y]] })), mirror: !!partner }
    } else if (hit.vertex !== null) {
      drag.current = { mode: 'vertex', type: hit.type, id: hit.id, index: hit.vertex }
    } else {
      drag.current = { mode: 'shape', type: hit.type, id: hit.id, start: p, doc }
    }
  }

  const onPointerMove = (e: React.PointerEvent) => {
    if (!view) return
    const p = world(e)
    setCursor(p)
    const d = drag.current
    if (tool === 'shape' && !d) return shape.move(p)
    if (!d) return
    if (d.mode === 'pan') {
      autoFit.current = false
      setView({ ...d.view, ox: d.view.ox + e.clientX - d.sx, oy: d.view.oy + e.clientY - d.sy })
    } else if (d.mode === 'stroke') {
      d.points.push(p)
    } else if (d.mode === 'span') {
      d.end = clampToMap(p, doc.size)
    } else if (d.mode === 'tiles') {
      const next = paintTiles(d.doc, d.last, p, tileTerrain, opts.tileBrush, opts.symmetry)
      d.last = p
      if (next !== d.doc) {
        d.doc = next
        hist.live(next)
      }
    } else if (d.mode === 'move') {
      const dx = p[0] - d.start[0]
      const dy = p[1] - d.start[1]
      moveObjects(d.ids, d.mirror, [d.orig[d.ids[0]][0] + dx, d.orig[d.ids[0]][1] + dy])
    } else if (d.mode === 'vertex') {
      const pts = shapePoints(doc, d.type, d.id)
      if (pts) hist.live(withShape(doc, d.type, d.id, pts.map((v, i) => (i === d.index ? rounded([clampToMap(p, doc.size)])[0] : v))))
    } else if (d.mode === 'shape') {
      hist.live(shiftShape(d.doc, d.type, d.id, p[0] - d.start[0], p[1] - d.start[1]))
    }
  }

  /** The document with a whole shape moved; an island takes along what is on it. */
  const shiftShape = (from: MapDoc, type: ShapeType, id: string, dx: number, dy: number): MapDoc =>
    type === 'island' ? moveIsland(from, id, dx, dy) : withShape(from, type, id, rounded((shapePoints(from, type, id) ?? []).map((v) => [v[0] + dx, v[1] + dy] as Point)))

  const onPointerUp = () => {
    const d = drag.current
    if (tool === 'shape' && !d) return shape.up(tolerance())
    drag.current = null
    if (d?.mode === 'stroke') finishStroke(d.points)
    if (d?.mode === 'span') {
      const len = Math.hypot(d.end[0] - d.start[0], d.end[1] - d.start[1])
      if (tool === 'island') addIsland(d.start, len)
      else if ((tool === 'bridge' || tool === 'tunnel') && !draft && len >= 2) addLine(tool, [d.start, d.end])
      // a click adds a point of a winding route
      else setDraft((q) => [...(q ?? []), d.end])
    }
  }

  /** Double click on the outline of the selected shape: one more point there. */
  const addVertex = (p: Point) => {
    if (!selection || selection.type === 'object') return
    const pts = shapePoints(doc, selection.type, selection.id)
    const closed = selection.type === 'region' || selection.type === 'island' || (selection.type === 'path' && !!doc.paths.find((x) => x.id === selection.id)?.closed)
    const next = pts && insertVertex(pts, p[0], p[1], closed, tolerance() * 3)
    if (next) hist.commit(withShape(doc, selection.type, selection.id, next))
  }

  const onWheel = (e: React.WheelEvent) => {
    if (!view) return
    const r = canvas.current!.getBoundingClientRect()
    autoFit.current = false
    setView(zoomAt(view, Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top))
  }

  const deleteSelection = useCallback(() => {
    if (!selection) return
    if (selection.type === 'object') hist.commit({ ...doc, objects: doc.objects.filter((o) => o.id !== selection.id) })
    if (selection.type === 'path') hist.commit({ ...doc, paths: doc.paths.filter((o) => o.id !== selection.id) })
    if (selection.type === 'region') hist.commit({ ...doc, regions: doc.regions.filter((o) => o.id !== selection.id) })
    // what stood on it goes down to the ground
    const grounded = doc.objects.map((o) => (o.on === selection.id ? { ...o, on: null } : o))
    if (selection.type === 'island') {
      hist.commit({ ...doc, islands: doc.islands?.filter((o) => o.id !== selection.id), objects: grounded, scatter: doc.scatter.map((r) => (r.on?.includes(selection.id) ? { ...r, on: r.on.filter((i) => i !== selection.id), enabled: r.on.length > 1 && r.enabled } : r)) })
    }
    if (selection.type === 'bridge') hist.commit({ ...doc, bridges: doc.bridges?.filter((o) => o.id !== selection.id), objects: grounded })
    if (selection.type === 'tunnel') hist.commit({ ...doc, tunnels: doc.tunnels?.filter((o) => o.id !== selection.id), objects: grounded })
    setSelection(null)
  }, [selection, doc, hist])

  /** Copies the selection next to itself (an object with its mirrored partner gets both copies). */
  const duplicateSelection = () => {
    if (!selection) return
    const id = newId(selection.type === 'object' ? 'obj-' : `${selection.type}-`)
    if (selection.type === 'object') {
      const o = doc.objects.find((x) => x.id === selection.id)
      if (!o) return
      const step = Math.max(1, objectRadius(o, kinds) * 2.2)
      const [x, y] = clampToMap([o.x + step, o.y], doc.size)
      const copy = (from: MapObject, nid: string, at: Point): MapObject => ({ ...from, id: nid, x: round2(at[0]), y: round2(at[1]), on: standOn(doc, at[0], at[1], from) })
      const add = [copy(o, id, [x, y])]
      const partner = partnerOf(o)
      if (partner) add.push(copy(partner, newId('obj-'), mirrorPoint([x, y], mirrorFrame(doc), opts.symmetry)!))
      hist.commit({ ...doc, objects: [...doc.objects, ...add] })
    } else {
      const pts = shapePoints(doc, selection.type, selection.id)
      if (!pts) return
      const step = Math.max(2, (Math.max(...pts.map((p) => p[0])) - Math.min(...pts.map((p) => p[0]))) * (selection.type === 'island' ? 1.15 : 0.1))
      const again = <T extends { id: string }>(l: T[] | undefined) => [...(l ?? []), ...(l ?? []).filter((x) => x.id === selection.id).map((x) => ({ ...x, id }))]
      const key = ({ path: 'paths', region: 'regions', island: 'islands', bridge: 'bridges', tunnel: 'tunnels' } as const)[selection.type]
      const next = { ...doc, [key]: again<{ id: string }>(doc[key]) } as MapDoc
      hist.commit(withShape(next, selection.type, id, rounded(pts.map((p) => [p[0] + step, p[1]] as Point))))
    }
    setSelection({ type: selection.type, id })
  }

  // ---- 3D view editing (same document, same history)
  const moveObjects = (ids: string[], mirror: boolean, to: Point, on?: string | null) => {
    const [lead, partner] = ids
    const q = clampToMap(to, doc.size)
    hist.live({
      ...hist.value,
      objects: hist.value.objects.map((o) => {
        if (o.id === lead) return { ...o, x: round2(q[0]), y: round2(q[1]), on: on === undefined ? standOn(doc, q[0], q[1], o) : on }
        if (o.id === partner && mirror) {
          const m = mirrorPoint(q, mirrorFrame(doc), opts.symmetry)!
          return { ...o, x: round2(m[0]), y: round2(m[1]), on: standOn(doc, m[0], m[1], o) }
        }
        return o
      }),
    })
  }
  const edit3d: Edit3D = {
    tool: TOOLS_3D.includes(tool) ? tool : 'select',
    sculpt: opts.sculpt,
    brush: opts.brush,
    strength: opts.strength,
    material: opts.material,
    kind: opts.kind,
    lineWidth: tool === 'tunnel' ? opts.tunnelWidth : opts.bridgeWidth,
    selection,
    onSelect: (sel) => {
      setSelection(sel)
      if (sel && side !== 'inspector') setSide('inspector')
    },
    onPlace: (p, on) => placeObject(clampToMap(opts.snap > 0 ? [snap(p[0], opts.snap), snap(p[1], opts.snap)] : p, doc.size), on),
    onSpan: (from, to) => {
      if (tool === 'island') addIsland(from, Math.hypot(to[0] - from[0], to[1] - from[1]))
      else if (tool === 'bridge' || tool === 'tunnel') addLine(tool, [clampToMap(from, doc.size), clampToMap(to, doc.size)])
    },
    onStroke: (pts, sculpt: SculptMode, height) => finishStroke(pts, sculpt, height),
    onMoveStart: (sel, at) => {
      const layer = sel.type === 'object' ? doc.objects.find((x) => x.id === sel.id)?.layer : sel.type === 'island' ? doc.islands?.find((x) => x.id === sel.id)?.layer : undefined
      if (!layer || locked.has(layer)) return
      hist.checkpoint()
      const o = doc.objects.find((x) => x.id === sel.id)
      const partner = o ? partnerOf(o) : null
      move3d.current = { ids: partner ? [sel.id, partner.id] : [sel.id], mirror: !!partner, doc, sel, start: at }
    },
    onMove: (p, on) => {
      const m = move3d.current
      if (!m) return
      if (m.sel.type === 'island') hist.live(shiftShape(m.doc, 'island', m.sel.id, p[0] - m.start[0], p[1] - m.start[1]))
      else moveObjects(m.ids, m.mirror, opts.snap > 0 ? [snap(p[0], opts.snap), snap(p[1], opts.snap)] : p, on)
    },
    onLift: (dz, altitude) => {
      const m = move3d.current
      if (!m) return
      if (m.sel.type === 'island') hist.live({ ...m.doc, islands: m.doc.islands?.map((i) => (i.id === m.sel.id ? { ...i, altitude: round2(Math.max(0, (altitude ?? 0) + dz)) } : i)) })
      else hist.live({ ...m.doc, objects: m.doc.objects.map((o) => (m.ids.includes(o.id) ? { ...o, z: round2(o.z + dz) } : o)) })
    },
    onRotate: (deg) => {
      const m = move3d.current
      if (!m) return
      hist.live({ ...m.doc, objects: m.doc.objects.map((o) => (o.id === m.ids[0] ? { ...o, rotation: deg } : m.mirror && o.id === m.ids[1] ? { ...o, rotation: mirrorRotation(deg, opts.symmetry) } : o)) })
    },
    onDuplicate: duplicateSelection,
    onDelete: deleteSelection,
    onMoveEnd: () => { move3d.current = null },
    onBrush: (r) => set('brush', r),
  }
  const scene3dScatter = useMemo(() => (evalState.data?.scatter ?? []).map((i) => ({ ...i, radius: i.radius ?? null })), [evalState.data])

  // ---- keyboard
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      // a list just used keeps the focus, and has no undo of its own
      const undoInList = t?.tagName === 'SELECT' && (e.ctrlKey || e.metaKey) && ['z', 'y'].includes(e.key.toLowerCase())
      if (t && !undoInList && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return
      if (e.type === 'keyup') {
        if (e.code === 'Space') space.current = false
        return
      }
      if (e.code === 'Space') {
        space.current = true
        e.preventDefault()
        return
      }
      const mod = e.ctrlKey || e.metaKey
      if (mod && e.key.toLowerCase() === 'z') {
        e.preventDefault()
        if (e.shiftKey) hist.redo()
        else hist.undo()
      } else if (mod && e.key.toLowerCase() === 'y') {
        e.preventDefault()
        hist.redo()
      } else if (mod && e.key.toLowerCase() === 'd') {
        e.preventDefault()
        duplicateSelection()
      } else if (tool === 'shape' && shape.key(e.key)) {
        e.preventDefault()
      } else if (e.key === 'Delete' || e.key === 'Backspace') {
        deleteSelection()
      } else if (e.key === 'Escape') {
        setDraft(null)
        setSelection(null)
      } else if (e.key === 'Enter') {
        finishDraft()
      } else if (e.key.toLowerCase() === 'r' && selection?.type === 'object') {
        const step = e.shiftKey ? -15 : 15
        hist.commit({ ...doc, objects: doc.objects.map((o) => (o.id === selection.id ? { ...o, rotation: (o.rotation + step + 360) % 360 } : o)) })
      } else if (!mod && e.key === '3') {
        setView3d((v) => !v)
      } else if (!mod) {
        const t2 = TOOLS.find((x) => x.key === e.key.toLowerCase())
        if (t2) {
          setTool(t2.id)
          setDraft(null)
        }
      }
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('keyup', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('keyup', onKey)
    }
  })

  const set = <K extends keyof ToolOptions>(k: K, v: ToolOptions[K]) => setOpts((o) => ({ ...o, [k]: v }))
  const report = evalState.data?.report
  const errors = report ? report.checks.filter((c) => !c.ok && c.level === 'error').length : 0
  const kindGroups = useMemo(() => {
    const g = new Map<string, Kind[]>()
    for (const k of catalog.data?.kinds ?? []) g.set(k.category, [...(g.get(k.category) ?? []), k])
    return [...g.entries()]
  }, [catalog.data])

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* toolbar */}
      <div className="flex flex-wrap items-center gap-1 border-b px-2 py-1.5">
        <div className="mr-1 flex rounded-md border p-0.5" role="group" aria-label={tr('View')}>
          <Button size="xs" variant={!view3d ? 'secondary' : 'ghost'} aria-pressed={!view3d} onClick={() => setView3d(false)} title={tr('Top-down editor (3)')}><Square />{' '}2D</Button>
          <Button size="xs" variant={view3d ? 'secondary' : 'ghost'} aria-pressed={view3d} onClick={() => { setView3d(true); if (!TOOLS_3D.includes(tool)) setTool('select'); setDraft(null) }}
            title={tr('3D editor: sculpt, paint, place and move objects on the terrain, walk or fly (3)')}><Box />{' '}3D</Button>
        </div>
        {TOOLS.map((t) => (
          <Button key={t.id} size="icon-sm" variant={tool === t.id ? 'secondary' : 'ghost'} title={t.label} aria-label={t.label} aria-pressed={tool === t.id}
            disabled={view3d && !TOOLS_3D.includes(t.id)}
            onClick={() => { setTool(t.id); setDraft(null) }}>
            <t.icon />
          </Button>
        ))}
        <span className="mx-1 h-5 w-px bg-border" />
        {tool === 'object' && (
          <>
            <NativeSelect size="sm" aria-label={tr('Object kind')} value={opts.kind} onChange={(e) => set('kind', e.target.value)}>
              {kindGroups.map(([cat, ks]) => (
                <optgroup key={cat} label={cat}>
                  {ks.map((k) => <option key={k.id} value={k.id}>{k.title}</option>)}
                </optgroup>
              ))}
            </NativeSelect>
            {doc.teams.length > 0 && (
              <NativeSelect size="sm" aria-label={tr('Team')} value={opts.team ?? ''} onChange={(e) => set('team', e.target.value || null)}>
                <option value="">{tr('No team')}</option>
                {doc.teams.map((t) => <option key={t.id} value={t.id}>{t.name || t.id}</option>)}
              </NativeSelect>
            )}
          </>
        )}
        {tool === 'path' && (
          <>
            <NativeSelect size="sm" aria-label={tr('Path kind')} value={opts.pathKind} onChange={(e) => set('pathKind', e.target.value as PathKind)}>
              {PATH_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
            </NativeSelect>
            <NumberField label={tr('width')} value={opts.pathWidth} min={0.5} step={0.5} onChange={(v) => set('pathWidth', v)} />
            <span className="text-xs text-muted-foreground">{tr('click to add points, Enter or double-click to finish')}</span>
          </>
        )}
        {tool === 'region' && (
          <>
            <NativeSelect size="sm" aria-label={tr('Region kind')} value={opts.regionKind} onChange={(e) => set('regionKind', e.target.value as RegionKind)}>
              {REGION_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
            </NativeSelect>
            <span className="text-xs text-muted-foreground">{tr('click to add corners, Enter or double-click to close')}</span>
          </>
        )}
        {tool === 'island' && (
          <>
            <NumberField label={tr('altitude (m, 0 = just above the ground)')} value={opts.islandAltitude} min={0} step={1} onChange={(v) => set('islandAltitude', Math.max(0, v))} />
            <label className="flex items-center gap-1 text-xs text-muted-foreground">
              <input type="checkbox" checked={opts.islandPad} onChange={(e) => set('islandPad', e.target.checked)} />{tr('with a jump pad')}
            </label>
          </>
        )}
        {tool === 'bridge' && (
          <>
            <NumberField label={tr('width')} value={opts.bridgeWidth} min={0.5} step={0.5} onChange={(v) => set('bridgeWidth', Math.max(0.5, v))} />
            <span className="text-xs text-muted-foreground">{tr('drag from one island (or the ground) to the other')}</span>
          </>
        )}
        {tool === 'tunnel' && (
          <>
            <NumberField label={tr('width')} value={opts.tunnelWidth} min={1} step={0.5} onChange={(v) => set('tunnelWidth', Math.max(1, v))} />
            <NumberField label={tr('height')} value={opts.tunnelHeight} min={1.5} step={0.5} onChange={(v) => set('tunnelHeight', Math.max(1.5, v))} />
            <span className="text-xs text-muted-foreground">{tr('drag from mouth to mouth; it dives and comes up by itself')}</span>
          </>
        )}
        {(tool === 'sculpt' || tool === 'paint') && (
          <>
            {tool === 'sculpt' ? (
              <NativeSelect size="sm" aria-label={tr('Sculpt mode')} value={opts.sculpt} onChange={(e) => set('sculpt', e.target.value as ToolOptions['sculpt'])}>
                <option value="raise">{tr('raise')}</option>
                <option value="lower">{tr('lower')}</option>
                <option value="flatten">{tr('flatten')}</option>
                <option value="smooth">{tr('smooth')}</option>
                <option value="ramp">{tr('ramp (drag from one end to the other)')}</option>
              </NativeSelect>
            ) : (
              <NativeSelect size="sm" aria-label={tr('Material')} value={opts.material} onChange={(e) => set('material', e.target.value)}>
                {doc.materials.map((m) => <option key={m.id} value={m.id}>{shownName(m)}</option>)}
              </NativeSelect>
            )}
            <NumberField label={tr('brush')} value={opts.brush} min={0.5} step={0.5} onChange={(v) => set('brush', v)} />
            <NumberField label={tr('strength')} value={opts.strength} min={0.05} max={1} step={0.05} onChange={(v) => set('strength', v)} />
          </>
        )}
        {tool === 'shape' && <ShapeToolbar shape={shape} />}
        {tool === 'tiles' && (
          <>
            <NativeSelect size="sm" aria-label={tr('Tile terrain')} value={tileTerrain} onChange={(e) => set('tileTerrain', e.target.value)}>
              {terrains.map((t) => <option key={t.id} value={t.id}>{t.name || t.material || t.id}</option>)}
              <option value={TILE_EMPTY}>{tr('Eraser')}</option>
            </NativeSelect>
            <NumberField label={tr('brush (cells)')} value={opts.tileBrush} min={1} max={MAX_TILE_BRUSH} step={1}
              onChange={(v) => set('tileBrush', Math.max(1, Math.min(MAX_TILE_BRUSH, Math.round(v))))} />
            {!doc.tiles && <span className="text-xs text-muted-foreground">{tr('the first stroke creates the tile layer')}</span>}
          </>
        )}
        <span className="ml-auto" />
        <NativeSelect size="sm" aria-label={tr('Symmetry')} title={tr('Symmetric editing: objects, paths, regions and strokes get a mirrored copy')} value={opts.symmetry}
          onChange={(e) => set('symmetry', e.target.value as Symmetry)}>
          <option value="none">{tr('No symmetry')}</option>
          <option value="point">{tr('Point symmetry (MOBA)')}</option>
          <option value="mirror_x">{tr('Mirror left/right')}</option>
          <option value="mirror_y">{tr('Mirror top/bottom')}</option>
          <option value="diagonal">{tr('Mirror diagonal')}</option>
        </NativeSelect>
        <NumberField label={tr('snap')} value={opts.snap} min={0} step={0.5} onChange={(v) => set('snap', v)} />
        <Button size="icon-sm" variant="ghost" title={tr('Undo (Ctrl+Z)')} aria-label={tr('Undo (Ctrl+Z)')} disabled={!hist.canUndo} onClick={hist.undo}><Undo2 /></Button>
        <Button size="icon-sm" variant="ghost" title={tr('Redo (Ctrl+Shift+Z)')} aria-label={tr('Redo (Ctrl+Shift+Z)')} disabled={!hist.canRedo} onClick={hist.redo}><Redo2 /></Button>
        <Button size="icon-sm" variant={labels ? 'secondary' : 'ghost'} title={tr('Labels')} aria-label={tr('Labels')} aria-pressed={labels} onClick={() => setLabels(!labels)}><Tag /></Button>
        <Button size="icon-sm" variant={grid ? 'secondary' : 'ghost'} title={tr('Grid')} aria-label={tr('Grid')} aria-pressed={grid} onClick={() => setGrid(!grid)}><Grid3x3 /></Button>
        {(doc.zones?.length ?? 0) > 0 && (
          <Button size="icon-sm" variant={zones ? 'secondary' : 'ghost'} title={tr('Safe zone circles')} aria-label={tr('Safe zone circles')} aria-pressed={zones} onClick={() => setZones(!zones)}><CircleDashed /></Button>
        )}
        <Button size="icon-sm" variant="ghost" title={tr('Fit to view')} aria-label={tr('Fit to view')} onClick={() => { autoFit.current = true; setView(fitView(size.w, size.h, doc.size[0], doc.size[1])) }}><Maximize /></Button>
        {extraActions}
        <Button size="icon-sm" variant="ghost" title={panel ? tr('Hide side panel') : tr('Show side panel')} aria-label={panel ? tr('Hide side panel') : tr('Show side panel')}
          aria-pressed={panel} onClick={() => setPanel(!panel)}>
          {panel ? <PanelRightClose /> : <PanelRightOpen />}
        </Button>
        <Button size="sm" onClick={() => onSave(doc)} disabled={saving}>
          {saving ? <Loader2 className="animate-spin" /> : <Save />}{' '}{saveLabel}
        </Button>
      </div>
      <div className="flex min-h-0 flex-1">
        {/* canvas */}
        <div ref={box} className="relative min-w-0 flex-1 overflow-hidden bg-[#111316]">
          {view3d && (
            <div className="absolute inset-0 z-10 bg-[#111316]">
              {scene3d ? <MapScene project={project.slug} doc={doc} mapRef={mapRef} scatter={scene3dScatter} edit={edit3d} className="min-h-0" />
                : <p role="status" className="flex h-full items-center justify-center gap-2 text-sm text-white/80"><Loader2 className="size-4 animate-spin" />{tr('Loading terrain…')}</p>}
            </div>
          )}
          <canvas
            ref={canvas}
            className={cn('absolute inset-0 h-full w-full touch-none', tool === 'pan' ? 'cursor-grab' : tool === 'select' ? 'cursor-default' : 'cursor-crosshair')}
            style={{ width: size.w, height: size.h }}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerLeave={() => setCursor(null)}
            onDoubleClick={(e) => (tool === 'shape' ? shape.double(world(e), tolerance()) : tool === 'select' ? addVertex(world(e)) : finishDraft())}
            onWheel={onWheel}
            onContextMenu={(e) => e.preventDefault()}
            aria-label={tr('Map canvas')}
            role="application"
          />
          <div className="pointer-events-none absolute bottom-2 left-2 flex flex-wrap items-center gap-2 rounded bg-black/60 px-2 py-1 font-mono text-[11px] text-white/85">
            <span>{doc.size[0]}×{doc.size[1]} m</span>
            {cursor && <span>x {cursor[0].toFixed(1)} · y {cursor[1].toFixed(1)}</span>}
            {evalState.data && <span>{tr('{count} scattered', { count: evalState.data.scatter.length })}</span>}
            {(evalState.busy || stale) && <span className="flex items-center gap-1 text-amber-300"><Loader2 className="size-3 animate-spin" />{tr('updating render…')}</span>}
            {evalState.error && <span className="text-red-300">{evalState.error}</span>}
          </div>
          {report && (
            <button type="button" className={cn('absolute rounded px-2 py-1 text-xs font-medium', view3d ? 'bottom-10 left-2 z-20' : 'top-2 right-2', report.ok ? 'bg-emerald-600/90 text-white' : 'bg-destructive/90 text-white')}
              onClick={() => { setSide('report'); setPanel(true) }}>
              {report.ok ? tr('Validators pass') : errors === 1 ? tr('1 validator error') : tr('{count} validator errors', { count: errors })}
            </button>
          )}
        </div>
        {/* side panel */}
        {panel && <aside className="flex w-80 shrink-0 flex-col border-l">
          <div className="flex border-b" role="tablist">
            {SIDE_TABS.map((t) => (
              <button key={t} type="button" role="tab" aria-selected={side === t}
                className={cn('flex-1 px-1 py-1.5 text-xs', side === t ? 'border-b-2 border-primary font-medium' : 'text-muted-foreground hover:text-foreground')}
                onClick={() => setSide(t)}>
                {SIDE_LABEL[t]}
              </button>
            ))}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-3">
            {side === 'inspector' && <InspectorPanel project={project} doc={doc} kinds={kinds} catalog={catalog.data} selection={selection} refs={refs} report={report} onEditShape={() => { setView3d(false); setTool('shape') }} commit={hist.commit} onDelete={deleteSelection} mapRef={mapRef} onTextures={onTextures && !saving ? (n) => onTextures(hist.value, n) : undefined} />}
            {side === 'scatter' && <ScatterPanel project={project} doc={doc} kinds={kinds} commit={hist.commit} evaluation={evalState.data} />}
            {/* kept mounted: it owns the generation queue and its job events */}
            <div hidden={side !== 'assets'}><AssetsPanel project={project} doc={doc} kinds={kinds} refs={refs} commit={hist.commit} getDoc={() => hist.value} /></div>
            {side === 'report' && <ReportPanel report={report} stale={stale} />}
            {side === 'layers' && <LayersPanel doc={doc} commit={hist.commit} hidden={hidden} setHidden={setHidden} />}
          </div>
          <div className="flex flex-wrap items-center gap-1 border-t px-3 py-1.5 text-[11px] text-muted-foreground">
            <Layers className="size-3" />
            {doc.layers.map((l) => (
              <button key={l.id} type="button" className="flex items-center gap-0.5 rounded px-1 hover:bg-muted" title={tr('Show/hide {layer}', { layer: shownName(l) })}
                onClick={() => setHidden((h) => { const n = new Set(h); if (n.has(l.id)) n.delete(l.id); else n.add(l.id); return n })}>
                {hidden.has(l.id) ? <EyeOff className="size-3" /> : <Eye className="size-3" />}{shownName(l)}
              </button>
            ))}
          </div>
        </aside>}
      </div>
    </div>
  )
}

export function NumberField({ label, value, onChange, min, max, step = 1, className }: {
  label: string
  value: number
  onChange: (v: number) => void
  min?: number
  max?: number
  step?: number
  className?: string
}) {
  return (
    <label className={cn('flex items-center gap-1 text-xs text-muted-foreground', className)}>
      {label}
      <input type="number" className="h-7 w-16 rounded-md border bg-transparent px-1.5 text-xs text-foreground" value={value} min={min} max={max} step={step}
        onChange={(e) => {
          const v = parseFloat(e.target.value)
          if (!Number.isNaN(v)) onChange(v)
        }} />
    </label>
  )
}
