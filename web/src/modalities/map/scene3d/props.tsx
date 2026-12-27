// Objects and scatter instances in the 3D map view. An instance whose asset resolves to a 3D model (glTF) is drawn
// with that model — one InstancedMesh per mesh of the model, base on the ground, the model's own size in meters
// (generators write models in meters) times the instance scale, at the level of detail its size on screen asks for. Kinds without a model get a stand-in built from a few
// primitive parts (towers with team-colored roofs, glowing lamps and crystals, layered tree crowns...).
import { Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import { useGLTF } from '@react-three/drei'
import * as THREE from 'three'
import type { Kind } from '../types'

export type Instance = { kind: string; asset?: string | null; x: number; y: number; rotation: number; scale: number; radius: number | null; team?: string | null; id?: string; on?: string | null; z?: number }
/** Height in the scene at (x, y): the ground, or the island, bridge or tunnel floor `on`. */
export type Ground = (x: number, y: number, on?: string | null) => number
export type TeamColor = (team: string | null | undefined) => string | null

/** Map rotation (degrees clockwise seen from above, 0 = facing +y) → yaw around +Y. */
export const yaw = (rotation: number) => (-rotation * Math.PI) / 180

// ---------------------------------------------------------------- stand-ins

type Geo = 'cyl' | 'cone' | 'box' | 'sphere' | 'oct' | 'rock' | 'pyramid' | 'blob' | 'ring' | 'spire'
/** One part: sizes are multiples of the footprint radius (x/z) and of the kind height (y); ox/oz offsets in radii. */
type Part = { geo: Geo; color: string; glow?: boolean; sx: number; sy: number; sz?: number; y?: number; ox?: number; oz?: number }

const STONE = '#5d5c66', DARK = '#2b2a30', WOOD = '#4a3828', LEAF = '#2e4a33', GOLD = '#ffcf7a', IRON = '#1d1d22'

const PARTS: Record<string, Part[]> = {
  tree: [
    { geo: 'cyl', color: WOOD, sx: 0.12, sy: 0.45 },
    { geo: 'blob', color: LEAF, sx: 0.85, sy: 0.42, y: 0.3 },
    { geo: 'blob', color: LEAF, sx: 0.62, sy: 0.36, y: 0.52, ox: 0.12 },
    { geo: 'blob', color: LEAF, sx: 0.4, sy: 0.28, y: 0.72, oz: -0.08 },
  ],
  dead_tree: [
    { geo: 'cone', color: '#3a3029', sx: 0.16, sy: 0.95 },
    { geo: 'cone', color: '#3a3029', sx: 0.05, sy: 0.4, y: 0.45, ox: 0.25 },
    { geo: 'cone', color: '#3a3029', sx: 0.05, sy: 0.35, y: 0.55, ox: -0.22, oz: 0.1 },
  ],
  bush: [{ geo: 'blob', color: '#2c472c', sx: 1, sy: 0.7 }, { geo: 'blob', color: '#2c472c', sx: 0.6, sy: 0.55, ox: 0.45, oz: 0.2 }],
  flowers: [{ geo: 'sphere', color: '#7a5a8c', sx: 0.8, sy: 0.3 }],
  rock: [{ geo: 'rock', color: '#66666c', sx: 0.9, sy: 0.8 }, { geo: 'rock', color: '#66666c', sx: 0.45, sy: 0.45, ox: 0.6, oz: 0.3 }],
  cliff: [{ geo: 'rock', color: '#55555c', sx: 1, sy: 1 }, { geo: 'rock', color: '#55555c', sx: 0.6, sy: 0.7, ox: -0.6, oz: 0.4 }],
  grave: [{ geo: 'box', color: '#7b7b84', sx: 0.45, sy: 0.85, sz: 0.14 }, { geo: 'cyl', color: '#7b7b84', sx: 0.45, sy: 0.14, sz: 0.14, y: 0.78 }],
  statue: [
    { geo: 'box', color: STONE, sx: 0.7, sy: 0.25, sz: 0.7 },
    { geo: 'cyl', color: '#8a8a94', sx: 0.28, sy: 0.6, y: 0.25 },
    { geo: 'sphere', color: '#8a8a94', sx: 0.2, sy: 0.16, y: 0.84 },
    { geo: 'pyramid', color: '#8a8a94', sx: 0.5, sy: 0.35, sz: 0.1, y: 0.5, oz: -0.25 },
  ],
  fence: [{ geo: 'box', color: '#25252b', sx: 1, sy: 1, sz: 0.1 }],
  crate: [{ geo: 'box', color: WOOD, sx: 0.8, sy: 1, sz: 0.8 }],
  ruin: [
    { geo: 'box', color: STONE, sx: 1, sy: 0.25, sz: 0.9 },
    { geo: 'box', color: '#6a6974', sx: 0.18, sy: 0.9, sz: 0.18, ox: -0.7, oz: -0.6 },
    { geo: 'box', color: '#6a6974', sx: 0.18, sy: 0.6, sz: 0.18, ox: 0.7, oz: -0.6 },
    { geo: 'box', color: '#6a6974', sx: 0.18, sy: 0.35, sz: 0.18, ox: 0.7, oz: 0.6 },
  ],
  building: [{ geo: 'box', color: '#4f4a52', sx: 0.85, sy: 0.7, sz: 0.85 }, { geo: 'pyramid', color: '#2f2a33', sx: 1.05, sy: 0.35, y: 0.7 }],
  lamp: [
    { geo: 'cyl', color: IRON, sx: 0.14, sy: 0.08 },
    { geo: 'cyl', color: IRON, sx: 0.06, sy: 0.86 },
    { geo: 'box', color: IRON, sx: 0.22, sy: 0.04, y: 0.84 },
    { geo: 'sphere', color: GOLD, glow: true, sx: 0.18, sy: 0.12, y: 0.86 },
    { geo: 'pyramid', color: IRON, sx: 0.24, sy: 0.07, y: 0.93 },
  ],
  brazier: [{ geo: 'cyl', color: '#2a2a2e', sx: 0.45, sy: 0.45 }, { geo: 'cone', color: '#ff8a3a', glow: true, sx: 0.35, sy: 0.5, y: 0.45 }],
  tower: [
    { geo: 'cyl', color: DARK, sx: 0.75, sy: 0.08 },
    { geo: 'cyl', color: STONE, sx: 0.55, sy: 0.62, y: 0.08 },
    { geo: 'ring', color: STONE, sx: 0.66, sy: 0.08, y: 0.66 },
    { geo: 'sphere', color: 'team', glow: true, sx: 0.24, sy: 0.12, y: 0.68 },
    { geo: 'spire', color: 'team', sx: 0.5, sy: 0.3, y: 0.72 },
  ],
  inhibitor: [{ geo: 'cyl', color: DARK, sx: 0.9, sy: 0.15 }, { geo: 'ring', color: '#8a7448', sx: 0.6, sy: 0.06, y: 0.45 }, { geo: 'oct', color: 'team', glow: true, sx: 0.5, sy: 0.85, y: 0.15 }],
  core: [
    { geo: 'cyl', color: DARK, sx: 1, sy: 0.1 },
    { geo: 'cyl', color: STONE, sx: 0.7, sy: 0.18, y: 0.1 },
    { geo: 'ring', color: STONE, sx: 0.8, sy: 0.05, y: 0.28 },
    { geo: 'oct', color: 'team', glow: true, sx: 0.5, sy: 0.72, y: 0.28 },
  ],
  spawn: [{ geo: 'cyl', color: STONE, sx: 1, sy: 0.4 }, { geo: 'ring', color: 'team', glow: true, sx: 0.85, sy: 0.12, y: 0.4 }],
  shop: [{ geo: 'box', color: '#5a4636', sx: 0.75, sy: 0.6, sz: 0.75 }, { geo: 'pyramid', color: 'team', sx: 0.95, sy: 0.35, y: 0.6 }],
  jump_pad: [{ geo: 'cyl', color: DARK, sx: 1, sy: 0.6 }, { geo: 'cyl', color: 'kind', glow: true, sx: 0.7, sy: 0.2, y: 0.6 }],
  portal: [
    { geo: 'cyl', color: STONE, sx: 0.9, sy: 0.08 },
    { geo: 'cyl', color: STONE, sx: 0.12, sy: 0.85, y: 0.08, ox: -0.75 },
    { geo: 'cyl', color: STONE, sx: 0.12, sy: 0.85, y: 0.08, ox: 0.75 },
    { geo: 'box', color: STONE, sx: 0.9, sy: 0.08, sz: 0.14, y: 0.92 },
    { geo: 'box', color: 'kind', glow: true, sx: 0.62, sy: 0.8, sz: 0.04, y: 0.1 },
  ],
  heal: [{ geo: 'cyl', color: STONE, sx: 1, sy: 0.3 }, { geo: 'cyl', color: 'kind', glow: true, sx: 0.8, sy: 0.05, y: 0.3 }, { geo: 'oct', color: 'kind', glow: true, sx: 0.3, sy: 0.6, y: 0.4 }],
  camp: [{ geo: 'cyl', color: '#3a2f25', sx: 1, sy: 0.05 }, { geo: 'blob', color: 'kind', sx: 0.3, sy: 0.4, y: 0.05 }, { geo: 'blob', color: 'kind', sx: 0.2, sy: 0.3, y: 0.05, ox: 0.5, oz: 0.3 }],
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

/** A little deterministic lumpiness so foliage and rocks do not look like perfect primitives. */
function lumpy(g: THREE.BufferGeometry, amount: number, seed: number) {
  const p = g.getAttribute('position') as THREE.BufferAttribute
  const v = new THREE.Vector3()
  for (let i = 0; i < p.count; i++) {
    v.fromBufferAttribute(p, i)
    const n = Math.sin(v.x * 12.9898 + v.y * 78.233 + v.z * 37.719 + seed) * 43758.5453
    v.multiplyScalar(1 + ((n - Math.floor(n)) - 0.5) * amount)
    p.setXYZ(i, v.x, v.y, v.z)
  }
  g.computeVertexNormals()
  return g
}

function geometry(g: Geo): THREE.BufferGeometry {
  // unit shapes: radius/half-size 1 on x/z, height 1, base at y = 0
  let out: THREE.BufferGeometry
  if (g === 'cyl') out = new THREE.CylinderGeometry(1, 1, 1, 16)
  else if (g === 'cone') out = new THREE.ConeGeometry(1, 1, 12)
  else if (g === 'spire') out = new THREE.ConeGeometry(1, 1, 8)
  else if (g === 'pyramid') out = new THREE.ConeGeometry(1, 1, 4).rotateY(Math.PI / 4)
  else if (g === 'sphere') out = new THREE.SphereGeometry(1, 16, 12)
  else if (g === 'blob') out = lumpy(new THREE.IcosahedronGeometry(1, 2), 0.22, 3)
  else if (g === 'oct') out = new THREE.OctahedronGeometry(1, 0)
  else if (g === 'rock') out = lumpy(new THREE.DodecahedronGeometry(1, 1), 0.3, 7)
  else if (g === 'ring') out = new THREE.TorusGeometry(1, 0.18, 8, 24).rotateX(Math.PI / 2)
  else out = new THREE.BoxGeometry(2, 1, 2)
  if (g === 'sphere' || g === 'oct' || g === 'rock' || g === 'blob') out.scale(1, 0.5, 1)
  if (g === 'ring') out.scale(1, 2.8, 1)
  out.translate(0, g === 'ring' ? 0 : 0.5, 0)
  return out
}

function PartInstances({ part, items, kinds, teamColor, ground, main }: { part: Part; items: Instance[]; kinds: Map<string, Kind>; teamColor: TeamColor; ground: Ground; main?: string }) {
  const ref = useRef<THREE.InstancedMesh>(null)
  const geo = useMemo(() => geometry(part.geo), [part.geo])
  useEffect(() => () => geo.dispose(), [geo])
  useLayoutEffect(() => {
    const m = ref.current
    if (!m) return
    const mat = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3()
    const off = new THREE.Vector3()
    const up = new THREE.Vector3(0, 1, 0)
    const c = new THREE.Color()
    items.forEach((it, i) => {
      const k = kinds.get(it.kind)
      const r = Math.max(0.15, it.radius ?? (k?.radius ?? 1) * it.scale)
      const h = Math.max(0.2, (k?.height ?? 1.5) * it.scale)
      s.set(part.sx * r, part.sy * h, (part.sz ?? part.sx) * r)
      q.setFromAxisAngle(up, yaw(it.rotation))
      off.set((part.ox ?? 0) * r, 0, (part.oz ?? 0) * r).applyQuaternion(q)
      p.set(it.x + off.x, (ground(it.x, it.y, it.on) + (it.z ?? 0)) + (part.y ?? 0) * h, it.y + off.z)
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
    <instancedMesh ref={ref} args={[geo, undefined, items.length]} castShadow={!part.glow} receiveShadow={!part.glow} frustumCulled={false}>
      {part.glow ? <meshBasicMaterial toneMapped={false} /> : <meshStandardMaterial roughness={0.85} metalness={0.05} />}
    </instancedMesh>
  )
}

function StandIns({ kind, items, kinds, teamColor, ground, colors }: { kind: string; items: Instance[]; kinds: Map<string, Kind>; teamColor: TeamColor; ground: Ground; colors?: Record<string, string> }) {
  const parts = partsFor(kinds.get(kind), kind)
  const main = mainPart(parts)
  return (
    <>
      {parts.map((part, i) => (
        // the theme color of a kind paints its main (last non-glowing) part: the foliage, the stone...
        <PartInstances key={`${kind}-${i}-${items.length}`} part={part} items={items} kinds={kinds} teamColor={teamColor} ground={ground}
          main={!part.glow && part.color !== 'team' && i === main ? colors?.[kind] : undefined} />
      ))}
    </>
  )
}

// ---------------------------------------------------------------- glTF models

type ModelPart = { geometry: THREE.BufferGeometry; material: THREE.Material; matrix: THREE.Matrix4 }

/** Flattens a glTF scene into (geometry, material, matrix relative to a base-centered origin) parts. */
function modelParts(scene: THREE.Object3D): { parts: ModelPart[]; size: THREE.Vector3 } {
  scene.updateMatrixWorld(true)
  const box = new THREE.Box3().setFromObject(scene)
  const center = box.getCenter(new THREE.Vector3())
  const toBase = new THREE.Matrix4().makeTranslation(-center.x, -box.min.y, -center.z)
  const parts: ModelPart[] = []
  scene.traverse((o) => {
    const m = o as THREE.Mesh
    if (!m.isMesh || !m.geometry) return
    const mats = Array.isArray(m.material) ? m.material : [m.material]
    const matrix = new THREE.Matrix4().multiplyMatrices(toBase, m.matrixWorld)
    if (mats.length === 1) parts.push({ geometry: m.geometry, material: mats[0], matrix })
    else for (const g of m.geometry.groups) {
      const sub = m.geometry.clone()
      sub.clearGroups()
      sub.setDrawRange(g.start, g.count)
      parts.push({ geometry: sub, material: mats[g.materialIndex ?? 0], matrix })
    }
  })
  return { parts, size: box.getSize(new THREE.Vector3()) }
}

type Model = ReturnType<typeof modelParts>

// a level is used while the model takes less than this fraction of the view height (same values as forge_map/lods.py)
const LOD_HEIGHTS = [0.3, 0.1]
const HYSTERESIS = 0.12 // a model near a limit must not flicker between two levels

/** Which level (0 = full model) fits a model that takes `frac` of the view height; `prev` keeps it steady near a limit. */
export function lodLevel(frac: number, levels: number, prev = -1): number {
  let l = 0
  while (l < levels - 1 && l < LOD_HEIGHTS.length) {
    const limit = LOD_HEIGHTS[l] * (prev < 0 ? 1 : prev > l ? 1 + HYSTERESIS : 1 - HYSTERESIS)
    if (frac >= limit) break
    l++
  }
  return l
}

/** One level of a model: loads its file and hands its instanced meshes to the group, which fills them. */
function LodLevel({ url, capacity, onReady }: { url: string; capacity: number; onReady: (model: Model, meshes: THREE.InstancedMesh[]) => () => void }) {
  const gltf = useGLTF(url)
  const model = useMemo(() => modelParts(gltf.scene), [gltf])
  const refs = useRef<(THREE.InstancedMesh | null)[]>([])
  useLayoutEffect(() => onReady(model, refs.current.slice(0, model.parts.length).filter((m) => m != null)), [model, capacity, onReady])
  return (
    <>
      {model.parts.map((part, pi) => (
        <instancedMesh key={`${pi}-${capacity}`} ref={(m) => { refs.current[pi] = m }} args={[part.geometry, part.material, capacity]}
          count={0} castShadow receiveShadow frustumCulled={false} />
      ))}
    </>
  )
}

/** Every instance of a model, each drawn with the level of detail its size on screen asks for. The lightest level loads
 *  first; a finer one is only fetched when the camera gets close to an instance. */
function ModelInstances({ urls: list, items, ground, scaleFor }: { urls: string[]; items: Instance[]; ground: Ground; scaleFor: (it: Instance, size: THREE.Vector3) => number }) {
  const key = list.join('|')
  const urls = useMemo(() => key.split('|'), [key]) // the list is rebuilt on every edit, its contents rarely change
  const n = urls.length
  const [finest, setFinest] = useState(n - 1)
  const ready = useRef<({ model: Model; meshes: THREE.InstancedMesh[] } | null)[]>([])
  const state = useRef({ dirty: true, wanted: new Int8Array(0), cam: new THREE.Matrix4(), at: 0 })
  const scene = useThree((s) => s.scene)
  const capacity = Math.max(8, 2 ** Math.ceil(Math.log2(items.length || 1))) // grows in steps: placing objects does not remount
  const ready0 = useMemo(() => urls.map((_, level) => (model: Model, meshes: THREE.InstancedMesh[]) => {
    ready.current[level] = { model, meshes }
    state.current.dirty = true
    touchShadows(scene)
    return () => {
      ready.current[level] = null
      state.current.dirty = true
    }
  }), [urls, scene])
  useLayoutEffect(() => { state.current.dirty = true }, [items, ground, scaleFor])

  useFrame(({ camera }) => {
    const st = state.current
    const now = performance.now()
    const moved = !st.cam.equals(camera.matrixWorld)
    if (!st.dirty && (!moved || now - st.at < 80)) return
    const have = ready.current
    const any = have.find((r) => r)
    if (!any) return
    st.at = now
    st.cam.copy(camera.matrixWorld)
    if (st.wanted.length !== items.length) {
      st.wanted = new Int8Array(items.length).fill(-1)
      st.dirty = true
    }
    const size = any.model.size
    const view = 2 * Math.tan(((camera as THREE.PerspectiveCamera).fov * Math.PI) / 360)
    let changed = st.dirty
    let need = n - 1
    items.forEach((it, i) => {
      const tall = Math.max(size.y, size.x, size.z) * scaleFor(it, size)
      const dist = Math.hypot(it.x - camera.position.x, (ground(it.x, it.y, it.on) + (it.z ?? 0)) + tall / 2 - camera.position.y, it.y - camera.position.z)
      const l = lodLevel(tall / Math.max(1e-3, dist * view), n, st.wanted[i])
      if (l !== st.wanted[i]) {
        st.wanted[i] = l
        changed = true
      }
      if (l < need) need = l
    })
    if (need < finest) setFinest(need)
    if (!changed) return
    st.dirty = false
    // a level that is still loading is stood in for by the closest one that is there (coarser first)
    const use = urls.map((_, l) => {
      for (let d = 0; d < n; d++) for (const c of [l + d, l - d]) if (have[c]) return c
      return -1
    })
    const q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0)
    const inst = new THREE.Matrix4(), out = new THREE.Matrix4()
    const counts = urls.map(() => 0)
    items.forEach((it, i) => {
      const l = use[st.wanted[i]]
      const r = have[l]
      if (!r) return
      const k = scaleFor(it, size)
      q.setFromAxisAngle(up, yaw(it.rotation))
      p.set(it.x, (ground(it.x, it.y, it.on) + (it.z ?? 0)) - 0.02 * k, it.y)
      s.setScalar(k)
      inst.compose(p, q, s)
      const at = counts[l]++
      r.meshes.forEach((m, pi) => m.setMatrixAt(at, out.multiplyMatrices(inst, r.model.parts[pi].matrix)))
    })
    have.forEach((r, l) => r?.meshes.forEach((m) => {
      m.count = counts[l]
      m.visible = counts[l] > 0
      m.instanceMatrix.needsUpdate = true
    }))
  })
  return (
    <>
      {urls.map((url, l) => l >= finest && (
        <Suspense key={url} fallback={null}>
          <LodLevel url={url} capacity={capacity} onReady={ready0[l]} />
        </Suspense>
      ))}
    </>
  )
}

/** The shadow map is only drawn again for a moment after something that casts shadows changed (see ShadowUpdates). */
export function touchShadows(scene: THREE.Scene): void {
  scene.userData.shadowsUntil = performance.now() + 400
}

/** Static shadows: they do not depend on the camera, and drawing them every frame costs as much as the view itself.
 *  `deps` are the values that move, add or remove casters or the sun. */
export function ShadowUpdates({ deps }: { deps: unknown[] }) {
  const gl = useThree((s) => s.gl)
  const scene = useThree((s) => s.scene)
  useEffect(() => {
    gl.shadowMap.autoUpdate = false
    return () => { gl.shadowMap.autoUpdate = true }
  }, [gl])
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => touchShadows(scene), [scene, ...deps])
  useFrame(() => {
    if (performance.now() < (scene.userData.shadowsUntil ?? 0)) gl.shadowMap.needsUpdate = true
  })
  return null
}

export type ModelInfo = { url: string; lods?: string[] }

/** Every object/instance: models where the asset resolves to a 3D model, stand-ins otherwise. */
export function Props({ items, kinds, models, teamColor, ground, colors }: {
  items: Instance[]
  kinds: Map<string, Kind>
  models: Map<string, ModelInfo> // asset ref -> model
  teamColor: TeamColor
  ground: Ground
  colors?: Record<string, string>
}) {
  const groups = useMemo(() => {
    const byModel = new Map<string, Instance[]>()
    const urls = new Map<string, string[]>()
    const byKind = new Map<string, Instance[]>()
    for (const it of items) {
      const m = it.asset ? models.get(it.asset) : undefined
      if (m && !urls.has(m.url)) urls.set(m.url, [m.url, ...(m.lods ?? [])])
      const [map, key] = m ? [byModel, m.url] : [byKind, it.kind]
      const list = map.get(key)
      if (list) list.push(it)
      else map.set(key, [it])
    }
    return { byModel: [...byModel.entries()].map(([url, list]) => [urls.get(url)!, list] as const), byKind: [...byKind.entries()] }
  }, [items, models])
  // generated models already have their size in meters; objects scale them, and a radius override fits the footprint
  const scaleFor = useMemo(() => (it: Instance, size: THREE.Vector3) => {
    const k = kinds.get(it.kind)
    // scatter instances carry their footprint (kind radius × scale): only a different radius is an explicit size
    if (it.radius != null && k && Math.abs(it.radius - k.radius * it.scale) > 0.05) {
      return Math.max(0.05, (it.radius * 2) / Math.max(0.1, Math.max(size.x, size.z)))
    }
    return Math.max(0.05, it.scale)
  }, [kinds])
  return (
    <>
      {groups.byKind.map(([kind, list]) => (
        <StandIns key={kind} kind={kind} items={list} kinds={kinds} teamColor={teamColor} ground={ground} colors={colors} />
      ))}
      {groups.byModel.map(([urls, list]) => (
        <ModelInstances key={urls[0]} urls={urls} items={list} ground={ground} scaleFor={scaleFor} />
      ))}
    </>
  )
}

/** Collision circles (x, y, radius) of the objects that block movement, for walk mode. */
export function blockers(items: Instance[], kinds: Map<string, Kind>, ground: Ground): [number, number, number, number][] {
  const out: [number, number, number, number][] = [] // x, y, radius, height of the base
  for (const it of items) {
    const k = kinds.get(it.kind)
    if (!k?.blocks) continue
    out.push([it.x, it.y, Math.max(0.2, (it.radius ?? k.radius * it.scale) * 0.8), ground(it.x, it.y, it.on)])
  }
  return out
}
