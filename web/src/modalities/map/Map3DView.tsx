// 3D view of a map asset: the terrain mesh (terrain.glb) textured with the top-down render without objects
// (base.png), water, theme lighting with shadows and fog, and every object and scatter instance as an instanced
// stand-in shape per kind (towers with team-colored roofs, glowing lamps and crystals, trees, graves...).
import { Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useThree } from '@react-three/fiber'
import { OrbitControls, useGLTF, useTexture } from '@react-three/drei'
import { useQuery } from '@tanstack/react-query'
import * as THREE from 'three'
import { Box, Eye, EyeOff, Mountain, RotateCcw, ScanEye, Trees } from 'lucide-react'
import type { AssetVersion } from '@/core/api'
import { Button } from '@/components/ui/button'
import { Slider } from '@/components/ui/slider'
import { tr } from '@/core/i18n'
import { useMapCatalog } from './MapEditor'
import type { Kind, MapDoc } from './types'

type Instance = { kind: string; x: number; y: number; rotation: number; scale: number; radius: number | null; team?: string | null }

/** Height sampler over the terrain.glb vertex grid (row-major: rows along Z = map y, columns along X = map x). */
export function heightSampler(pos: ArrayLike<number>, w: number, h: number): (x: number, y: number) => number {
  const n = pos.length / 3
  let cols = 0
  while (cols < n && Math.abs(pos[cols * 3 + 2]) < 1e-6) cols++
  cols = Math.max(2, cols)
  const rows = Math.max(2, Math.floor(n / cols))
  const at = (c: number, r: number) => pos[(r * cols + c) * 3 + 1]
  return (x, y) => {
    const fx = Math.min(cols - 1, Math.max(0, (x / w) * (cols - 1)))
    const fz = Math.min(rows - 1, Math.max(0, (y / h) * (rows - 1)))
    const c0 = Math.floor(fx), r0 = Math.floor(fz)
    const c1 = Math.min(cols - 1, c0 + 1), r1 = Math.min(rows - 1, r0 + 1)
    const tx = fx - c0, tz = fz - r0
    const top = at(c0, r0) * (1 - tx) + at(c1, r0) * tx
    const bot = at(c0, r1) * (1 - tx) + at(c1, r1) * tx
    return top * (1 - tz) + bot * tz
  }
}

// ---------------------------------------------------------------- stand-in shapes

type Geo = 'cyl' | 'cone' | 'box' | 'sphere' | 'oct' | 'rock' | 'pyramid'
/** One part of a stand-in: sizes are multiples of the footprint radius (x/z) and of the kind height (y). */
type Part = { geo: Geo; color: string; glow?: boolean; sx: number; sy: number; sz?: number; y?: number }

const STONE = '#5d5c66', DARK = '#2b2a30', WOOD = '#4a3828', LEAF = '#2e4a33', GOLD = '#ffcf7a'

