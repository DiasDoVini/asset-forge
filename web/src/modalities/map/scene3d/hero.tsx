// Hero camera: the map as a player of a MOBA sees it. The camera follows a hero from above; a click sends the hero there
// along the walkable way (around towers and cliffs, over bridges, through tunnels, with jump pads and portals). Shows
// what the hero can see and how long each team takes from its base. Q / E turn the camera, the wheel moves it closer,
// 1 / 2 go to a team's base, S stops.
import { useEffect, useMemo, useRef } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'
import { jumpTime, vision, type Nav, type Step } from './nav'

const TILT = (56 * Math.PI) / 180
export type HeroInfo = { x: number; y: number; h: number; moving: boolean }

export function HeroControls({ nav, ground, floor, pick, tall, starts, color, speed, sight, showSight, size, onInfo, onExit }: {
  nav: Nav
  ground: (x: number, y: number) => number
  floor: (x: number, y: number, feet: number) => number | null
  /** The point of the map under a ray: ground, island, bridge... */
  pick: (rc: THREE.Raycaster) => THREE.Vector3 | null
  tall: [number, number, number, number, number][]
  starts: [number, number, number][] // where each team starts
  color: string
  speed: number
  sight: number
  showSight: boolean
  size: [number, number] // of the map
  onInfo: (i: HeroInfo) => void
  onExit: () => void
}) {
  const { camera, gl } = useThree() as unknown as { camera: THREE.PerspectiveCamera; gl: THREE.WebGLRenderer }
  const st = useRef({ pos: new THREE.Vector3(), yaw: 0, turn: 0, dist: 26, steps: [] as Step[], air: null as null | { from: THREE.Vector3; to: Step; t: number; time: number }, seen: new THREE.Vector3(1e9, 0, 0), told: 0, moving: false })
  const hero = useRef<THREE.Group>(null)
  const goal = useRef<THREE.Mesh>(null)
  const cb = useRef({ onInfo, onExit, nav, pick, starts, speed })
  cb.current = { onInfo, onExit, nav, pick, starts, speed }
  const fan = useMemo(() => new THREE.BufferGeometry(), [])
  useEffect(() => () => fan.dispose(), [fan])

  const place = (p: [number, number, number]) => {
    const s = st.current
    s.pos.set(p[0], floor(p[0], p[1], p[2] + 1) ?? p[2], p[1])
    s.steps = []
    s.air = null
    s.seen.x = 1e9
  }
  useEffect(() => {
    place(starts[0])
    camera.near = 0.3
    camera.fov = 45
    camera.updateProjectionMatrix()
    // taken once, when the mode opens
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const el = gl.domElement
    const down = (e: PointerEvent) => {
      if (e.button !== 0 && e.button !== 2) return
      const r = el.getBoundingClientRect()
      const rc = new THREE.Raycaster()
      rc.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera)
      const at = cb.current.pick(rc)
      const s = st.current
      if (!at || s.air) return
      const way = cb.current.nav.path([s.pos.x, s.pos.z, s.pos.y], [at.x, at.z, at.y], cb.current.speed)
      if (goal.current) {
        goal.current.position.set(at.x, at.y + 0.2, at.z)
        goal.current.visible = true
        ;(goal.current.material as THREE.MeshBasicMaterial).color.set(way ? '#4ade80' : '#f87171')
      }
      s.steps = way?.steps ?? []
    }
    const menu = (e: Event) => e.preventDefault()
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      const s = st.current
      s.dist = Math.min(90, Math.max(8, s.dist * Math.exp(e.deltaY * 0.001)))
    }
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (t && (['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName) || t.isContentEditable)) return
      const s = st.current
      if (e.code === 'KeyQ') s.turn -= Math.PI / 4
      else if (e.code === 'KeyE') s.turn += Math.PI / 4
      else if (e.code === 'KeyS') s.steps = []
      else if (e.code === 'Escape') cb.current.onExit()
      else if (/^Digit[1-9]$/.test(e.code)) {
        const p = cb.current.starts[Number(e.code[5]) - 1]
        if (p) place(p)
      } else return
      e.stopPropagation()
    }
    el.addEventListener('pointerdown', down)
    el.addEventListener('contextmenu', menu)
    el.addEventListener('wheel', wheel, { passive: false })
    window.addEventListener('keydown', key, { capture: true })
    return () => {
      el.removeEventListener('pointerdown', down)
      el.removeEventListener('contextmenu', menu)
      el.removeEventListener('wheel', wheel)
      window.removeEventListener('keydown', key, { capture: true })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gl, camera])

  useFrame((_, raw) => {
    const s = st.current
    let dt = Math.min(0.1, raw)
    const p = s.pos
    if (s.air) {
      const a = s.air
      a.t = Math.min(1, a.t + dt / a.time)
      const top = 4 * (2 + Math.max(0, a.to.h - a.from.y) * 0.35 + a.time * 1.5)
      p.set(a.from.x + (a.to.x - a.from.x) * a.t, a.from.y + (a.to.h - a.from.y) * a.t + top * a.t * (1 - a.t), a.from.z + (a.to.y - a.from.z) * a.t)
      if (a.t >= 1) s.air = null
    } else {
      while (dt > 0 && s.steps.length) {
        const n = s.steps[0]
        if (n.jump) {
          s.steps.shift()
          const time = jumpTime(Math.hypot(n.x - p.x, n.y - p.z), n.jump === 'portal')
          if (time) s.air = { from: p.clone(), to: n, t: 0, time }
          else p.set(n.x, n.h, n.y)
          break
        }
        const dx = n.x - p.x, dz = n.y - p.z, d = Math.hypot(dx, dz)
        const go = Math.min(d, speed * dt)
        if (d > 1e-3) {
          s.yaw = Math.atan2(dx, dz)
          p.x += (dx / d) * go
          p.z += (dz / d) * go
        }
        dt -= go / speed
        if (go >= d - 1e-3) s.steps.shift()
        const f = floor(p.x, p.z, p.y)
        if (f !== null) p.y = f
      }
    }
    const moving = !!s.air || s.steps.length > 0
    if (!moving && goal.current) goal.current.visible = false
    if (hero.current) {
      hero.current.position.copy(p)
      hero.current.rotation.y = s.yaw
    }
    // camera: turns and follows smoothly
    const now = camera.userData.turn as number | undefined
    const turn = now === undefined ? s.turn : now + (s.turn - now) * Math.min(1, raw * 8)
    camera.userData.turn = turn
    camera.position.set(p.x + Math.sin(turn) * Math.cos(TILT) * s.dist, p.y + Math.sin(TILT) * s.dist, p.z + Math.cos(turn) * Math.cos(TILT) * s.dist)
    camera.lookAt(p.x, p.y + 1, p.z)
    // what the hero sees, laid over the ground
    if (showSight && !s.air && s.seen.distanceTo(p) > 0.4) {
      s.seen.copy(p)
      const rays = 120, rings = 10
      const level = (x: number, y: number) => {
        const f = floor(x, y, p.y + 0.5)
        // below an island the hero stands on lies the ground
        return f ?? ground(x, y)
      }
      const reach = vision({ x: p.x, y: p.z, feet: p.y, radius: sight, rays, size, ground: level, tall })
      const pos = new Float32Array(rays * (rings + 1) * 3)
      const idx: number[] = []
      for (let i = 0; i < rays; i++) {
        const a = (i / rays) * Math.PI * 2, dx = Math.cos(a), dy = Math.sin(a)
        for (let r = 0; r <= rings; r++) {
          const d = (reach[i] * r) / rings, x = p.x + dx * d, y = p.z + dy * d
          pos.set([x, level(x, y) + 0.18, y], (i * (rings + 1) + r) * 3)
          if (r) {
            const q = i * (rings + 1) + r, n = ((i + 1) % rays) * (rings + 1) + r
            idx.push(q - 1, q, n - 1, q, n, n - 1)
          }
        }
      }
      fan.setAttribute('position', new THREE.BufferAttribute(pos, 3))
      fan.setIndex(idx)
      fan.computeBoundingSphere()
    }
    s.told += raw
    if (s.told > 0.2 || moving !== s.moving) {
      s.told = 0
      s.moving = moving
      cb.current.onInfo({ x: p.x, y: p.z, h: p.y, moving })
    }
  })

  return (
    <>
      <group ref={hero}>
        <mesh position={[0, 0.95, 0]} castShadow>
          <capsuleGeometry args={[0.38, 1.1, 6, 16]} />
          <meshStandardMaterial color={color} roughness={0.6} />
        </mesh>
        <mesh position={[0, 1.45, 0.36]}>
          <boxGeometry args={[0.45, 0.16, 0.2]} />
          <meshStandardMaterial color="#10131a" roughness={0.4} />
        </mesh>
        <mesh position={[0, 0.12, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[0.65, 0.8, 32]} />
          <meshBasicMaterial color={color} toneMapped={false} depthTest={false} transparent />
        </mesh>
      </group>
      <mesh ref={goal} visible={false} rotation={[-Math.PI / 2, 0, 0]}>
        <ringGeometry args={[0.45, 0.7, 32]} />
        <meshBasicMaterial toneMapped={false} depthTest={false} transparent />
      </mesh>
      {showSight && (
        <mesh geometry={fan} renderOrder={1} frustumCulled={false}>
          <meshBasicMaterial color="#ffe9a8" transparent opacity={0.16} depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
        </mesh>
      )}
    </>
  )
}

/** Colors the ground by the team that gets there first; stripes every five seconds, white where both arrive together. */
export function TravelOverlay({ nav, times, colors, geometry, w, h, heightAt }: {
  nav: Nav
  times: Float32Array[]
  colors: string[]
  geometry: THREE.BufferGeometry
  w: number
  h: number
  heightAt: (x: number, y: number) => number
}) {
  const texture = useMemo(() => {
    const px = new Uint8Array(nav.cols * nav.rows * 4)
    const rgb = colors.map((c) => new THREE.Color(c).convertLinearToSRGB().toArray().map((v) => v * 255))
    for (let c = 0; c < nav.cols * nav.rows; c++) {
      const [x, y] = nav.center(c)
      const g = heightAt(x, y)
      let n = -1
      for (let k = nav.head[c]; k < nav.head[c + 1]; k++) if (Math.abs(nav.height[k] - g) < 0.6) n = k
      if (n < 0) continue
      let first = 0
      for (let t = 1; t < times.length; t++) if (times[t][n] < times[first][n]) first = t
      const best = times[first][n]
      if (!Number.isFinite(best)) continue
      const even = times.some((t, i) => i !== first && Math.abs(t[n] - best) < 1)
      const band = Math.floor(best / 5) % 2 ? 0.75 : 1
      const color = even ? [255, 255, 255] : rgb[first]
      px.set([color[0] * band, color[1] * band, color[2] * band, even ? 190 : 120], c * 4)
    }
    const t = new THREE.DataTexture(px, nav.cols, nav.rows)
    t.colorSpace = THREE.SRGBColorSpace
    t.magFilter = THREE.LinearFilter
    t.needsUpdate = true
    return t
  }, [nav, times, colors, heightAt])
  useEffect(() => () => texture.dispose(), [texture])
  const material = useMemo(() => {
    // the terrain has no texture coordinates: they come from the position
    const m = new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, toneMapped: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 })
    m.onBeforeCompile = (s) => {
      s.uniforms.uTimes = m.userData.tex
      s.uniforms.uSize = m.userData.size
      s.vertexShader = s.vertexShader.replace('#include <common>', '#include <common>\nvarying vec2 vMap;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvMap = position.xz;')
      s.fragmentShader = s.fragmentShader.replace('#include <common>', '#include <common>\nvarying vec2 vMap;\nuniform sampler2D uTimes;\nuniform vec2 uSize;').replace('#include <map_fragment>', 'diffuseColor *= texture2D(uTimes, vMap / uSize);')
    }
    m.userData = { tex: { value: null }, size: { value: new THREE.Vector2(1, 1) } }
    return m
  }, [])
  useEffect(() => () => material.dispose(), [material])
  material.userData.tex.value = texture
  material.userData.size.value.set(w, h)
  return <mesh geometry={geometry} material={material} renderOrder={1} />
}
