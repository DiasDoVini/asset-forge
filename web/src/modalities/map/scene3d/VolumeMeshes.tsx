// Draws the floating islands, bridges and tunnels of the map with the textures of the map's materials.
import { useEffect, useMemo, useState } from 'react'
import { useThree } from '@react-three/fiber'
import * as THREE from 'three'
import type { Surface } from './terrain'
import type { Volumes } from './volumes'

type Look = { map: THREE.Texture; normalMap: THREE.Texture; roughness: number }

/** Albedo and normal textures of the materials in use, reloaded when their files change. */
function useMaterials(surface: Surface | null, used: string[]): Map<string, Look> {
  const gl = useThree((s) => s.gl)
  const [looks, setLooks] = useState<Map<string, Look>>(new Map())
  const mats = [...(surface?.materials ?? []), ...(surface?.walls ?? [])].filter((m) => used.includes(m.id))
  const key = mats.map((m) => `${m.id}=${m.albedo_url}`).join('|')
  useEffect(() => {
    let live = true
    const loader = new THREE.TextureLoader()
    const load = async (url: string, srgb: boolean) => {
      const t = await loader.loadAsync(url)
      t.flipY = false // the server's coordinates count from the top, like glTF
      t.wrapS = t.wrapT = THREE.RepeatWrapping
      t.anisotropy = gl.capabilities.getMaxAnisotropy()
      if (srgb) t.colorSpace = THREE.SRGBColorSpace
      return t
    }
    Promise.all(mats.map(async (m) => [m.id, { map: await load(m.albedo_url, true), normalMap: await load(m.normal_url, false), roughness: m.roughness }] as [string, Look]))
      .then((l) => { if (live) setLooks(new Map(l)) })
      .catch(() => { /* keeps the flat colors */ })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, gl])
  useEffect(() => () => { for (const l of looks.values()) { l.map.dispose(); l.normalMap.dispose() } }, [looks])
  return looks
}

export function VolumeMeshes({ volumes, exag, surface, selected, groupRef }: {
  volumes: Volumes
  exag: number
  surface: Surface | null
  selected: string | null
  groupRef: React.RefObject<THREE.Group | null>
}) {
  const used = useMemo(() => [...new Set(volumes.meshes.flatMap((v) => v.parts.map((p) => p.material)).filter((m): m is string => !!m))].sort(), [volumes])
  const looks = useMaterials(surface, used)
  return (
    <group ref={groupRef} scale={[1, exag, 1]}>
      {volumes.meshes.map((v) => {
        const s = volumes.shift(v.id)
        return (
          <group key={v.id} position={[s.dx, s.dz, s.dy]}>
            {v.parts.map((p, i) => {
              const look = p.material ? looks.get(p.material) : undefined
              return (
                <mesh key={`${i}-${look ? 't' : 'c'}`} geometry={p.geometry} castShadow={v.kind !== 'tunnel'} receiveShadow userData={{ volume: v.id, kind: v.kind }}>
                  <meshStandardMaterial color={look ? '#ffffff' : p.color} map={look?.map ?? null} normalMap={look?.normalMap ?? null} roughness={look?.roughness ?? 0.9}
                    metalness={0} side={v.kind === 'tunnel' ? THREE.DoubleSide : THREE.FrontSide}
                    emissive="#facc15" emissiveIntensity={selected === v.id ? 0.12 : 0} />
                </mesh>
              )
            })}
          </group>
        )
      })}
    </group>
  )
}
