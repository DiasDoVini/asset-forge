// The 3D map scene shared by the asset viewer and the editor: terrain from the document (heights.bin + splat
// surface with HD material textures), water, objects and scatter (generated 3D models or stand-ins), theme lighting
// with shadows and fog, and three cameras — orbit, top, and walk/fly in first person.
//
// With `edit`, the scene is also an editor (like in-game building tools): select and drag objects over the ground,
// place the chosen kind with a ghost preview, and sculpt (raise/lower/flatten/smooth) or paint materials with a
// brush that follows the terrain. Strokes are previewed locally at once and committed to the document on release;
// the server result then replaces the preview. Ctrl inverts raise/lower, Shift smooths, flatten levels to the height
// under the first point, [ and ] resize the brush, R rotates the selected object. What is selected has handles: a cone
// that lifts it (an island changes altitude) and an arrow that turns it. Islands are dragged with everything on top.
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { useQuery } from '@tanstack/react-query'
import * as THREE from 'three'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { Box, Eye, EyeOff, Footprints, Loader2, Mountain, Orbit, RotateCcw, ScanEye, Sun, Swords, Timer, Trees } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Slider } from '@/components/ui/slider'
import { tr } from '@/core/i18n'
import { cn } from '@/lib/utils'
import type { Selection } from '../draw'
import { objectTarget, rotationToward } from '../geometry'
import { isShaped, outlineLines } from '../shape'
import { mapApi, type Kind, type MapDoc, type Point } from '../types'
import { blockers, Props, ShadowUpdates, yaw, type Ground, type Instance, type ModelInfo, type TeamColor } from './props'
import {
  buildGeometry, fetchEdge, fetchHeights, groundAt, hasGround, loadLayers, loadSplat, MAX_LAYERS, paintDab, pickTerrain, refreshGeometry, sampleHeight,
  sculptDab, splatMaterial, type Heights, type SculptMode, type SplatData, type Surface,
} from './terrain'
import { HeroControls, TravelOverlay, type HeroInfo } from './hero'
import { Nav } from './nav'
import { WaterMeshes, Waters } from './Water'
import { VolumeMeshes } from './VolumeMeshes'
import { Volumes } from './volumes'
import { WalkControls, type Launch, type WalkState } from './walk'

type Picked = NonNullable<Selection>
export type Edit3D = {
  tool: string // 'select' | 'object' | 'island' | 'bridge' | 'tunnel' | 'sculpt' | 'paint' (others act like select here)
  sculpt: SculptMode
  brush: number
  strength: number
  material: string
  kind: string
  lineWidth: number // of the bridge or tunnel being drawn
  selection: Selection
  onSelect: (sel: Selection) => void
  /** `on`: the island or bridge under the point, null = the ground. */
  onPlace: (p: Point, on: string | null) => void
  /** Island: center and a point on the edge. Bridge and tunnel: both ends. */
  onSpan: (from: Point, to: Point) => void
  onStroke: (points: Point[], sculpt: SculptMode, height: number | null) => void
  /** A drag of the selection begins: the calls until onMoveEnd are one undo step. */
  onMoveStart: (sel: Picked, at: Point) => void
  onMove: (p: Point, on?: string | null) => void
  /** Meters up or down since the drag began; `altitude`: where the island was. */
  onLift: (dz: number, altitude: number | null) => void
  onRotate: (degrees: number) => void
  onMoveEnd: () => void
  onDuplicate: () => void
  onDelete: () => void
  onBrush: (radius: number) => void
}

const SPAN_TOOLS = ['island', 'bridge', 'tunnel']

type CamMode = 'orbit' | 'top' | 'walk' | 'hero'
const enc = encodeURIComponent

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

// ---------------------------------------------------------------- terrain mesh

function TerrainMesh({ hm, exag, holes, surface, splat, textureSize, onGeometry }: {
  hm: Heights
  exag: number
  holes: [number, number][]
  surface: Surface | null
  splat: SplatData | null
  textureSize: number
  onGeometry: (g: THREE.BufferGeometry) => void
}) {
  const gl = useThree((s) => s.gl)
  const material = useMemo(() => splatMaterial(), [])
  useEffect(() => () => material.dispose(), [material])
  const geo = useMemo(() => buildGeometry(hm, exag, holes), [hm, exag, holes])
  useEffect(() => {
    onGeometry(geo)
    return () => geo.dispose()
  }, [geo, onGeometry])
  const u = material.userData.uniforms
  u.uMapSize.value.set(hm.w, hm.h)

  // texture arrays: reloaded only when the material textures change
  const mats = surface?.materials ?? []
  const layerKey = mats.map((m) => m.albedo_url).join('|') + `@${textureSize}`
  const [layers, setLayers] = useState<{ key: string; albedo: THREE.DataArrayTexture; normal: THREE.DataArrayTexture } | null>(null)
  useEffect(() => {
    if (!mats.length) return
    let live = true
    loadLayers(mats, textureSize, gl.capabilities.getMaxAnisotropy()).then((l) => {
      if (!live) {
        l.albedo.dispose()
        l.normal.dispose()
        return
      }
      setLayers((old) => {
        old?.albedo.dispose()
        old?.normal.dispose()
        return { key: layerKey, ...l }
      })
    }).catch(() => { /* keeps the previous textures */ })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layerKey, gl])
  useEffect(() => () => { layers?.albedo.dispose(); layers?.normal.dispose() }, [layers])

  if (layers && splat) {
    u.uAlbedo.value = layers.albedo
    u.uNormal.value = layers.normal
    u.uSplat.value = [0, 1, 2].map((i) => splat.pages[i]?.texture ?? splat.pages[0].texture)
    u.uCount.value = Math.min(MAX_LAYERS, mats.length, layers.albedo.image.depth)
    u.uTiling.value = Array.from({ length: MAX_LAYERS }, (_, i) => mats[i]?.tiling ?? 4)
  } else {
    u.uCount.value = 0
  }
  return <mesh geometry={geo} material={material} receiveShadow castShadow={false} />
}

// ---------------------------------------------------------------- cameras

