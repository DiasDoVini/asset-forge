// Soft studio reflections (three's RoomEnvironment through PMREM) as scene.environment: PBR materials need
// something to reflect - without it metallic parts render near-black and roughness has no visible effect.
import { useThree } from "@react-three/fiber"
import { useEffect } from "react"
import * as THREE from "three"
import { EXRLoader } from "three/examples/jsm/loaders/EXRLoader.js"
import { HDRLoader } from "three/examples/jsm/loaders/HDRLoader.js"
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js"

const cache = new WeakMap<THREE.WebGLRenderer, THREE.Texture>()

/** The environment texture for a renderer (built once per renderer). */
export function studioEnvironment(gl: THREE.WebGLRenderer): THREE.Texture {
  let tex = cache.get(gl)
  if (!tex) {
    const pmrem = new THREE.PMREMGenerator(gl)
    tex = pmrem.fromScene(new RoomEnvironment(), 0.04).texture
    pmrem.dispose()
    cache.set(gl, tex)
  }
  return tex
}

const skies = new Map<string, Promise<THREE.DataTexture>>()

/** The equirectangular texture of a .hdr/.exr file. The last few stay loaded. */
export function loadSky(url: string): Promise<THREE.DataTexture> {
  let p = skies.get(url)
  if (!p) {
    const loader = /\.exr($|\?)/i.test(url) ? new EXRLoader() : new HDRLoader()
    p = loader.loadAsync(url).then((t) => {
      t.mapping = THREE.EquirectangularReflectionMapping
      return t
    })
    skies.set(url, p)
    p.catch(() => skies.delete(url))
    const oldest = skies.keys().next().value
    if (skies.size > 3 && oldest) {
      void skies.get(oldest)?.then((t) => t.dispose(), () => undefined)
      skies.delete(oldest)
    }
  }
  return p
}

/** Drop inside a <Canvas>: lights the scene with an HDRI and, if asked, shows it as the background. */
export function SkyEnvironment({ url, background = false, intensity = 1, onError }: {
  url: string; background?: boolean; intensity?: number; onError?: (e: unknown) => void
}) {
  const scene = useThree((s) => s.scene)
  const invalidate = useThree((s) => s.invalidate)
  useEffect(() => {
    let alive = true
    loadSky(url).then((t) => {
      if (!alive) return
      scene.environment = t
      scene.environmentIntensity = intensity
      scene.background = background ? t : null
      invalidate()
    }, (e) => alive && onError?.(e))
    return () => {
      alive = false
      scene.environment = null
      scene.background = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, background, intensity, scene, invalidate])
  return null
}

/** Drop inside a <Canvas>: lights the scene's PBR materials with the studio environment (not shown as background). */
export function StudioEnvironment({ intensity = 0.55 }: { intensity?: number }) {
  const gl = useThree((s) => s.gl)
  const scene = useThree((s) => s.scene)
  useEffect(() => {
    scene.environment = studioEnvironment(gl)
    scene.environmentIntensity = intensity
    return () => {
      scene.environment = null
    }
  }, [gl, scene, intensity])
  return null
}
