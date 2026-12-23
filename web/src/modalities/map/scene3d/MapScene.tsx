// The 3D map scene shared by the asset viewer and the editor: terrain from the document (heights.bin + splat
// surface with HD material textures), water, objects and scatter (generated 3D models or stand-ins), theme lighting
// with shadows and fog, and three cameras — orbit, top, and walk/fly in first person.
//
// With `edit`, the scene is also an editor (like in-game building tools): select and drag objects over the ground,
// place the chosen kind with a ghost preview, and sculpt (raise/lower/flatten/smooth) or paint materials with a
// brush that follows the terrain. Strokes are previewed locally at once and committed to the document on release;
// the server result then replaces the preview. Ctrl inverts raise/lower, Shift smooths, flatten levels to the height
// under the first point, [ and ] resize the brush, R rotates the selected object.
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { useQuery } from '@tanstack/react-query'
import * as THREE from 'three'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { Box, Eye, EyeOff, Footprints, Loader2, Mountain, Orbit, RotateCcw, ScanEye, Sun, Trees } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Slider } from '@/components/ui/slider'
import { tr } from '@/core/i18n'
import { cn } from '@/lib/utils'
import { mapApi, type Kind, type MapDoc, type Point } from '../types'
import { blockers, Props, ShadowUpdates, yaw, type Instance, type ModelInfo, type TeamColor } from './props'
import {
  buildGeometry, fetchHeights, loadLayers, loadSplat, MAX_LAYERS, paintDab, pickTerrain, refreshGeometry, sampleHeight,
  sculptDab, splatMaterial, type Heights, type SculptMode, type SplatData, type Surface,
} from './terrain'
import { WalkControls, type WalkState } from './walk'

export type Edit3D = {
  tool: string // 'select' | 'object' | 'sculpt' | 'paint' (other editor tools act like select here)
  sculpt: SculptMode
  brush: number
  strength: number
  material: string
  kind: string
  selection: string | null // selected object id
  onSelect: (id: string | null) => void
  onPlace: (p: Point) => void
  onStroke: (points: Point[], sculpt: SculptMode, height: number | null) => void
  onMoveStart: (id: string) => void
  onMove: (id: string, p: Point) => void
  onMoveEnd: () => void
  onBrush: (radius: number) => void
}

type CamMode = 'orbit' | 'top' | 'walk'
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

