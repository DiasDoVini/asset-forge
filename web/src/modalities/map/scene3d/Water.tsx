// Rivers, waterfalls and lakes in the 3D view: the server's meshes with their textures scrolling along the flow.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'
import type { WaterData } from '../types'

function bytes(b64: string): ArrayBuffer {
  const s = atob(b64)
  const out = new Uint8Array(s.length)
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i)
  return out.buffer
}

type Part = { material: string; role: 'water' | 'fall'; geometry: THREE.BufferGeometry }
type Body = { id: string; opacity: number; flow: number; parts: Part[] }

export class Waters {
  bodies: Body[] = []
  materials: WaterData['materials'] = {}
  private level: { rows: number; cols: number; step: number; data: Float32Array } | null = null

  constructor(data?: WaterData) {
    if (!data) return
    this.materials = data.materials
    if (data.level) this.level = { ...data.level, data: new Float32Array(bytes(data.level.data)) }
    this.bodies = data.bodies.map((b) => ({
      id: b.id, opacity: b.opacity, flow: b.flow,
      parts: b.parts.map((p) => {
        const g = new THREE.BufferGeometry()
        g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(bytes(p.position)), 3))
        g.setAttribute('normal', new THREE.BufferAttribute(new Float32Array(bytes(p.normal)), 3))
        g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(bytes(p.uv)), 2))
        g.setIndex(new THREE.BufferAttribute(new Uint32Array(bytes(p.index)), 1))
        g.computeBoundingSphere()
        return { material: p.material, role: p.role, geometry: g }
      }),
    }))
  }

  /** Meters of the river or lake at a point, null on dry ground. `cx`, `cy`: meters per terrain sample. */
  at(x: number, y: number, cx: number, cy: number): number | null {
    const l = this.level
    if (!l) return null
    const c = Math.min(l.cols - 1, Math.max(0, Math.round(x / cx / l.step))), r = Math.min(l.rows - 1, Math.max(0, Math.round(y / cy / l.step)))
    const v = l.data[r * l.cols + c]
    return Number.isNaN(v) ? null : v
  }

  dispose() {
    for (const b of this.bodies) for (const p of b.parts) p.geometry.dispose()
  }
}

type Look = { map: THREE.Texture; normalMap: THREE.Texture }

function useTextures(materials: WaterData['materials']): Map<string, Look> {
  const gl = useThree((s) => s.gl)
  const [looks, setLooks] = useState<Map<string, Look>>(new Map())
  const key = Object.entries(materials).map(([id, m]) => `${id}=${m.albedo_url}`).sort().join('|')
  useEffect(() => {
    let live = true
    const loader = new THREE.TextureLoader()
    const load = async (url: string, srgb: boolean) => {
      const t = await loader.loadAsync(url)
      t.flipY = false
      t.wrapS = t.wrapT = THREE.RepeatWrapping
      t.anisotropy = gl.capabilities.getMaxAnisotropy()
      if (srgb) t.colorSpace = THREE.SRGBColorSpace
      return t
    }
    Promise.all(Object.entries(materials).map(async ([id, m]) => [id, { map: await load(m.albedo_url, true), normalMap: await load(m.normal_url, false) }] as [string, Look]))
      .then((l) => { if (live) setLooks(new Map(l)) })
      .catch(() => { /* keeps the flat color */ })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, gl])
  useEffect(() => () => { for (const l of looks.values()) { l.map.dispose(); l.normalMap.dispose() } }, [looks])
  return looks
}

/** One surface: its own copy of the textures, because each river scrolls them at its own speed. */
function Surface({ part, look, info, opacity, speed, color }: {
  part: Part; look?: Look; info?: WaterData['materials'][string]; opacity: number; speed: number; color: string
}) {
  const own = useMemo(() => look && { map: look.map.clone(), normalMap: look.normalMap.clone() }, [look])
  useEffect(() => () => { own?.map.dispose(); own?.normalMap.dispose() }, [own])
  const at = useRef(0)
  useFrame((_, dt) => {
    if (!own || speed <= 0) return
    at.current = (at.current + Math.min(dt, 0.1) * speed) % 1
    // v grows downstream: sampling further back moves the picture forward
    own.map.offset.y = own.normalMap.offset.y = -at.current
  })
  const fall = part.role === 'fall', glow = !!info?.glow
  return (
    <mesh geometry={part.geometry} receiveShadow renderOrder={fall ? 2 : 1}>
      <meshStandardMaterial key={own ? 't' : 'c'} color={!own ? color : glow ? '#606060' : '#ffffff'} map={own?.map ?? null} normalMap={own?.normalMap ?? null}
        roughness={fall ? 0.5 : info?.roughness ?? 0.1} metalness={fall || glow ? 0 : 0.15} transparent={opacity < 1 || fall} depthWrite={opacity >= 1}
        opacity={fall && !glow ? Math.min(0.92, opacity + 0.1) : opacity} side={THREE.DoubleSide}
        emissive={glow ? '#ffffff' : '#000000'} emissiveMap={glow ? own?.map ?? null : null} emissiveIntensity={glow ? 0.9 : 0} />
    </mesh>
  )
}

export function WaterMeshes({ waters, exag, color }: { waters: Waters; exag: number; color: string }) {
  const looks = useTextures(waters.materials)
  return (
    <group scale={[1, exag, 1]}>
      {waters.bodies.map((b) => b.parts.map((p, i) => {
        const info = waters.materials[p.material]
        const speed = (p.role === 'fall' ? Math.max(3, b.flow * 4) : b.flow) / (info?.tiling ?? 4)
        return <Surface key={`${b.id}-${i}`} part={p} look={looks.get(p.material)} info={info} opacity={b.opacity} speed={speed} color={p.role === 'fall' ? '#dfeefa' : color} />
      }))}
    </group>
  )
}