function CameraRig({ w, h, depth, mode, resetKey, targetRef }: { w: number; h: number; depth: number; mode: CamMode; resetKey: number; targetRef: React.MutableRefObject<THREE.Vector3> }) {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera
  const controls = useThree((s) => s.controls) as unknown as { target: THREE.Vector3; update: () => void } | null
  useEffect(() => {
    if (mode === 'walk' || mode === 'hero') return
    const s = Math.max(w, h, depth)
    camera.near = 0.3
    camera.far = s * 10
    camera.fov = 45
    if (mode === 'top') camera.position.set(w / 2, s * 1.15, h / 2 + 0.01)
    else if (depth > 0) {
      // the whole body, walls and all: far enough for a sphere around it to fit the narrower side of the view
      const half = Math.atan(Math.tan(Math.PI / 8) * Math.min(1, camera.aspect))
      const d = ((Math.hypot(w, h, depth) / 2) * 0.85) / Math.sin(half)
      camera.position.set(w / 2 - d * 0.56, -depth * 0.4 + d * 0.61, h / 2 + d * 0.56)
    } else camera.position.set(w * 0.5 - s * 0.55, s * 0.75, h * 0.5 + s * 0.55) // from the bottom-left base, MOBA-style
    camera.updateProjectionMatrix()
    if (controls) {
      controls.target.set(w / 2, mode === 'top' ? 0 : -depth * 0.4, h / 2)
      controls.update()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [camera, controls, w, h, depth, mode, resetKey])
  useFrame(() => {
    if (controls && mode !== 'walk' && mode !== 'hero') targetRef.current.copy(controls.target)
  })
  return null
}

// ---------------------------------------------------------------- editing

type Drag =
  | { mode: 'stroke'; points: Point[]; sculpt: SculptMode; target: number | null; paint: boolean }
  | { mode: 'move'; sel: Picked; plane: number | null } // plane: height an island is dragged at
  | { mode: 'lift'; y: number; perPixel: number; altitude: number | null }
  | { mode: 'turn' }
  | { mode: 'span'; from: THREE.Vector3 }

function BrushRing({ hm, exag, at, radius, color }: { hm: Heights; exag: number; at: THREE.Vector3; radius: number; color: string }) {
  const geo = useMemo(() => new THREE.BufferGeometry(), [])
  useEffect(() => () => geo.dispose(), [geo])
  const n = 72
  const pts = new Float32Array((n + 1) * 3)
  for (let i = 0; i <= n; i++) {
    const a = (i / n) * Math.PI * 2
    const x = at.x + Math.cos(a) * radius, z = at.z + Math.sin(a) * radius
    pts[i * 3] = x
    pts[i * 3 + 1] = sampleHeight(hm, x, z) * exag + 0.12
    pts[i * 3 + 2] = z
  }
  geo.setAttribute('position', new THREE.BufferAttribute(pts, 3))
  geo.computeBoundingSphere()
  return (
    <>
      <lineLoop geometry={geo}>
        <lineBasicMaterial color={color} depthTest={false} transparent opacity={0.95} toneMapped={false} />
      </lineLoop>
      <mesh position={[at.x, at.y + 0.1, at.z]} rotation={[-Math.PI / 2, 0, 0]} renderOrder={2}>
        <circleGeometry args={[Math.max(0.15, radius * 0.04), 16]} />
        <meshBasicMaterial color={color} depthTest={false} toneMapped={false} />
      </mesh>
    </>
  )
}

/** Flat line over the ground between two points: the bridge or tunnel being drawn. */
function SpanLine({ hm, exag, from, to, width }: { hm: Heights; exag: number; from: THREE.Vector3; to: THREE.Vector3; width: number }) {
  const geo = useMemo(() => new THREE.BufferGeometry(), [])
  useEffect(() => () => geo.dispose(), [geo])
  const n = 48
  const pts = new Float32Array(n * 2 * 3)
  const len = Math.max(1e-6, Math.hypot(to.x - from.x, to.z - from.z))
  const sx = (-(to.z - from.z) / len) * width / 2, sz = ((to.x - from.x) / len) * width / 2
  const idx: number[] = []
  for (let i = 0; i < n; i++) {
    const t = i / (n - 1)
    const x = from.x + (to.x - from.x) * t, z = from.z + (to.z - from.z) * t
    const y = Math.max(sampleHeight(hm, x, z) * exag, from.y + (to.y - from.y) * t) + 0.2
    pts.set([x - sx, y, z - sz, x + sx, y, z + sz], i * 6)
    if (i) idx.push(i * 2 - 2, i * 2 - 1, i * 2, i * 2 - 1, i * 2 + 1, i * 2)
  }
  geo.setAttribute('position', new THREE.BufferAttribute(pts, 3))
  geo.setIndex(idx)
  geo.computeBoundingSphere()
  return (
    <mesh geometry={geo} renderOrder={2}>
      <meshBasicMaterial color="#ffd43b" transparent opacity={0.55} depthTest={false} side={THREE.DoubleSide} toneMapped={false} />
    </mesh>
  )
}

/** Keeps its children about the same size on screen. */
function ScreenSize({ position, rotation, children }: { position: [number, number, number]; rotation?: [number, number, number]; children: React.ReactNode }) {
  const ref = useRef<THREE.Group>(null)
  useFrame(({ camera }) => {
    if (ref.current) ref.current.scale.setScalar(Math.max(0.4, ref.current.getWorldPosition(new THREE.Vector3()).distanceTo(camera.position) * 0.022))
  })
  return <group ref={ref} position={position} rotation={rotation}>{children}</group>
}

function Editor3D({ edit, hm, exag, volumes, volumeGroup, ground, geometry, splat, doc, kinds, objects, onPreview }: {
  edit: Edit3D
  hm: Heights
  exag: number
  volumes: Volumes
  volumeGroup: React.RefObject<THREE.Group | null>
  ground: Ground
  geometry: THREE.BufferGeometry | null
  splat: SplatData | null
  doc: MapDoc
  kinds: Map<string, Kind>
  objects: Instance[]
  onPreview: () => void
}) {
  const { camera, gl, controls } = useThree() as unknown as { camera: THREE.PerspectiveCamera; gl: THREE.WebGLRenderer; controls: { enabled: boolean } | null }
  const [cursor, setCursor] = useState<THREE.Vector3 | null>(null)
  const [span, setSpan] = useState<THREE.Vector3 | null>(null)
  const drag = useRef<Drag | null>(null)
  const moved = useRef<[number, number] | null>(null)
  const editRef = useRef(edit)
  editRef.current = edit
  const brushTool = edit.tool === 'sculpt' || edit.tool === 'paint'
  const matIndex = doc.materials.findIndex((m) => m.id === edit.material)

  const ray = useCallback((e: PointerEvent) => {
    const r = gl.domElement.getBoundingClientRect()
    const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1)
    const rc = new THREE.Raycaster()
    rc.setFromCamera(ndc, camera)
    return { ray: rc.ray, rc, px: [e.clientX - r.left, e.clientY - r.top] as [number, number], r }
  }, [gl, camera])

  /** The island, bridge or tunnel under the pointer, when it is in front of the terrain. */
  const pickVolume = useCallback((rc: THREE.Raycaster, ground: THREE.Vector3 | null) => {
    const hit = volumeGroup.current ? rc.intersectObject(volumeGroup.current, true)[0] : undefined
    if (!hit || (ground && ground.distanceTo(rc.ray.origin) < hit.distance - 0.05)) return null
    const { volume, kind } = hit.object.userData as { volume: string; kind: 'island' | 'bridge' | 'tunnel' | 'body' }
    if (kind === 'body') return null // the sides of the map are not a thing to select
    // the sides and the underside of an island count as the island, but nothing can stand there
    const up = !!hit.face && hit.face.normal.y > 0.3
    return { id: volume, kind, point: hit.point, distance: hit.distance, up }
  }, [volumeGroup])

  // handles of the selection: a cone over it (lift) and an arrow in front (turn, objects only)
  const sel = edit.selection?.type === 'object' ? objects.find((o) => o.id === edit.selection!.id) : undefined
  const selK = sel ? kinds.get(sel.kind) : undefined
  const isle = edit.selection?.type === 'island' ? doc.islands?.find((i) => i.id === edit.selection!.id) : undefined
  const selRadius = sel ? sel.radius ?? (selK?.radius ?? 1) * sel.scale : 0
  const handles = useMemo(() => {
    if (sel) {
      const y = ground(sel.x, sel.y, sel.on) + (sel.z ?? 0)
      const a = yaw(sel.rotation)
      const reach = selRadius * 1.3 + 0.8
      return {
        base: new THREE.Vector3(sel.x, y, sel.y),
        lift: new THREE.Vector3(sel.x, y + (selK?.height ?? 1.5) * sel.scale + 1.5, sel.y),
        turn: new THREE.Vector3(sel.x + Math.sin(a) * reach, y + 0.15, sel.y + Math.cos(a) * reach),
      }
    }
    if (isle?.polygon.length) {
      const n = isle.polygon.length
      const cx = isle.polygon.reduce((q, p) => q + p[0], 0) / n, cy = isle.polygon.reduce((q, p) => q + p[1], 0) / n
      const h = volumes.height(isle.id, cx, cy)
      if (h != null) return { base: new THREE.Vector3(cx, h * exag, cy), lift: new THREE.Vector3(cx, h * exag + 5, cy), turn: null }
    }
    return null
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel, selK, selRadius, isle, volumes, volumes.shifts, exag, ground])
  const handlesRef = useRef(handles)
  handlesRef.current = handles

  const pickHandle = useCallback((px: [number, number], r: DOMRect): 'lift' | 'turn' | null => {
    const h = handlesRef.current
    if (!h) return null
    for (const k of ['lift', 'turn'] as const) {
      const at = h[k]
      if (!at) continue
      const v = at.clone().project(camera)
      if (v.z < 1 && Math.hypot((v.x * 0.5 + 0.5) * r.width - px[0], (-v.y * 0.5 + 0.5) * r.height - px[1]) < 16) return k
    }
    return null
  }, [camera])

  const pickObject = useCallback((px: [number, number], r: DOMRect, before = Infinity): string | null => {
    let best: string | null = null
    let bestD = Infinity
    const v = new THREE.Vector3()
    const f = r.height / (2 * Math.tan((camera.fov * Math.PI) / 360))
    for (const o of objects) {
      const k = kinds.get(o.kind)
      const hgt = (k?.height ?? 1.5) * o.scale
      v.set(o.x, ground(o.x, o.y, o.on) + (o.z ?? 0) + hgt * 0.4, o.y)
      const dist = v.distanceTo(camera.position)
      if (dist > before + hgt + 2) continue // behind an island or a bridge
      v.project(camera)
      if (v.z > 1) continue
      const sx = (v.x * 0.5 + 0.5) * r.width, sy = (-v.y * 0.5 + 0.5) * r.height
      const rad = Math.max(12, (((o.radius ?? (k?.radius ?? 1) * o.scale) + 0.5) / dist) * f)
      const d = Math.hypot(sx - px[0], sy - px[1])
      if (d < rad && d < bestD) {
        bestD = d
        best = o.id ?? null
      }
    }
    return best
  }, [objects, kinds, ground, exag, camera])

  const dab = useCallback((p: THREE.Vector3, d: Extract<Drag, { mode: 'stroke' }>) => {
    const e = editRef.current
    if (d.paint) {
      if (splat && matIndex >= 0) paintDab(splat, matIndex, p.x, p.z, e.brush, e.strength)
    } else if (geometry && d.sculpt !== 'ramp') { // a ramp shows on release: it needs both ends
      const box = sculptDab(hm, doc.terrain.height_scale, d.sculpt, p.x, p.z, e.brush, e.strength, d.target)
      refreshGeometry(geometry, hm, exag, box)
      onPreview()
    }
  }, [splat, matIndex, geometry, hm, doc.terrain.height_scale, exag, onPreview])

  useEffect(() => {
    const el = gl.domElement
    const down = (e: PointerEvent) => {
      if (e.button !== 0) return
      const ed = editRef.current
      const { ray: rr, rc, px, r } = ray(e)
      const hit = pickTerrain(hm, exag, rr)
      const vol = pickVolume(rc, hit)
      if (SPAN_TOOLS.includes(ed.tool)) {
        const at = vol?.point ?? hit
        if (!at) return
        if (controls) controls.enabled = false
        el.setPointerCapture(e.pointerId)
        drag.current = { mode: 'span', from: at.clone() }
        setSpan(at.clone())
        return
      }
      if (ed.tool === 'object') {
        if (vol?.up && vol.kind !== 'tunnel') ed.onPlace([vol.point.x, vol.point.z], vol.id)
        else if (hit && !vol) ed.onPlace([hit.x, hit.z], null)
        if (controls) controls.enabled = false
        return
      }
      if (ed.tool === 'sculpt' || ed.tool === 'paint') {
        if (!hit) return
        if (controls) controls.enabled = false
        el.setPointerCapture(e.pointerId)
        let sculpt: SculptMode = ed.sculpt
        if (e.shiftKey) sculpt = 'smooth'
        else if ((e.ctrlKey || e.metaKey) && sculpt === 'raise') sculpt = 'lower'
        else if ((e.ctrlKey || e.metaKey) && sculpt === 'lower') sculpt = 'raise'
        const target = sculpt === 'flatten' ? sampleHeight(hm, hit.x, hit.z) : null
        const d: Drag = { mode: 'stroke', points: [[hit.x, hit.z]], sculpt, target, paint: ed.tool === 'paint' }
        drag.current = d
        dab(hit, d)
        return
      }
      const grab = pickHandle(px, r)
      const h = handlesRef.current
      if (grab && h && ed.selection) {
        if (controls) controls.enabled = false
        el.setPointerCapture(e.pointerId)
        ed.onMoveStart(ed.selection, [h.base.x, h.base.z])
        if (grab === 'turn') drag.current = { mode: 'turn' }
        else {
          const perPixel = (h.lift.distanceTo(camera.position) * 2 * Math.tan((camera.fov * Math.PI) / 360)) / r.height / exag
          drag.current = { mode: 'lift', y: e.clientY, perPixel: ed.selection.type === 'island' ? perPixel : perPixel * exag, altitude: ed.selection.type === 'island' ? volumes.islands.get(ed.selection.id)!.altitude + volumes.shift(ed.selection.id).dz : null }
        }
        return
      }
      const id = pickObject(px, r, vol?.distance)
      const picked: Selection = id ? { type: 'object', id } : vol ? { type: vol.kind, id: vol.id } : null
      ed.onSelect(picked)
      if (picked && (picked.type === 'object' || picked.type === 'island')) {
        const at = vol?.point ?? hit
        const o = id ? objects.find((x) => x.id === id) : undefined
        if (controls) controls.enabled = false
        el.setPointerCapture(e.pointerId)
        ed.onMoveStart(picked, o ? [o.x, o.y] : [at!.x, at!.z])
        drag.current = { mode: 'move', sel: picked, plane: picked.type === 'island' ? at!.y : null }
        moved.current = [e.clientX, e.clientY]
      }
    }
    const move = (e: PointerEvent) => {
      const { ray: rr, rc } = ray(e)
      const d = drag.current
      if (d?.mode === 'lift') {
        editRef.current.onLift((d.y - e.clientY) * d.perPixel, d.altitude)
        return
      }
      const plane = (y: number) => rr.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), -y), new THREE.Vector3())
      if (d?.mode === 'turn') {
        const base = handlesRef.current?.base
        const at = base && plane(base.y)
        if (at) editRef.current.onRotate(Math.round(e.shiftKey ? rotationToward(base.x, base.z, at.x, at.z) / 15 : rotationToward(base.x, base.z, at.x, at.z)) * (e.shiftKey ? 15 : 1) % 360)
        return
      }
      // a press that barely moves is a click: it must not nudge what it selects
      if (d?.mode === 'move' && moved.current) {
        if (Math.hypot(e.clientX - moved.current[0], e.clientY - moved.current[1]) < 4) return
        moved.current = null
      }
      if (d?.mode === 'move' && d.plane != null) {
        const at = plane(d.plane)
        if (at) editRef.current.onMove([at.x, at.z])
        return
      }
      const hit = pickTerrain(hm, exag, rr)
      const tool = editRef.current.tool
      const vol = tool === 'sculpt' || tool === 'paint' ? null : pickVolume(rc, hit)
      setCursor(vol?.point ?? hit)
      if (!d || (!hit && !vol) || d.mode === 'span') return
      if (d.mode === 'move') {
        const at = vol?.up && vol.kind !== 'tunnel' ? vol.point : hit
        if (at) editRef.current.onMove([Math.min(doc.size[0], Math.max(0, at.x)), Math.min(doc.size[1], Math.max(0, at.z))], at === hit ? null : vol!.id)
      } else if (hit) {
        const last = d.points[d.points.length - 1]
        if (Math.hypot(hit.x - last[0], hit.z - last[1]) >= Math.max(0.3, editRef.current.brush / 4)) {
          d.points.push([hit.x, hit.z])
          dab(hit, d)
        }
      }
    }
    const up = (e: PointerEvent) => {
      const d = drag.current
      drag.current = null
      if (controls) controls.enabled = true
      if (el.hasPointerCapture(e.pointerId)) el.releasePointerCapture(e.pointerId)
      if (!d) return
      if (d.mode === 'span') {
        setSpan(null)
        const { ray: rr, rc } = ray(e)
        const hit = pickTerrain(hm, exag, rr)
        const to = pickVolume(rc, hit)?.point ?? hit
        if (to) editRef.current.onSpan([d.from.x, d.from.z], [to.x, to.z])
      } else if (d.mode !== 'stroke') editRef.current.onMoveEnd()
      else {
        const target = d.target != null ? d.target / Math.max(1e-3, doc.terrain.height_scale) : null
        editRef.current.onStroke(d.points, d.sculpt, target)
      }
    }
    const leave = () => setCursor(null)
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return
      if (e.key === '[' || e.key === ']') {
        const ed = editRef.current
        ed.onBrush(Math.max(0.5, Math.round(ed.brush * (e.key === ']' ? 1.2 : 1 / 1.2) * 2) / 2))
      }
    }
    el.addEventListener('pointerdown', down, { capture: true })
    el.addEventListener('pointermove', move)
    el.addEventListener('pointerup', up)
    el.addEventListener('pointerleave', leave)
    window.addEventListener('keydown', key)
    return () => {
      el.removeEventListener('pointerdown', down, { capture: true })
      el.removeEventListener('pointermove', move)
      el.removeEventListener('pointerup', up)
      el.removeEventListener('pointerleave', leave)
      window.removeEventListener('keydown', key)
    }
  }, [gl, ray, pickObject, pickVolume, pickHandle, dab, hm, exag, volumes, objects, camera, controls, doc.size, doc.terrain.height_scale])

  const ghostK = kinds.get(edit.kind)
  return (
    <>
      {cursor && brushTool && (
        <BrushRing hm={hm} exag={exag} at={cursor} radius={edit.brush}
          color={edit.tool === 'paint' ? '#7dd3fc' : edit.sculpt === 'lower' ? '#fca5a5' : edit.sculpt === 'flatten' ? '#fde68a' : edit.sculpt === 'smooth' ? '#c4b5fd' : '#86efac'} />
      )}
      {cursor && edit.tool === 'object' && ghostK && (
        <mesh position={[cursor.x, cursor.y + (ghostK.height / 2), cursor.z]}>
          <cylinderGeometry args={[ghostK.radius, ghostK.radius, ghostK.height, 24, 1, true]} />
          <meshBasicMaterial color={ghostK.color} transparent opacity={0.35} depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
        </mesh>
      )}
      {cursor && edit.tool === 'island' && (
        <BrushRing hm={hm} exag={exag} at={span ?? cursor} color="#a5d8ff"
          radius={span ? Math.max(1, Math.hypot(cursor.x - span.x, cursor.z - span.z)) : Math.max(5, Math.max(...doc.size) * 0.08)} />
      )}
      {cursor && span && (edit.tool === 'bridge' || edit.tool === 'tunnel') && <SpanLine hm={hm} exag={exag} from={span} to={cursor} width={edit.lineWidth} />}
      {sel && handles && (
        <mesh position={[handles.base.x, handles.base.y + 0.15, handles.base.z]} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[selRadius * 1.05, selRadius * 1.05 + 0.25, 40]} />
          <meshBasicMaterial color="#facc15" depthTest={false} toneMapped={false} />
        </mesh>
      )}
      {handles?.turn && sel && (
        <ScreenSize position={handles.turn.toArray()} rotation={[0, yaw(sel.rotation), 0]}>
          <mesh rotation={[Math.PI / 2, 0, 0]} renderOrder={3}>
            <coneGeometry args={[0.4, 0.9, 16]} />
            <meshBasicMaterial color="#facc15" depthTest={false} toneMapped={false} />
          </mesh>
        </ScreenSize>
      )}
      {handles && (
        <ScreenSize position={handles.lift.toArray()}>
          <mesh renderOrder={3}>
            <coneGeometry args={[0.4, 0.9, 16]} />
            <meshBasicMaterial color="#4ade80" depthTest={false} toneMapped={false} />
          </mesh>
          <mesh position={[0, -0.7, 0]} renderOrder={3}>
            <cylinderGeometry args={[0.07, 0.07, 0.6, 8]} />
            <meshBasicMaterial color="#4ade80" depthTest={false} toneMapped={false} />
          </mesh>
        </ScreenSize>
      )}
    </>
  )
}