function TerrainMesh({ hm, exag, surface, splat, textureSize, onGeometry }: {
  hm: Heights
  exag: number
  surface: Surface | null
  splat: SplatData | null
  textureSize: number
  onGeometry: (g: THREE.BufferGeometry) => void
}) {
  const gl = useThree((s) => s.gl)
  const material = useMemo(() => splatMaterial(), [])
  useEffect(() => () => material.dispose(), [material])
  const geo = useMemo(() => buildGeometry(hm, exag), [hm, exag])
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

function CameraRig({ w, h, mode, resetKey, targetRef }: { w: number; h: number; mode: CamMode; resetKey: number; targetRef: React.MutableRefObject<THREE.Vector3> }) {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera
  const controls = useThree((s) => s.controls) as unknown as { target: THREE.Vector3; update: () => void } | null
  useEffect(() => {
    if (mode === 'walk') return
    const s = Math.max(w, h)
    camera.near = 0.3
    camera.far = s * 10
    camera.fov = 45
    if (mode === 'top') camera.position.set(w / 2, s * 1.15, h / 2 + 0.01)
    else camera.position.set(w * 0.5 - s * 0.55, s * 0.75, h * 0.5 + s * 0.55) // from the bottom-left base, MOBA-style
    camera.updateProjectionMatrix()
    if (controls) {
      controls.target.set(w / 2, 0, h / 2)
      controls.update()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [camera, controls, w, h, mode, resetKey])
  useFrame(() => {
    if (controls && mode !== 'walk') targetRef.current.copy(controls.target)
  })
  return null
}

// ---------------------------------------------------------------- editing

type Drag =
  | { mode: 'stroke'; points: Point[]; sculpt: SculptMode; target: number | null; paint: boolean }
  | { mode: 'move'; id: string }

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

function Editor3D({ edit, hm, exag, geometry, splat, doc, kinds, objects, onPreview }: {
  edit: Edit3D
  hm: Heights
  exag: number
  geometry: THREE.BufferGeometry | null
  splat: SplatData | null
  doc: MapDoc
  kinds: Map<string, Kind>
  objects: Instance[]
  onPreview: () => void
}) {
  const { camera, gl, controls } = useThree() as unknown as { camera: THREE.PerspectiveCamera; gl: THREE.WebGLRenderer; controls: { enabled: boolean } | null }
  const [cursor, setCursor] = useState<THREE.Vector3 | null>(null)
  const drag = useRef<Drag | null>(null)
  const editRef = useRef(edit)
  editRef.current = edit
  const brushTool = edit.tool === 'sculpt' || edit.tool === 'paint'
  const matIndex = doc.materials.findIndex((m) => m.id === edit.material)

  const ray = useCallback((e: PointerEvent) => {
    const r = gl.domElement.getBoundingClientRect()
    const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1)
    const rc = new THREE.Raycaster()
    rc.setFromCamera(ndc, camera)
    return { ray: rc.ray, px: [e.clientX - r.left, e.clientY - r.top] as [number, number], r }
  }, [gl, camera])

  const pickObject = useCallback((px: [number, number], r: DOMRect): string | null => {
    let best: string | null = null
    let bestD = Infinity
    const v = new THREE.Vector3()
    const f = r.height / (2 * Math.tan((camera.fov * Math.PI) / 360))
    for (const o of objects) {
      const k = kinds.get(o.kind)
      const hgt = (k?.height ?? 1.5) * o.scale
      v.set(o.x, sampleHeight(hm, o.x, o.y) * exag + hgt * 0.4, o.y)
      const dist = v.distanceTo(camera.position)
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
  }, [objects, kinds, hm, exag, camera])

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
      const { ray: rr, px, r } = ray(e)
      const hit = pickTerrain(hm, exag, rr)
      if (ed.tool === 'object') {
        if (hit) ed.onPlace([hit.x, hit.z])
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
      const id = pickObject(px, r)
      ed.onSelect(id)
      if (id) {
        if (controls) controls.enabled = false
        el.setPointerCapture(e.pointerId)
        ed.onMoveStart(id)
        drag.current = { mode: 'move', id }
      }
    }
    const move = (e: PointerEvent) => {
      const { ray: rr } = ray(e)
      const hit = pickTerrain(hm, exag, rr)
      setCursor(hit)
      const d = drag.current
      if (!d || !hit) return
      if (d.mode === 'move') {
        editRef.current.onMove(d.id, [Math.min(doc.size[0], Math.max(0, hit.x)), Math.min(doc.size[1], Math.max(0, hit.z))])
      } else {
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
      if (d.mode === 'move') editRef.current.onMoveEnd()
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
  }, [gl, ray, pickObject, dab, hm, exag, controls, doc.size, doc.terrain.height_scale])

  const sel = edit.selection ? objects.find((o) => o.id === edit.selection) : undefined
  const selK = sel ? kinds.get(sel.kind) : undefined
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
      {sel && (
        <group position={[sel.x, sampleHeight(hm, sel.x, sel.y) * exag + 0.15, sel.y]} rotation={[0, yaw(sel.rotation), 0]}>
          <mesh rotation={[-Math.PI / 2, 0, 0]}>
            <ringGeometry args={[(sel.radius ?? (selK?.radius ?? 1) * sel.scale) * 1.05, (sel.radius ?? (selK?.radius ?? 1) * sel.scale) * 1.05 + 0.25, 40]} />
            <meshBasicMaterial color="#facc15" depthTest={false} toneMapped={false} />
          </mesh>
          {/* facing arrow: rotation 0 faces +y */}
          <mesh position={[0, 0, (sel.radius ?? (selK?.radius ?? 1) * sel.scale) * 1.3 + 0.4]} rotation={[Math.PI / 2, 0, 0]}>
            <coneGeometry args={[0.35, 0.8, 3]} />
            <meshBasicMaterial color="#facc15" depthTest={false} toneMapped={false} />
          </mesh>
        </group>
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
  const hKey = useDebounced(JSON.stringify([doc.size, doc.seed, doc.terrain, doc.regions.map((r) => [r.polygon, r.height, r.feather]), doc.paths]), 250)
  const [hm, setHm] = useState<Heights | null>(null)
  const [error, setError] = useState<string | null>(null)
  const docRef = useRef(doc)
  docRef.current = doc
  useEffect(() => {
    const ctl = new AbortController()
    fetchHeights(`/api/projects/${enc(project)}/map/heights.bin`, docRef.current, W, H, ctl.signal)
      .then((h) => { setHm(h); setError(null) })
      .catch((e: unknown) => { if (!ctl.signal.aborted) setError(String(e instanceof Error ? e.message : e)) })
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hKey, project])

  // surface: splat weights + material texture urls
  const sKey = useDebounced(JSON.stringify([doc.size, doc.seed, doc.terrain, doc.materials, doc.paint, doc.paths, doc.regions, doc.tiles]), 350)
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
  const maxH = hm ? hm.data.reduce((a, b) => (b > a ? b : a), 0) : 4
  // flat maps read as a slab from far away: exaggerate the relief a little by default (view only, not in walk mode)
  const [exagSet, setExag] = useState<number | null>(null)
  // decided once, on the first terrain: sculpting must not make the whole view jump
  const [autoExag, setAutoExag] = useState<number | null>(null)
  useEffect(() => {
    if (hm && autoExag == null) setAutoExag(Math.min(3, Math.max(1, Math.round(((S * 0.04) / Math.max(0.5, maxH)) * 2) / 2)))
  }, [hm, autoExag, S, maxH])
  const exag = mode === 'walk' ? 1 : exagSet ?? autoExag ?? 1
  const [geometry, setGeometry] = useState<THREE.BufferGeometry | null>(null)
  const [tick, setTick] = useState(0)
  const onPreview = useCallback(() => setTick((t) => (t + 1) % 1e6), [])

  const ground = useMemo(() => (hm ? (x: number, y: number) => sampleHeight(hm, x, y) * exag : () => 0), [hm, exag])
  const teamColor = useMemo<TeamColor>(() => {
    const m = new Map(doc.teams.map((t) => [t.id, t.color]))
    return (t) => (t ? m.get(t) ?? null : null)
  }, [doc.teams])
  const walls = useMemo(() => blockers([...items, ...scatter], kinds), [items, scatter, kinds])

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
  const brushTool = !!edit && (edit.tool === 'sculpt' || edit.tool === 'paint' || edit.tool === 'object')
  const loadingTex = !!hm && (!surface || !splat)

  return (
    <div className={cn('relative h-full min-h-[520px] w-full', className)}>
      <Canvas shadows dpr={[1, 2]} camera={{ fov: 45 }} gl={{ antialias: true }} onCreated={({ gl }) => { gl.toneMapping = THREE.ACESFilmicToneMapping; gl.toneMappingExposure = 1.05 }}>
        <color attach="background" args={[sky]} />
        <fog attach="fog" args={[sky, mode === 'walk' ? 40 : S * 1.1, mode === 'walk' ? S * 0.9 : S * 3.2]} />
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
            <TerrainMesh hm={hm} exag={exag} surface={surface} splat={hd ? splat : null} textureSize={1024} onGeometry={setGeometry} />
          </Suspense>
        )}
        {/* ground beyond the map edges so the map does not float in a void */}
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[W / 2, -0.05, H / 2]} receiveShadow>
          <planeGeometry args={[S * 8, S * 8]} />
          <meshStandardMaterial color="#14161c" roughness={1} />
        </mesh>
        {hm?.water != null && (
          <mesh rotation={[-Math.PI / 2, 0, 0]} position={[W / 2, hm.water * exag, H / 2]}>
            <planeGeometry args={[W, H]} />
            <meshStandardMaterial color={look?.water_color ?? '#1d3346'} transparent opacity={0.78} roughness={0.08} metalness={0.35} />
          </mesh>
        )}
        {hm && kinds.size > 0 && showObjects && <Props items={items} kinds={kinds} models={models} teamColor={teamColor} ground={ground} colors={look?.colors} />}
        {hm && kinds.size > 0 && showScatter && <Props items={scatter} kinds={kinds} models={models} teamColor={teamColor} ground={ground} colors={look?.colors} />}
        <ShadowUpdates deps={[items, scatter, kinds, models, ground, geometry, tick, showObjects, showScatter, W, H, look?.sun_azimuth, look?.sun_altitude]} />
        {mode === 'walk' && hm ? (
          <WalkControls ground={(x, y) => sampleHeight(hm, x, y)} w={W} h={H} blockers={walls} start={target.current.clone()}
            onExit={() => setMode('orbit')} onState={setWalk} />
        ) : (
          <OrbitControls makeDefault enableDamping maxPolarAngle={Math.PI * 0.49} minDistance={2} maxDistance={S * 3}
            mouseButtons={{ LEFT: brushTool ? (null as unknown as THREE.MOUSE) : THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: brushTool ? THREE.MOUSE.ROTATE : THREE.MOUSE.PAN }} />
        )}
        <CameraRig w={W} h={H} mode={mode} resetKey={resetKey} targetRef={target} />
        {edit && hm && mode !== 'walk' && (
          <Editor3D edit={edit} hm={hm} exag={exag} geometry={geometry} splat={splat} doc={doc} kinds={kinds} objects={items} onPreview={onPreview} />
        )}
      </Canvas>
      <div className="absolute top-2 left-2 flex flex-wrap items-center gap-1 rounded-md bg-background/80 p-1 text-xs backdrop-blur">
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
        <Button size="icon-xs" variant="ghost" title={tr('Reset view')} aria-label={tr('Reset view')} onClick={() => { setMode((m) => (m === 'walk' ? 'orbit' : m)); setResetKey((k) => k + 1) }}><RotateCcw /></Button>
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
        {mode !== 'walk' && (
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
      {(loadingTex || !hm) && !error && (
        <p className="absolute right-2 top-2 flex items-center gap-1 rounded bg-background/80 px-2 py-1 text-[11px] text-muted-foreground">
          <Loader2 className="size-3 animate-spin" />{!hm ? tr('Loading terrain…') : tr('Loading textures…')}
        </p>
      )}
      {error && <p className="absolute right-2 top-2 rounded bg-destructive/90 px-2 py-1 text-[11px] text-white">{error}</p>}
      {edit && mode !== 'walk' && (
        <p className="pointer-events-none absolute right-2 bottom-2 max-w-[60%] rounded bg-background/75 px-2 py-0.5 text-right text-[10px] text-muted-foreground">
          {edit.tool === 'sculpt' ? tr('Drag to sculpt · Ctrl inverts · Shift smooths · [ ] brush size · right button orbits')
            : edit.tool === 'paint' ? tr('Drag to paint · [ ] brush size · right button orbits')
              : edit.tool === 'object' ? tr('Click to place · right button orbits')
                : tr('Click an object to select it, drag to move it over the ground · R rotates · Delete removes')}
        </p>
      )}
    </div>
  )
}