const PARTS: Record<string, Part[]> = {
  tree: [{ geo: 'cyl', color: WOOD, sx: 0.14, sy: 0.4 }, { geo: 'cone', color: LEAF, sx: 0.95, sy: 0.75, y: 0.28 }],
  dead_tree: [{ geo: 'cyl', color: '#3a3029', sx: 0.13, sy: 0.85 }, { geo: 'cone', color: '#2a2420', sx: 0.6, sy: 0.45, y: 0.5 }],
  bush: [{ geo: 'sphere', color: '#2c472c', sx: 1, sy: 0.6 }],
  flowers: [{ geo: 'sphere', color: '#7a5a8c', sx: 0.8, sy: 0.3 }],
  rock: [{ geo: 'rock', color: '#66666c', sx: 0.9, sy: 0.8 }],
  cliff: [{ geo: 'rock', color: '#55555c', sx: 1, sy: 1 }],
  grave: [{ geo: 'box', color: '#7b7b84', sx: 0.5, sy: 1, sz: 0.18 }],
  statue: [{ geo: 'box', color: STONE, sx: 0.7, sy: 0.25, sz: 0.7 }, { geo: 'cyl', color: '#8a8a94', sx: 0.3, sy: 0.75, y: 0.25 }],
  fence: [{ geo: 'box', color: '#25252b', sx: 1, sy: 1, sz: 0.1 }],
  crate: [{ geo: 'box', color: WOOD, sx: 0.8, sy: 1, sz: 0.8 }],
  ruin: [{ geo: 'box', color: STONE, sx: 1, sy: 0.35, sz: 0.9 }, { geo: 'box', color: '#6a6974', sx: 0.25, sy: 1, sz: 0.25 }],
  building: [{ geo: 'box', color: '#4f4a52', sx: 0.85, sy: 0.75, sz: 0.85 }, { geo: 'pyramid', color: '#2f2a33', sx: 1.05, sy: 0.35, y: 0.75 }],
  lamp: [{ geo: 'cyl', color: '#1d1d22', sx: 0.08, sy: 0.92 }, { geo: 'sphere', color: GOLD, glow: true, sx: 0.28, sy: 0.12, y: 0.9 }],
  brazier: [{ geo: 'cyl', color: '#2a2a2e', sx: 0.45, sy: 0.45 }, { geo: 'cone', color: '#ff8a3a', glow: true, sx: 0.35, sy: 0.5, y: 0.45 }],
  tower: [
    { geo: 'cyl', color: STONE, sx: 0.62, sy: 0.75 },
    { geo: 'cone', color: 'team', sx: 0.8, sy: 0.3, y: 0.75 },
    { geo: 'sphere', color: 'team', glow: true, sx: 0.22, sy: 0.08, y: 0.6 },
  ],
  inhibitor: [{ geo: 'cyl', color: DARK, sx: 0.9, sy: 0.15 }, { geo: 'oct', color: 'team', glow: true, sx: 0.55, sy: 0.85, y: 0.15 }],
  core: [
    { geo: 'cyl', color: DARK, sx: 1, sy: 0.12 },
    { geo: 'cyl', color: STONE, sx: 0.7, sy: 0.2, y: 0.12 },
    { geo: 'oct', color: 'team', glow: true, sx: 0.55, sy: 0.75, y: 0.3 },
  ],
  spawn: [{ geo: 'cyl', color: 'team', glow: true, sx: 1, sy: 0.04 }],
  shop: [{ geo: 'box', color: '#5a4636', sx: 0.75, sy: 0.6, sz: 0.75 }, { geo: 'pyramid', color: 'team', sx: 0.95, sy: 0.35, y: 0.6 }],
  camp: [{ geo: 'cyl', color: '#3a2f25', sx: 1, sy: 0.05 }, { geo: 'sphere', color: 'kind', sx: 0.3, sy: 0.35, y: 0.05 }],
  buff_camp: [{ geo: 'cyl', color: '#3a2f25', sx: 1, sy: 0.05 }, { geo: 'sphere', color: 'kind', glow: true, sx: 0.4, sy: 0.5, y: 0.05 }],
  objective: [{ geo: 'cyl', color: '#29262e', sx: 1, sy: 0.06 }, { geo: 'oct', color: 'kind', glow: true, sx: 0.55, sy: 0.9, y: 0.06 }],
  river_spirit: [{ geo: 'sphere', color: 'kind', glow: true, sx: 0.5, sy: 0.6, y: 0.2 }],
  artifact: [{ geo: 'cyl', color: STONE, sx: 0.5, sy: 0.3 }, { geo: 'oct', color: 'kind', glow: true, sx: 0.35, sy: 0.6, y: 0.35 }],
  ward_spot: [{ geo: 'cone', color: 'kind', glow: true, sx: 0.35, sy: 1 }],
}

function partsFor(kind: Kind | undefined, id: string): Part[] {
  if (PARTS[id]) return PARTS[id]
  const shape = kind?.shape ?? 'box'
  const geo: Geo = shape === 'cylinder' ? 'cyl' : shape === 'cone' ? 'cone' : shape === 'sphere' ? 'sphere' : 'box'
  return [{ geo, color: 'kind', sx: 0.9, sy: 1, sz: 0.9 }]
}

function mainPart(parts: Part[]): number {
  for (let i = parts.length - 1; i >= 0; i--) if (!parts[i].glow && parts[i].color !== 'team') return i
  return -1
}