// ---------------------------------------------------------------- scene

/** Image-based light for the models: metallic PBR parts are black without something to reflect. */
function EnvLight({ intensity }: { intensity: number }) {
  const gl = useThree((st) => st.gl)
  const scene = useThree((st) => st.scene)
  useEffect(() => {
    const gen = new THREE.PMREMGenerator(gl)
    const room = new RoomEnvironment()
    const target = gen.fromScene(room, 0.04)
    scene.environment = target.texture
    return () => {
      scene.environment = null
      target.dispose()
      room.dispose()
      gen.dispose()
    }
  }, [gl, scene])
  useEffect(() => {
    scene.environmentIntensity = intensity
  }, [scene, intensity])
  return null
}

/** Tells when the terrain has been on screen: the first frame compiles the shaders and can take seconds. */
function FirstFrame({ onDrawn }: { onDrawn: () => void }) {
  const frames = useRef(0)
  useFrame(() => { if (++frames.current === 2) onDrawn() })
  return null
}

export function MapScene({ project, doc, mapRef, scatter, edit, className }: {
  project: string
  doc: MapDoc
  mapRef?: string | null // asset ref of the map version (its file: textures)
  scatter: Instance[]
  edit?: Edit3D
  className?: string
}) {
  const catalog = useQuery({ queryKey: ['map-catalog'], queryFn: mapApi.catalog, staleTime: Infinity })
  const kinds = useMemo(() => new Map<string, Kind>((catalog.data?.kinds ?? []).map((k) => [k.id, k])), [catalog.data])
  const [W, H] = doc.size
  const S = Math.max(W, H)

  // heights: only what changes the terrain
  const shaped = isShaped(doc)
  const hKey = useDebounced(JSON.stringify([doc.size, doc.outline, doc.seed, doc.terrain, doc.regions.map((r) => [r.kind, r.polygon, r.height, r.feather, r.depth, r.bank]), doc.paths, doc.tunnels]), 250)
  const [hm, setHm] = useState<Heights | null>(null)
  const [error, setError] = useState<string | null>(null)
  const docRef = useRef(doc)
  docRef.current = doc
  useEffect(() => {
    const ctl = new AbortController()
    const cut = outlineLines(docRef.current) ? fetchEdge(`/api/projects/${enc(project)}/map/edge.bin`, docRef.current, ctl.signal) : null
    Promise.all([fetchHeights(`/api/projects/${enc(project)}/map/heights.bin`, docRef.current, W, H, ctl.signal), cut])
      .then(([h, edge]) => { setHm({ ...h, edge }); setError(null) })
      .catch((e: unknown) => { if (!ctl.signal.aborted) setError(String(e instanceof Error ? e.message : e)) })
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hKey, project])

  // rivers, waterfalls and lakes
  const wKey = useDebounced(JSON.stringify([hKey, doc.body, doc.look?.water_color, doc.regions.map((r) => [r.water_material, r.water_opacity]), doc.materials]), 250)
  const [waters, setWaters] = useState(() => new Waters())
  useEffect(() => {
    const d = docRef.current
    if (!(isShaped(d) && d.terrain.water_level != null) && !d.paths.some((p) => p.kind === 'river' || p.kind === 'stream') && !d.regions.some((r) => r.kind === 'water')) {
      setWaters((w) => (w.bodies.length ? new Waters() : w))
      return
    }
    const ctl = new AbortController()
    mapApi.water(project, d, mapRef, ctl.signal).then((r) => setWaters(new Waters(r)))
      .catch((e: unknown) => { if (!ctl.signal.aborted) setError(String(e instanceof Error ? e.message : e)) })
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wKey, project, mapRef])
  useEffect(() => () => waters.dispose(), [waters])

  // islands, bridges and tunnels: what changes their meshes (and the ground they float over)
  const vKey = useDebounced(JSON.stringify([hKey, doc.body, doc.islands, doc.bridges, doc.materials.map((m) => [m.id, m.preset, m.tiling])]), 250)
  const [volumes, setVolumes] = useState(() => new Volumes())
  useEffect(() => {
    const d = docRef.current
    if (!d.islands?.length && !d.bridges?.length && !d.tunnels?.length && (d.body?.kind ?? 'none') === 'none') {
      setVolumes((v) => (v.meshes.length ? new Volumes() : v))
      return
    }
    const ctl = new AbortController()
    mapApi.volumes(project, d, ctl.signal).then((r) => setVolumes(new Volumes(r, d)))
      .catch((e: unknown) => { if (!ctl.signal.aborted) setError(String(e instanceof Error ? e.message : e)) })
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [vKey, project])
  useEffect(() => () => volumes.dispose(), [volumes])
  // while an island is dragged its mesh goes along; the server's new mesh takes over afterwards
  useMemo(() => volumes.follow(doc), [volumes, doc])
  const volumeGroup = useRef<THREE.Group>(null)

  // surface: splat weights + material texture urls
  const sKey = useDebounced(JSON.stringify([doc.size, doc.seed, doc.terrain, doc.materials, doc.paint, doc.paths, doc.regions, doc.tiles, doc.tunnels, doc.body]), 350)
  const [surface, setSurface] = useState<Surface | null>(null)
  const [splat, setSplat] = useState<SplatData | null>(null)
  useEffect(() => {
    const ctl = new AbortController()
    fetch(`/api/projects/${enc(project)}/map/surface`, {
      method: 'POST', signal: ctl.signal, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ doc: docRef.current, map: mapRef ?? null, splat_size: 1024, texture_size: 1024 }),
    })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
      .then(async (s: Surface) => {
        const sp = await loadSplat(s, docRef.current.size[0], docRef.current.size[1])
        if (ctl.signal.aborted) return
        setSurface(s)
        setSplat((old) => {
          old?.pages.forEach((p) => p.texture.dispose())
          return sp
        })
      })
      .catch(() => { /* keeps the previous surface */ })
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sKey, project, mapRef])

  // 3D models of the linked assets
  const items = useMemo<Instance[]>(() => doc.objects.map((o) => ({ ...o })), [doc.objects])
  const refs = useMemo(() => [...new Set([...items, ...scatter].map((i) => i.asset).filter((a): a is string => !!a))].sort(), [items, scatter])
  const resolved = useQuery({ queryKey: ['map-refs', project, refs.join('|')], queryFn: () => mapApi.resolve(project, refs), enabled: refs.length > 0, staleTime: 30_000,
    // the first time a model is used its light copies are still being made: it shows as a stand-in until they are ready
    refetchInterval: (query) => (Object.values(query.state.data ?? {}).some((r) => r?.lods_pending) ? 1500 : false) })
  const models = useMemo(() => {
    const m = new Map<string, ModelInfo>()
    for (const [ref, info] of Object.entries(resolved.data ?? {})) if (info?.is_3d && info.mesh_url && !info.lods_pending) m.set(ref, { url: info.mesh_url, lods: info.lod_urls })
    return m
  }, [resolved.data])

  const [showObjects, setShowObjects] = useState(true)
  const [showScatter, setShowScatter] = useState(true)
  const [mode, setMode] = useState<CamMode>('orbit')
  const [resetKey, setResetKey] = useState(0)
  const [walk, setWalk] = useState<WalkState>({ fly: false, speed: 6 })
  const [hd, setHd] = useState(true)
  const target = useRef(new THREE.Vector3(W / 2, 0, H / 2))
  /** Height of the ground, -Infinity past the edge of a map with a shape of its own. */
  const solid = useCallback((x: number, y: number) => (!hm ? 0 : shaped && (x < 0 || y < 0 || x > W || y > H) ? -Infinity : groundAt(hm, x, y)), [hm, shaped, W, H])
  /** Where walking starts: a camera that looks at the middle of a thick body looks below the ground. */
  const underfoot = (t: THREE.Vector3) => (hm && t.y < -depth * 0.3 && hasGround(hm, t.x, t.z) ? new THREE.Vector3(t.x, sampleHeight(hm, t.x, t.z), t.z) : t.clone())
  const depth = useMemo(() => {
    let low = 0
    for (const v of volumes.meshes) if (v.kind === 'body') for (const p of v.parts) low = Math.min(low, p.geometry.boundingBox?.min.y ?? 0)
    return -low
  }, [volumes])
  const maxH = hm ? hm.data.reduce((a, b) => (b > a ? b : a), 0) : 4
  // flat maps read as a slab from far away: exaggerate the relief a little by default (view only, not in walk mode)
  const [exagSet, setExag] = useState<number | null>(null)
  // decided once, on the first terrain: sculpting must not make the whole view jump
  const [autoExag, setAutoExag] = useState<number | null>(null)
  useEffect(() => {
    // sides and thickness are seen next to the relief: they keep their real proportions
    if (hm && autoExag == null) setAutoExag((docRef.current.body?.kind ?? 'none') !== 'none' ? 1 : Math.min(3, Math.max(1, Math.round(((S * 0.04) / Math.max(0.5, maxH)) * 2) / 2)))
  }, [hm, autoExag, S, maxH])
  const inside = mode === 'walk' || mode === 'hero' // seen from inside: real heights, no editing
  const [showTimes, setShowTimes] = useState(false)
  const exag = inside || showTimes ? 1 : exagSet ?? autoExag ?? 1
  const [geometry, setGeometry] = useState<THREE.BufferGeometry | null>(null)
  const [tick, setTick] = useState(0)
  const onPreview = useCallback(() => setTick((t) => (t + 1) % 1e6), [])

  const ground = useMemo<Ground>(() => (hm ? (x, y, on) => (volumes.height(on, x, y) ?? sampleHeight(hm, x, y)) * exag : () => 0),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [hm, exag, volumes, volumes.shifts])
  const teamColor = useMemo<TeamColor>(() => {
    const m = new Map(doc.teams.map((t) => [t.id, t.color]))
    return (t) => (t ? m.get(t) ?? null : null)
  }, [doc.teams])
  const walls = useMemo(() => blockers([...items, ...scatter], kinds, ground), [items, scatter, kinds, ground])
  const launches = useMemo<Launch[]>(() => doc.objects.flatMap((o) => {
    const to = o.kind === 'jump_pad' || o.kind === 'portal' ? objectTarget(o) : null
    if (!to) return []
    const on = (o.props.target_on as string | undefined) ?? volumes.islandAt(to[0], to[1])
    return [{ x: o.x, y: o.y, h: ground(o.x, o.y, o.on), radius: Math.max(0.8, (o.radius ?? (kinds.get(o.kind)?.radius ?? 1) * o.scale) * 0.8), to: [to[0], to[1], ground(to[0], to[1], on)] as Launch['to'], portal: o.kind === 'portal' }]
  }), [doc.objects, volumes, ground, kinds])

  // the hero camera and the travel times need to know where one can walk (only then: it takes a moment on big maps)
  const wantNav = (mode === 'hero' || showTimes) && !!hm
  const nav = useMemo(() => {
    if (!wantNav || !hm) return null
    const cell = W / (hm.cols - 1)
    const walls: [number, number, number, number][] = doc.paths.filter((p) => p.kind === 'wall' || p.kind === 'fence').flatMap((p) => p.points.slice(1).flatMap((b, i) => {
      const a = p.points[i], n = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 0.6))
      return Array.from({ length: n + 1 }, (_, k): [number, number, number, number] => {
        const x = a[0] + ((b[0] - a[0]) * k) / n, y = a[1] + ((b[1] - a[1]) * k) / n
        return [x, y, p.width / 2, sampleHeight(hm, x, y)]
      })
    }))
    const cy = H / (hm.rows - 1)
    const wade = 0.9 // deeper water stops the hero
    return new Nav({
      w: W, h: H, blockers: [...blockers([...items, ...scatter], kinds, (x, y, on) => volumes.height(on, x, y) ?? sampleHeight(hm, x, y)), ...walls],
      floors: (x, y) => volumes.floorsAt(x, y, solid(x, y), cell).filter((f) => f > Math.max(hm.water ?? -Infinity, waters.at(x, y, cell, cy) ?? -Infinity) - wade),
      jumps: launches.map((l) => ({ x: l.x, y: l.y, h: l.h, to: l.to, portal: l.portal })),
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wantNav, hm, solid, waters, volumes, volumes.shifts, items, scatter, kinds, doc.paths, launches, W, H])
  // a point with ground under it: the middle of the map, unless the shape has a hole there
  const middle = useMemo<Point>(() => {
    if (!hm || Number.isFinite(solid(W / 2, H / 2))) return [W / 2, H / 2]
    let best: Point = [W / 2, H / 2], d = Infinity
    for (let i = 0; i <= 40; i++) for (let j = 0; j <= 40; j++) {
      const p: Point = [(W * i) / 40, (H * j) / 40]
      const e = Math.hypot(p[0] - W / 2, p[1] - H / 2)
      if (e < d && Number.isFinite(solid(...p))) { best = p; d = e }
    }
    return best
  }, [hm, solid, W, H])
  // where each team starts: its spawn, else its core; without teams, the middle of the map
  const bases = useMemo(() => {
    const real = (x: number, y: number, on?: string | null) => (hm ? volumes.height(on, x, y) ?? sampleHeight(hm, x, y) : 0)
    const out = doc.teams.flatMap((t) => {
      const o = doc.objects.find((x) => x.team === t.id && x.kind === 'spawn') ?? doc.objects.find((x) => x.team === t.id && x.kind === 'core')
      return o ? [{ team: t, at: [o.x, o.y, real(o.x, o.y, o.on)] as [number, number, number] }] : []
    })
    if (out.length) return out
    const o = doc.objects.find((x) => x.kind === 'spawn' || x.kind === 'landing')
    const [x, y] = o ? [o.x, o.y] : middle
    return [{ team: { id: '', name: tr('Start'), color: '#38bdf8' }, at: [x, y, real(x, y, o?.on)] as [number, number, number] }]
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doc.teams, doc.objects, hm, volumes, volumes.shifts, W, H])
  const [heroSpeed, setHeroSpeed] = useState(6)
  const [sight, setSight] = useState(true)
  const [info, setInfo] = useState<HeroInfo | null>(null)
  const times = useMemo(() => nav && bases.map((b) => nav.times(...b.at, heroSpeed)), [nav, bases, heroSpeed])
  const heroNode = nav && info ? nav.nearest(info.x, info.y, info.h) : -1
  const tall = useMemo(() => (mode === 'hero' ? [...items, ...scatter].flatMap((i): [number, number, number, number, number][] => {
    const k = kinds.get(i.kind)
    const top = (k?.height ?? 0) * i.scale
    return k?.blocks && top > 1.5 ? [[i.x, i.y, Math.max(0.2, (i.radius ?? k.radius * i.scale) * 0.7), ground(i.x, i.y, i.on), top]] : []
  }) : []), [mode, items, scatter, kinds, ground])
  const heightAt = useCallback((x: number, y: number) => (hm ? sampleHeight(hm, x, y) : 0), [hm])
  const teamColors = useMemo(() => bases.map((b) => b.team.color), [bases])

  const look = doc.look
  const [daylight, setDaylight] = useState(false)
  const sky = daylight ? '#9fb4c8' : '#141926'
  // the look's tint is made to multiply a flat 2D render: at full strength it leaves lit 3D models almost black
  const sunColor = useMemo(() => (daylight ? '#fff6e6' : `#${new THREE.Color(look?.tint ?? '#ffffff').lerp(new THREE.Color('#ffffff'), 0.3).getHexString()}`), [daylight, look?.tint])
  const az = ((look?.sun_azimuth ?? 315) * Math.PI) / 180
  const alt = ((look?.sun_altitude ?? 45) * Math.PI) / 180
  // sun azimuth: degrees clockwise from north (-y)
  const sun: [number, number, number] = [W / 2 + Math.sin(az) * Math.cos(alt) * S, Math.sin(alt) * S, H / 2 - Math.cos(az) * Math.cos(alt) * S]
  const amb = daylight ? 1.1 : look?.ambient ?? 1
  const brushTool = !!edit && (edit.tool === 'sculpt' || edit.tool === 'paint' || edit.tool === 'object' || SPAN_TOOLS.includes(edit.tool))
  const [drawn, setDrawn] = useState(false)
  const loadingTex = !!hm && (!surface || !splat)

  return (
    <div className={cn('relative h-full min-h-[520px] w-full', className)}>
      <Canvas shadows dpr={[1, 2]} camera={{ fov: 45 }} gl={{ antialias: true }} onCreated={({ gl }) => { gl.toneMapping = THREE.ACESFilmicToneMapping; gl.toneMappingExposure = 1.05 }}>
        <color attach="background" args={[sky]} />
        <fog attach="fog" args={[sky, mode === 'walk' ? 40 : depth ? Math.hypot(W, H, depth) * 2 : S * 1.1, mode === 'walk' ? S * 0.9 : depth ? Math.hypot(W, H, depth) * 5 : S * 3.2]} />
        <EnvLight intensity={daylight ? 0.5 : 0.32} />
        <hemisphereLight args={['#c9d2ee', '#4a443e', 0.55 * amb + 0.15]} />
        <ambientLight intensity={0.18} />
        <directionalLight position={sun} intensity={2.2 * amb + 0.5} color={sunColor} castShadow
          shadow-mapSize={[4096, 4096]} shadow-bias={-0.0004} shadow-normalBias={0.04}
          shadow-camera-left={-S * 0.75} shadow-camera-right={S * 0.75} shadow-camera-top={S * 0.75} shadow-camera-bottom={-S * 0.75}
          shadow-camera-far={S * 3}>
          <object3D attach="target" position={[W / 2, 0, H / 2]} />
        </directionalLight>
        {hm && (
          <Suspense fallback={null}>
            <TerrainMesh hm={hm} exag={exag} holes={volumes.holes} surface={surface} splat={hd ? splat : null} textureSize={1024} onGeometry={setGeometry} />
          </Suspense>
        )}
        <VolumeMeshes volumes={volumes} exag={exag} surface={hd ? surface : null} selected={edit?.selection?.id ?? null} groupRef={volumeGroup} />
        {/* ground beyond the map edges so the map does not float in a void; a map with a shape or a body does */}
        {!shaped && <mesh rotation={[-Math.PI / 2, 0, 0]} position={[W / 2, -0.05, H / 2]} receiveShadow>
          <planeGeometry args={[S * 8, S * 8]} />
          <meshStandardMaterial color="#14161c" roughness={1} />
        </mesh>}
        {hm?.water != null && !shaped && (
          <mesh rotation={[-Math.PI / 2, 0, 0]} position={[W / 2, hm.water * exag, H / 2]}>
            <planeGeometry args={[W, H]} />
            <meshStandardMaterial color={look?.water_color ?? '#1d3346'} transparent opacity={0.78} roughness={0.08} metalness={0.35} />
          </mesh>
        )}
        <WaterMeshes waters={waters} exag={exag} color={look?.water_color ?? '#2b5d78'} />
        {hm && kinds.size > 0 && showObjects && <Props items={items} kinds={kinds} models={models} teamColor={teamColor} ground={ground} colors={look?.colors} />}
        {hm && kinds.size > 0 && showScatter && <Props items={scatter} kinds={kinds} models={models} teamColor={teamColor} ground={ground} colors={look?.colors} />}
        <ShadowUpdates deps={[items, scatter, kinds, models, ground, geometry, volumes, volumes.shifts, tick, showObjects, showScatter, W, H, look?.sun_azimuth, look?.sun_altitude]} />
        {mode === 'walk' && hm ? (
          <WalkControls ground={solid} open={shaped} spawn={[...middle, sampleHeight(hm, ...middle)]} sea={doc.body?.around === 'water' ? hm.water : null}
            floor={(x, y, feet) => volumes.floor(x, y, feet, solid(x, y), W / (hm.cols - 1))} launches={launches} w={W} h={H} blockers={walls} start={underfoot(target.current)}
            onExit={() => setMode('orbit')} onState={setWalk} />
        ) : mode === 'hero' && hm ? (nav && (
          <HeroControls size={doc.size} nav={nav} ground={heightAt} floor={(x, y, feet) => volumes.floor(x, y, feet, solid(x, y), W / (hm.cols - 1))}
            pick={(rc) => {
              const hit = pickTerrain(hm, 1, rc.ray)
              const vol = volumeGroup.current ? rc.intersectObject(volumeGroup.current, true)[0] : undefined
              return vol && (!hit || hit.distanceTo(rc.ray.origin) > vol.distance - 0.05) ? vol.point : hit
            }}
            tall={tall} starts={bases.map((b) => b.at)} color={bases[0].team.color} speed={heroSpeed} sight={24} showSight={sight} onInfo={(i) => { setInfo(i); target.current.set(i.x, i.h, i.y) }} onExit={() => setMode('orbit')} />
        )) : (
          <OrbitControls makeDefault enableDamping maxPolarAngle={Math.PI * (shaped ? 0.88 : 0.49)} minDistance={2} maxDistance={S * 3}
            mouseButtons={{ LEFT: brushTool ? (null as unknown as THREE.MOUSE) : THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: brushTool ? THREE.MOUSE.ROTATE : THREE.MOUSE.PAN }} />
        )}
        {hm && !drawn && <FirstFrame onDrawn={() => setDrawn(true)} />}
        {showTimes && nav && times && geometry && <TravelOverlay nav={nav} times={times} colors={teamColors} geometry={geometry} w={W} h={H} heightAt={heightAt} />}
        <CameraRig w={W} h={H} depth={depth} mode={mode} resetKey={resetKey} targetRef={target} />
        {edit && hm && !inside && (
          <Editor3D edit={edit} hm={hm} exag={exag} volumes={volumes} volumeGroup={volumeGroup} ground={ground} geometry={geometry} splat={splat} doc={doc} kinds={kinds} objects={items} onPreview={onPreview} />
        )}
      </Canvas>
      <div className="absolute top-2 left-2 flex flex-wrap items-center gap-1 rounded-md overlay p-1 text-xs">
        <Button size="xs" variant={mode === 'orbit' ? 'secondary' : 'ghost'} onClick={() => setMode('orbit')} aria-pressed={mode === 'orbit'} title={tr('Orbit camera')}>
          <Orbit />{' '}{tr('Orbit')}
        </Button>
        <Button size="xs" variant={mode === 'top' ? 'secondary' : 'ghost'} onClick={() => setMode('top')} aria-pressed={mode === 'top'}>
          <ScanEye />{' '}{tr('Top view')}
        </Button>
        <Button size="xs" variant={mode === 'walk' ? 'secondary' : 'ghost'} onClick={() => setMode(mode === 'walk' ? 'orbit' : 'walk')} aria-pressed={mode === 'walk'}
          title={tr('Walk or fly through the map (first person)')}>
          <Footprints />{' '}{tr('Walk / fly')}
        </Button>
        <Button size="xs" variant={mode === 'hero' ? 'secondary' : 'ghost'} onClick={() => setMode(mode === 'hero' ? 'orbit' : 'hero')} aria-pressed={mode === 'hero'}
          title={tr('The camera of a MOBA: click where the hero should go')}>
          <Swords />{' '}{tr('Hero')}
        </Button>
        <Button size="xs" variant={showTimes ? 'secondary' : 'ghost'} onClick={() => setShowTimes(!showTimes)} aria-pressed={showTimes}
          title={tr('Colors the ground by the team that gets there first; white where both arrive together. A stripe is 5 seconds.')}>
          <Timer />{' '}{tr('Travel times')}
        </Button>
        <Button size="icon-xs" variant="ghost" title={tr('Reset view')} aria-label={tr('Reset view')} onClick={() => { setMode((m) => (m === 'walk' || m === 'hero' ? 'orbit' : m)); setResetKey((k) => k + 1) }}><RotateCcw /></Button>
        <span className="mx-1 h-4 w-px bg-border" />
        <Button size="xs" variant={showObjects ? 'secondary' : 'ghost'} onClick={() => setShowObjects(!showObjects)} aria-pressed={showObjects}>
          {showObjects ? <Eye /> : <EyeOff />}{' '}{tr('Objects')}
        </Button>
        <Button size="xs" variant={showScatter ? 'secondary' : 'ghost'} onClick={() => setShowScatter(!showScatter)} aria-pressed={showScatter}>
          <Trees />{' '}{tr('Scatter')}
        </Button>
        <Button size="xs" variant={hd ? 'secondary' : 'ghost'} onClick={() => setHd(!hd)} aria-pressed={hd} title={tr('Material textures in high resolution')}>
          <Box />{' '}{tr('HD textures')}
        </Button>
        <Button size="xs" variant={daylight ? 'secondary' : 'ghost'} onClick={() => setDaylight(!daylight)} aria-pressed={daylight} title={tr('Neutral light to edit dark maps (view only)')}>
          <Sun />{' '}{tr('Daylight')}
        </Button>
        {!inside && !showTimes && (
          <span className="ml-2 flex items-center gap-1.5" title={tr('Vertical exaggeration of the relief (view only)')}>
            <Mountain className="size-3.5" />
            <Slider className="w-20" min={1} max={6} step={0.5} value={[exag]} onValueChange={(v) => setExag(Array.isArray(v) ? v[0] : (v as number))} />
            <span className="w-8 font-mono">{exag}×</span>
          </span>
        )}
      </div>
      {mode === 'walk' && (
        <div className="pointer-events-none absolute right-2 bottom-2 left-2 flex justify-center">
          <p className="rounded bg-black/65 px-3 py-1.5 text-center text-[11px] text-white/90">
            {walk.fly ? tr('Flying') : tr('Walking')} · {tr('speed {speed} m/s', { speed: walk.speed.toFixed(1) })} ·{' '}
            {tr('Mouse looks · WASD moves · Shift runs · Space jumps/rises · C descends · F walk/fly · wheel speed · Esc leaves')}
          </p>
        </div>
      )}
      {mode === 'walk' && <div className="pointer-events-none absolute top-1/2 left-1/2 size-1.5 -translate-1/2 rounded-full bg-white/80" />}
      {mode === 'hero' && (
        <div className="absolute right-2 bottom-2 left-2 flex justify-center">
          <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 rounded bg-black/70 px-3 py-1.5 text-[11px] text-white/90">
            {times && bases.map((b, i) => (
              <span key={b.team.id} className="flex items-center gap-1 font-mono">
                <span className="size-2 rounded-full" style={{ background: b.team.color }} />
                {b.team.name} {heroNode >= 0 && Number.isFinite(times[i][heroNode]) ? `${times[i][heroNode].toFixed(1)} s` : '—'}
              </span>
            ))}
            <label className="flex items-center gap-1">{tr('speed (m/s)')}
              <input type="number" min={1} max={30} step={0.5} value={heroSpeed} className="h-5 w-12 rounded border border-white/25 bg-transparent px-1"
                onChange={(e) => { const v = parseFloat(e.target.value); if (v >= 1 && v <= 30) setHeroSpeed(v) }} />
            </label>
            <label className="flex items-center gap-1"><input type="checkbox" checked={sight} onChange={(e) => setSight(e.target.checked)} />{tr('vision')}</label>
            <span className="text-white/65">{tr('Click moves the hero · Q/E turn · wheel closer · 1/2 bases · S stops · Esc leaves')}</span>
          </div>
        </div>
      )}
      {(loadingTex || !drawn) && !error && (
        <p role="status" className={drawn ? 'absolute right-2 bottom-10 flex items-center gap-1 rounded overlay px-2 py-1 text-xs text-muted-foreground' : 'pointer-events-none absolute inset-0 flex items-center justify-center gap-2 text-sm text-white/80'}>
          <Loader2 className="size-3 animate-spin" />{!drawn ? tr('Loading terrain…') : tr('Loading textures…')}
        </p>
      )}
      {error && <p className="absolute right-2 bottom-10 rounded bg-destructive/90 px-2 py-1 text-[11px] text-white">{error}</p>}
      {edit && !inside && (
        <p className="pointer-events-none absolute right-2 bottom-2 max-w-[60%] rounded bg-background/75 px-2 py-0.5 text-right text-[10px] text-muted-foreground">
          {edit.tool === 'sculpt' ? tr('Drag to sculpt · Ctrl inverts · Shift smooths · [ ] brush size · right button orbits')
            : edit.tool === 'paint' ? tr('Drag to paint · [ ] brush size · right button orbits')
              : edit.tool === 'object' ? tr('Click to place, on the ground or on an island · right button orbits')
                : edit.tool === 'island' ? tr('Drag from the center to the edge of the new island · right button orbits')
                  : edit.tool === 'bridge' || edit.tool === 'tunnel' ? tr('Drag from one end to the other · right button orbits')
                    : tr('Click to select, drag to move · green cone: height · yellow arrow or R: turn · Ctrl+D duplicates · Delete removes')}
        </p>
      )}
    </div>
  )
}
