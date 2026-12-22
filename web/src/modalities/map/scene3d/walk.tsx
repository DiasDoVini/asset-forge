// Walk / fly through the map in first person. Mouse look with pointer lock; WASD or arrows move, Shift runs,
// Space jumps (walk) or rises (fly), C / Ctrl descends (fly), F switches walk ↔ fly, the wheel changes the speed,
// Esc leaves. Walking follows the terrain with gravity, stops at slopes steeper than MAX_SLOPE and slides around
// blocking objects (towers, trees, rocks...); flying ignores collisions but never goes under the ground.
import { useEffect, useRef } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'

export type WalkState = { fly: boolean; speed: number }

const EYE = 1.7
const RADIUS = 0.35
const GRAVITY = 18
const JUMP = 6.2
const MAX_SLOPE = 0.9 // rise / run (~42°)

export function WalkControls({ ground, w, h, blockers, start, onExit, onState }: {
  ground: (x: number, y: number) => number
  w: number
  h: number
  blockers: [number, number, number][]
  start: THREE.Vector3 | null
  onExit: () => void
  onState?: (s: WalkState) => void
}) {
  const { camera, gl } = useThree()
  const st = useRef({ yaw: 0, pitch: -0.1, vy: 0, fly: false, speed: 6, onGround: false, keys: new Set<string>() })
  const exitRef = useRef(onExit)
  exitRef.current = onExit
  const stateRef = useRef(onState)
  stateRef.current = onState

  useEffect(() => {
    const s = st.current
    const el = gl.domElement
    // start where the camera looks at, on the ground
    const p = start ?? new THREE.Vector3(w / 2, 0, h / 2)
    camera.position.set(p.x, ground(p.x, p.z) + EYE, p.z)
    const dir = new THREE.Vector3()
    camera.getWorldDirection(dir)
    s.yaw = Math.atan2(-dir.x, -dir.z)
    s.pitch = -0.05
    s.vy = 0
    if ((camera as THREE.PerspectiveCamera).isPerspectiveCamera) {
      const pc = camera as THREE.PerspectiveCamera
      pc.near = 0.05
      pc.fov = 70
      pc.updateProjectionMatrix()
    }
    const lock = () => {
      // some embedded browsers refuse pointer lock: the view still moves with the keys
      if (document.pointerLockElement !== el) Promise.resolve(el.requestPointerLock?.()).catch(() => {})
    }
    lock()
    const onMove = (e: MouseEvent) => {
      // without pointer lock (refused, or before the first click) dragging with the left button looks around
      if (document.pointerLockElement !== el && !(e.buttons & 1 && e.target === el)) return
      s.yaw -= e.movementX * 0.0022
      s.pitch = Math.max(-1.5, Math.min(1.5, s.pitch - e.movementY * 0.0022))
    }
    const onLockChange = () => { if (document.pointerLockElement !== el) exitRef.current() }
    const onKey = (e: KeyboardEvent) => {
      const k = e.code
      if (e.type === 'keydown') {
        if (k === 'KeyF') {
          s.fly = !s.fly
          s.vy = 0
          stateRef.current?.({ fly: s.fly, speed: s.speed })
        }
        s.keys.add(k)
        if (['Space', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(k)) e.preventDefault()
      } else s.keys.delete(k)
    }
    const onWheel = (e: WheelEvent) => {
      s.speed = Math.max(1, Math.min(120, s.speed * Math.exp(-e.deltaY * 0.001)))
      stateRef.current?.({ fly: s.fly, speed: s.speed })
      e.preventDefault()
    }
    el.addEventListener('click', lock)
    document.addEventListener('mousemove', onMove)
    document.addEventListener('pointerlockchange', onLockChange)
    window.addEventListener('keydown', onKey)
    window.addEventListener('keyup', onKey)
    el.addEventListener('wheel', onWheel, { passive: false })
    stateRef.current?.({ fly: s.fly, speed: s.speed })
    return () => {
      el.removeEventListener('click', lock)
      document.removeEventListener('mousemove', onMove)
      document.removeEventListener('pointerlockchange', onLockChange)
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('keyup', onKey)
      el.removeEventListener('wheel', onWheel)
      if (document.pointerLockElement === el) document.exitPointerLock()
      s.keys.clear()
    }
    // the start position is taken once, when walk mode opens
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [camera, gl])

  useFrame((_, dtRaw) => {
    const s = st.current
    const dt = Math.min(0.05, dtRaw)
    const k = s.keys
    const fwd = (k.has('KeyW') || k.has('ArrowUp') ? 1 : 0) - (k.has('KeyS') || k.has('ArrowDown') ? 1 : 0)
    const side = (k.has('KeyD') || k.has('ArrowRight') ? 1 : 0) - (k.has('KeyA') || k.has('ArrowLeft') ? 1 : 0)
    const run = k.has('ShiftLeft') || k.has('ShiftRight') ? 2.2 : 1
    const sp = s.speed * run
    const sin = Math.sin(s.yaw), cos = Math.cos(s.yaw)
    // forward = -Z rotated by yaw
    let mx = (-sin * fwd + cos * side) * sp * dt
    let mz = (-cos * fwd - sin * side) * sp * dt
    const p = camera.position
    if (s.fly) {
      const up = (k.has('Space') || k.has('KeyE') ? 1 : 0) - (k.has('KeyC') || k.has('ControlLeft') || k.has('KeyQ') ? 1 : 0)
      // flying forward follows the view pitch
      p.x += mx * Math.cos(s.pitch)
      p.z += mz * Math.cos(s.pitch)
      p.y += (Math.sin(s.pitch) * fwd + up) * sp * dt
      p.x = Math.min(w + 40, Math.max(-40, p.x))
      p.z = Math.min(h + 40, Math.max(-40, p.z))
      p.y = Math.max(ground(p.x, p.z) + 0.5, p.y)
    } else {
      const feet = p.y - EYE
      // slope limit: refuse a step that climbs too steeply
      const nx = Math.min(w, Math.max(0, p.x + mx)), nz = Math.min(h, Math.max(0, p.z + mz))
      const rise = ground(nx, nz) - ground(p.x, p.z)
      const run2 = Math.hypot(nx - p.x, nz - p.z)
      if (run2 > 1e-4 && rise / run2 > MAX_SLOPE && s.onGround) {
        mx = 0
        mz = 0
      }
      let x = Math.min(w, Math.max(0, p.x + mx)), z = Math.min(h, Math.max(0, p.z + mz))
      // slide around blocking objects (push out of their circles)
      for (const [bx, by, br] of blockers) {
        const dx = x - bx, dz = z - by
        const d = Math.hypot(dx, dz)
        const min = br + RADIUS
        if (d < min && d > 1e-5) {
          x = bx + (dx / d) * min
          z = by + (dz / d) * min
        }
      }
      p.x = x
      p.z = z
      s.vy -= GRAVITY * dt
      let y = feet + s.vy * dt
      const g = ground(p.x, p.z)
      s.onGround = y <= g + 0.02
      if (s.onGround) {
        y = g
        s.vy = 0
        if (k.has('Space')) s.vy = JUMP
      }
      p.y = y + EYE
    }
    camera.quaternion.setFromEuler(new THREE.Euler(s.pitch, s.yaw, 0, 'YXZ'))
  })
  return null
}