function geometry(g: Geo): THREE.BufferGeometry {
  // unit shapes: radius/half-size 1 on x/z, height 1, base at y = 0
  const out = g === 'cyl' ? new THREE.CylinderGeometry(1, 1, 1, 14)
    : g === 'cone' ? new THREE.ConeGeometry(1, 1, 12)
      : g === 'pyramid' ? new THREE.ConeGeometry(1, 1, 4)
        : g === 'sphere' ? new THREE.SphereGeometry(1, 14, 10)
          : g === 'oct' ? new THREE.OctahedronGeometry(1, 0)
            : g === 'rock' ? new THREE.DodecahedronGeometry(1, 0)
              : new THREE.BoxGeometry(2, 1, 2)
  if (g === 'pyramid') out.rotateY(Math.PI / 4)
  if (g === 'sphere' || g === 'oct' || g === 'rock') out.scale(1, 0.5, 1)
  out.translate(0, 0.5, 0)
  return out
}

type TeamColor = (team: string | null | undefined) => string | null
type Ground = (x: number, y: number) => number

function PartInstances({ part, items, kinds, teamColor, ground, main }: { part: Part; items: Instance[]; kinds: Map<string, Kind>; teamColor: TeamColor; ground: Ground; main?: string }) {
  const ref = useRef<THREE.InstancedMesh>(null)
  const geo = useMemo(() => geometry(part.geo), [part.geo])
  useEffect(() => () => geo.dispose(), [geo])
  useLayoutEffect(() => {
    const m = ref.current
    if (!m) return
    const mat = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3()
    const up = new THREE.Vector3(0, 1, 0)
    const c = new THREE.Color()
    items.forEach((it, i) => {
      const k = kinds.get(it.kind)
      const r = Math.max(0.15, it.radius ?? (k?.radius ?? 1) * it.scale)
      const h = Math.max(0.2, (k?.height ?? 1.5) * it.scale)
      s.set(part.sx * r, part.sy * h, (part.sz ?? part.sx) * r)
      // map rotation: degrees clockwise seen from above, 0 = facing +y (+Z) -> yaw = -rotation
      q.setFromAxisAngle(up, (-it.rotation * Math.PI) / 180)
      p.set(it.x, ground(it.x, it.y) + (part.y ?? 0) * h, it.y)
      m.setMatrixAt(i, mat.compose(p, q, s))
      const col = part.color === 'team' ? teamColor(it.team) ?? k?.color ?? '#9aa0b0'
        : part.color === 'kind' ? main ?? k?.color ?? '#9aa0b0' : main ?? part.color
      m.setColorAt(i, c.set(col))
    })
    m.instanceMatrix.needsUpdate = true
    if (m.instanceColor) m.instanceColor.needsUpdate = true
    m.computeBoundingSphere()
  }, [items, kinds, part, teamColor, ground, main])
  return (
    <instancedMesh ref={ref} args={[geo, undefined, items.length]} castShadow={!part.glow} receiveShadow={!part.glow}>
      {part.glow ? <meshBasicMaterial toneMapped={false} /> : <meshStandardMaterial roughness={0.85} metalness={0.05} />}
    </instancedMesh>
  )
}

function StandIns({ items, kinds, teamColor, ground, colors }: { items: Instance[]; kinds: Map<string, Kind>; teamColor: TeamColor; ground: Ground; colors?: Record<string, string> }) {
  const groups = useMemo(() => {
    const g = new Map<string, Instance[]>()
    for (const it of items) {
      const list = g.get(it.kind)
      if (list) list.push(it)
      else g.set(it.kind, [it])
    }
    return [...g.entries()]
  }, [items])
  return (
    <>
      {groups.flatMap(([kind, list]) => partsFor(kinds.get(kind), kind).map((part, i) => (
        // the theme color of a kind paints its main (last non-glowing) part: the foliage, the stone...
        <PartInstances key={`${kind}-${i}-${list.length}`} part={part} items={list} kinds={kinds} teamColor={teamColor} ground={ground}
          main={!part.glow && part.color !== 'team' && i === mainPart(partsFor(kinds.get(kind), kind)) ? colors?.[kind] : undefined} />
      )))}
    </>
  )
}

// ---------------------------------------------------------------- scene

