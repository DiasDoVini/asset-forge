// Walk / fly through the map in first person. Mouse look with pointer lock; WASD or arrows move, Shift runs,
// Space jumps (walk) or rises (fly), C / Ctrl descends (fly), F switches walk ↔ fly, the wheel changes the speed,
// Esc leaves. Walking follows the terrain with gravity, stops at slopes steeper than MAX_SLOPE and slides around
// blocking objects (towers, trees, rocks...); flying ignores collisions but never goes under the ground. Islands,
// bridges and tunnel floors are walked like the ground, and jump pads and portals work. A map with a shape of its own ends
// at its outline: one can walk off it, falls, and is back where the ground was last underfoot.
import { useEffect, useRef } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'

export type WalkState = { fly: boolean; speed: number }

const EYE = 1.7
const RADIUS = 0.35
const GRAVITY = 18
const JUMP = 6.2
const MAX_SLOPE = 0.9 // rise / run (~42°)

export type Launch = { x: number; y: number; h: number; radius: number; to: [number, number, number]; portal: boolean }

export function WalkControls({ ground, open, sea, spawn, floor, launches = [], w, h, blockers, start, onExit, onState }: {
  /** The map ends at an outline: no invisible walls around its rectangle. */
  open?: boolean
  sea?: number | null // height of the water around it, where falling ends
  spawn?: [number, number, number] // x, y, height of a point that has ground
  ground: (x: number, y: number) => number
  /** The floor feet at a height can stand on at (x, y); null = a wall. */
  floor: (x: number, y: number, feet: number) => number | null
  launches?: Launch[] // jump pads and portals with a target
  w: number
  h: number
  blockers: [number, number, number, number][] // x, y, radius, height of the base
  start: THREE.Vector3 | null
  onExit: () => void
  onState?: (s: WalkState) => void
}) {
  const { camera, gl } = useThree()
  const st = useRef({ yaw: 0, pitch: -0.1, vy: 0, fly: false, speed: 6, onGround: false, keys: new Set<string>(), jump: null as null | { from: THREE.Vector3; to: Launch['to']; t: number; time: number }, armed: true })
  const safe = useRef<[number, number, number] | null>(null) // the last firm ground
  const exitRef = useRef(onExit)
  exitRef.current = onExit
  const stateRef = useRef(onState)
  stateRef.current = onState

  useEffect(() => {
    const s = st.current
    const el = gl.domElement
    // start where the camera looks at (or where the hero stands): on the island or in the tunnel there, or the ground
    const p = start ?? new THREE.Vector3(w / 2, 0, h / 2)
    const at = floor(p.x, p.z, p.y + 0.5) ?? ground(p.x, p.z)
    if (Number.isFinite(at)) camera.position.set(p.x, at + EYE, p.z)
    else if (spawn) camera.position.set(spawn[0], spawn[2] + EYE, spawn[1])
    safe.current = [camera.position.x, camera.position.y - EYE, camera.position.z]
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
    if (s.jump && !s.fly) {
      // thrown by a jump pad: an arc to its target
      const j = s.jump
      j.t = Math.min(1, j.t + dt / j.time)
      const top = 4 * (2 + Math.max(0, j.to[2] - j.from.y) * 0.35 + j.time * 1.5)
      p.set(j.from.x + (j.to[0] - j.from.x) * j.t, j.from.y + (j.to[2] - j.from.y) * j.t + top * j.t * (1 - j.t) + EYE, j.from.z + (j.to[1] - j.from.z) * j.t)
      if (j.t >= 1) {
        s.jump = null
        s.vy = 0
      }
      camera.quaternion.setFromEuler(new THREE.Euler(s.pitch, s.yaw, 0, 'YXZ'))
      return
    }
    if (s.fly) {
      const up = (k.has('Space') || k.has('KeyE') ? 1 : 0) - (k.has('KeyC') || k.has('ControlLeft') || k.has('KeyQ') ? 1 : 0)
      // flying forward follows the view pitch
      p.x += mx * Math.cos(s.pitch)
      p.z += mz * Math.cos(s.pitch)
      p.y += (Math.sin(s.pitch) * fwd + up) * sp * dt
      const far = open ? Math.max(w, h) : 40
      p.x = Math.min(w + far, Math.max(-far, p.x))
      p.z = Math.min(h + far, Math.max(-far, p.z))
      // a shaped map can be flown under, past its edge
      const g = ground(p.x, p.z)
      if (!open || p.y > g - 1.5) p.y = Math.max(g + 0.5, p.y)
      p.y = Math.max(-2 * Math.max(w, h), p.y)
    } else {
      const feet = p.y - EYE
      // slope limit: refuse a step that climbs too steeply
      const lim = open ? 60 : 0
      const nx = Math.min(w + lim, Math.max(-lim, p.x + mx)), nz = Math.min(h + lim, Math.max(-lim, p.z + mz))
      const here = floor(p.x, p.z, feet) ?? ground(p.x, p.z)
      const next = floor(nx, nz, feet)
      const rise = next === null ? Infinity : next - here
      const run2 = Math.hypot(nx - p.x, nz - p.z)
      if (run2 > 1e-4 && (next === null || (rise / run2 > MAX_SLOPE && s.onGround) || (here === -Infinity && next > feet + 1))) {
        mx = 0
        mz = 0
      }
      let x = Math.min(w + lim, Math.max(-lim, p.x + mx)), z = Math.min(h + lim, Math.max(-lim, p.z + mz))
      // slide around blocking objects (push out of their circles)
      for (const [bx, by, br, bh] of blockers) {
        if (Math.abs(bh - feet) > 5) continue // on an island above or on the ground below
        const dx = x - bx, dz = z - by
        const d = Math.hypot(dx, dz)
        const min = br + RADIUS
        if (d < min && d > 1e-5) {
          x = bx + (dx / d) * min
          z = by + (dz / d) * min
        }
      }
      if (floor(x, z, feet) !== null) {
        p.x = x
        p.z = z
      }
      s.vy -= GRAVITY * dt
      let y = feet + s.vy * dt
      const g = floor(p.x, p.z, feet) ?? (open && feet < ground(p.x, p.z) - 0.7 ? -Infinity : ground(p.x, p.z))
      s.onGround = y <= g + 0.02
      if (s.onGround && Number.isFinite(g) && (!open || [[2, 0], [-2, 0], [0, 2], [0, -2]].every(([dx, dz]) => Number.isFinite(floor(p.x + dx, p.z + dz, g) ?? g)))) safe.current = [p.x, g, p.z]
      if (!s.onGround && g === -Infinity && safe.current && y < Math.max(safe.current[1] - 40, sea ?? -Infinity)) {
        // fell off the map
        const [bx, by, bz] = safe.current
        p.set(bx, by + EYE, bz)
        s.vy = 0
        return
      }
      if (s.onGround) {
        y = g
        s.vy = 0
        if (k.has('Space')) s.vy = JUMP
        const pad = launches.find((l) => Math.hypot(l.x - p.x, l.y - p.z) < l.radius && Math.abs(l.h - y) < 1.5)
        // a portal does not send back someone who just arrived: step off it first
        if (!pad) s.armed = true
        else if (s.armed) {
          s.armed = false
          s.onGround = false
          if (pad.portal) y = pad.to[2]
          else s.jump = { from: new THREE.Vector3(p.x, y, p.z), to: pad.to, t: 0, time: Math.max(0.7, Math.hypot(pad.to[0] - p.x, pad.to[1] - p.z) / 28) }
          if (pad.portal) {
            p.x = pad.to[0]
            p.z = pad.to[1]
          }
        }
      }
      p.y = y + EYE
    }
    camera.quaternion.setFromEuler(new THREE.Euler(s.pitch, s.yaw, 0, 'YXZ'))
  })
  return null
}