function Terrain({ glbUrl, textureUrl, exag, onSampler }: { glbUrl: string; textureUrl: string; exag: number; onSampler: (pos: Float32Array) => void }) {
  const gltf = useGLTF(glbUrl)
  const tex = useTexture(textureUrl)
  const gl = useThree((s) => s.gl)
  const geo = useMemo(() => {
    let g: THREE.BufferGeometry | null = null
    gltf.scene.traverse((o) => {
      if (!g && (o as THREE.Mesh).isMesh) g = (o as THREE.Mesh).geometry
    })
    if (!g) return null
    // the exported mesh may carry no normals: lit materials would render it black
    const c = (g as THREE.BufferGeometry).clone()
    c.computeVertexNormals()
    return c
  }, [gltf])
  useEffect(() => () => geo?.dispose(), [geo])
  useEffect(() => {
    if (geo) onSampler(geo.getAttribute('position').array as Float32Array)
  }, [geo, onSampler])
  useEffect(() => {
    tex.colorSpace = THREE.SRGBColorSpace
    tex.flipY = false // glTF UV convention
    tex.anisotropy = gl.capabilities.getMaxAnisotropy()
    tex.needsUpdate = true
  }, [tex, gl])
  if (!geo) return null
  return (
    <mesh geometry={geo} scale={[1, exag, 1]} receiveShadow>
      {/* a little emissive keeps the painted top-down look readable at night */}
      <meshStandardMaterial map={tex} emissiveMap={tex} emissive="#ffffff" emissiveIntensity={0.35} roughness={0.95} metalness={0} />
    </mesh>
  )
}

function CameraRig({ w, h, top, resetKey }: { w: number; h: number; top: boolean; resetKey: number }) {
  const camera = useThree((s) => s.camera)
  const controls = useThree((s) => s.controls) as unknown as { target: THREE.Vector3; update: () => void } | null
  useEffect(() => {
    const s = Math.max(w, h)
    camera.near = 0.5
    camera.far = s * 8
    if (top) camera.position.set(w / 2, s * 1.25, h / 2 + 0.01)
    else camera.position.set(w * 0.5 - s * 0.6, s * 1.0, h * 0.5 + s * 0.6) // from the bottom-left base, MOBA-style
    camera.updateProjectionMatrix()
    if (controls) {
      controls.target.set(w / 2, 0, h / 2)
      controls.update()
    }
  }, [camera, controls, w, h, top, resetKey])
  return null
}

export function Map3DView({ asset }: { asset: AssetVersion }) {
  const file = (p: string) => asset.files.find((f) => f.path === p)
  const glb = file('terrain.glb')
  const base = file('base.png') ?? file('topdown.png')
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
  const catalog = useMapCatalog()
  const kinds = useMemo(() => new Map((catalog.data?.kinds ?? []).map((k) => [k.id, k])), [catalog.data])
  const doc = docQ.data
  const info = asset.extra?.map as { max_height_m?: number; water_height_m?: number | null } | undefined

  const [pos, setPos] = useState<Float32Array | null>(null)
  const [showObjects, setShowObjects] = useState(true)
  const [showScatter, setShowScatter] = useState(true)
  const [top, setTop] = useState(false)
  const [resetKey, setResetKey] = useState(0)
  const W = doc?.size[0] ?? 100, H = doc?.size[1] ?? 100
  const S = Math.max(W, H)
  // flat maps read as a slab in 3D: exaggerate the relief by default (view only)
  const [exag, setExag] = useState<number | null>(null)
  const autoExag = Math.min(4, Math.max(1, Math.round(((S * 0.05) / Math.max(0.5, info?.max_height_m ?? 4)) * 2) / 2))
  const ex = exag ?? autoExag

  const sampler = useMemo(() => (pos ? heightSampler(pos, W, H) : () => 0), [pos, W, H])
  const ground = useMemo<Ground>(() => (x, y) => sampler(x, y) * ex, [sampler, ex])
  const teamColor = useMemo<TeamColor>(() => {
    const m = new Map((doc?.teams ?? []).map((t) => [t.id, t.color]))
    return (t) => (t ? m.get(t) ?? null : null)
  }, [doc])
  const objects = useMemo<Instance[]>(() => doc?.objects ?? [], [doc])
  const scatter = useMemo<Instance[]>(() => scatterQ.data ?? [], [scatterQ.data])

  if (!glb || !base) return <p className="p-4 text-sm text-muted-foreground">{tr('No 3D terrain in this version.')}</p>
  const look = doc?.look
  const sky = '#0e1118'
  const az = ((look?.sun_azimuth ?? 315) * Math.PI) / 180
  const alt = ((look?.sun_altitude ?? 45) * Math.PI) / 180
  // sun azimuth: degrees clockwise from north (-y)
  const sun: [number, number, number] = [W / 2 + Math.sin(az) * Math.cos(alt) * S, Math.sin(alt) * S, H / 2 - Math.cos(az) * Math.cos(alt) * S]
  const amb = look?.ambient ?? 1
  const water = info?.water_height_m

  return (
    <div className="relative h-full min-h-[520px] w-full">
      <Canvas shadows dpr={[1, 2]} camera={{ fov: 40 }} gl={{ antialias: true }}>
        <color attach="background" args={[sky]} />
        <fog attach="fog" args={[sky, S * 1.1, S * 3.2]} />
        <hemisphereLight args={['#c9d2ee', '#3a3430', 1.1 * amb + 0.5]} />
        <ambientLight intensity={0.25} />
        <directionalLight
          position={sun}
          intensity={2.4 * amb + 0.8}
          color={look?.tint ?? '#ffffff'}
          castShadow
          shadow-mapSize={[2048, 2048]}
          shadow-bias={-0.0005}
          shadow-camera-left={-S * 0.75}
          shadow-camera-right={S * 0.75}
          shadow-camera-top={S * 0.75}
          shadow-camera-bottom={-S * 0.75}
          shadow-camera-far={S * 3}
        >
          <object3D attach="target" position={[W / 2, 0, H / 2]} />
        </directionalLight>
        <Suspense fallback={null}>
          <Terrain glbUrl={glb.url} textureUrl={base.url} exag={ex} onSampler={setPos} />
        </Suspense>
        {/* ground beyond the map edges so the map does not float in a void */}
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[W / 2, -0.05, H / 2]} receiveShadow>
          <planeGeometry args={[S * 6, S * 6]} />
          <meshStandardMaterial color="#14161c" roughness={1} />
        </mesh>
        {water != null && (
          <mesh rotation={[-Math.PI / 2, 0, 0]} position={[W / 2, water * ex, H / 2]}>
            <planeGeometry args={[W, H]} />
            <meshStandardMaterial color={look?.water_color ?? '#1d3346'} transparent opacity={0.72} roughness={0.15} metalness={0.3} />
          </mesh>
        )}
        {pos && kinds.size > 0 && showObjects && <StandIns items={objects} kinds={kinds} teamColor={teamColor} ground={ground} colors={look?.colors} />}
        {pos && kinds.size > 0 && showScatter && <StandIns items={scatter} kinds={kinds} teamColor={teamColor} ground={ground} colors={look?.colors} />}
        <OrbitControls makeDefault enableDamping maxPolarAngle={Math.PI * 0.47} minDistance={5} maxDistance={S * 3} />
        <CameraRig w={W} h={H} top={top} resetKey={resetKey} />
      </Canvas>
      <div className="absolute top-2 left-2 flex flex-wrap items-center gap-1 rounded-md bg-background/80 p-1 text-xs backdrop-blur">
        <Button size="xs" variant={showObjects ? 'secondary' : 'ghost'} onClick={() => setShowObjects(!showObjects)} aria-pressed={showObjects}>
          {showObjects ? <Eye /> : <EyeOff />}{' '}{tr('Objects')}
        </Button>
        <Button size="xs" variant={showScatter ? 'secondary' : 'ghost'} onClick={() => setShowScatter(!showScatter)} aria-pressed={showScatter}>
          <Trees />{' '}{tr('Scatter')}
        </Button>
        <Button size="xs" variant={top ? 'secondary' : 'ghost'} onClick={() => setTop(!top)} aria-pressed={top}>
          {top ? <Box /> : <ScanEye />}{' '}{top ? tr('Perspective') : tr('Top view')}
        </Button>
        <Button size="icon-xs" variant="ghost" title={tr('Reset view')} aria-label={tr('Reset view')} onClick={() => setResetKey((k) => k + 1)}><RotateCcw /></Button>
        <span className="ml-2 flex items-center gap-1.5" title={tr('Vertical exaggeration of the relief (view only)')}>
          <Mountain className="size-3.5" />
          <Slider className="w-24" min={1} max={6} step={0.5} value={[ex]} onValueChange={(v) => setExag(Array.isArray(v) ? v[0] : (v as number))} />
          <span className="w-8 font-mono">{ex}×</span>
        </span>
      </div>
      <p className="pointer-events-none absolute right-2 bottom-2 rounded bg-background/70 px-2 py-0.5 text-[10px] text-muted-foreground">
        {tr('Stand-in shapes per kind; the engine exports place the linked assets.')}
      </p>
    </div>
  )
}
