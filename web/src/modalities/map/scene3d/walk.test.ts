// Walking at the edge of a map with a shape of its own. The component runs with its hooks replaced by plain calls: every
// `step` is one frame.
import * as THREE from 'three'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const camera = new THREE.PerspectiveCamera()
const listeners: Record<string, ((e: unknown) => void)[]> = {}
const add = (name: string, f: (e: unknown) => void) => { (listeners[name] ??= []).push(f) }
let frame: (state: unknown, dt: number) => void = () => {}

vi.mock('react', async (orig) => ({ ...(await orig<object>()), useRef: (v: unknown) => ({ current: v }), useEffect: (f: () => void) => { f() } }))
vi.mock('@react-three/fiber', () => ({
  useThree: () => ({ camera, gl: { domElement: { addEventListener: add, requestPointerLock: () => {} } } }),
  useFrame: (f: typeof frame) => { frame = f },
}))

const { WalkControls } = await import('./walk')

const SIZE = 40
// a flat map 10 m high whose ground is a circle
const ground = (x: number, y: number) => (Math.hypot(x - SIZE / 2, y - SIZE / 2) <= SIZE / 2 ? 10 : -Infinity)
const floor = (x: number, y: number, feet: number) => (ground(x, y) <= feet + 0.7 ? ground(x, y) : null)

function start(props: Partial<Parameters<typeof WalkControls>[0]> = {}, at = new THREE.Vector3(SIZE / 2, 10, SIZE / 2)) {
  camera.position.set(0, 0, 0)
  camera.rotation.set(0, 0, 0) // looks to -z: the top of the map
  camera.updateMatrixWorld()
  WalkControls({ ground, floor, w: SIZE, h: SIZE, blockers: [], start: at, onExit: () => {}, open: true, ...props })
}
const key = (code: string, type = 'keydown') => listeners[type].forEach((f) => f({ code, type, preventDefault: () => {} }))
const step = (n: number) => { for (let i = 0; i < n; i++) frame(null, 1 / 60) }

beforeEach(() => {
  for (const k of Object.keys(listeners)) delete listeners[k]
  vi.stubGlobal('document', { addEventListener: add, pointerLockElement: null })
  vi.stubGlobal('window', { addEventListener: add })
})

describe('walking on a shaped map', () => {
  it('falls off the edge and comes back to firm ground', () => {
    start()
    key('KeyW')
    let low = Infinity
    let past = false
    for (let i = 0; i < 600 && !past; i++) { step(1); past = camera.position.z < -0.5 }
    expect(past).toBe(true) // no invisible wall at the end of the rectangle
    key('KeyW', 'keyup')
    for (let i = 0; i < 400; i++) { step(1); low = Math.min(low, camera.position.y) }
    expect(low).toBeLessThan(0)
    expect(camera.position.y).toBeGreaterThan(10)
    expect(Number.isFinite(ground(camera.position.x, camera.position.z))).toBe(true)
    step(120)
    expect(camera.position.y).toBeGreaterThan(10) // and stays there
  })
  it('stops falling at the sea around it', () => {
    start({ sea: 6 })
    key('KeyW')
    let low = Infinity
    for (let i = 0; i < 600; i++) { step(1); low = Math.min(low, camera.position.y) }
    expect(low).toBeGreaterThan(4)
  })
  it('starts on the ground when the camera looks into a hole', () => {
    start({ spawn: [20, 20, 10] }, new THREE.Vector3(1, 0, 1))
    expect([camera.position.x, camera.position.z]).toEqual([20, 20])
  })
  it('keeps the limits of a map without a shape', () => {
    start({ open: false, ground: () => 10, floor: () => 10 })
    key('KeyW')
    step(900)
    expect(camera.position.z).toBeGreaterThanOrEqual(0)
    expect(camera.position.y).toBeGreaterThan(10)
  })
  it('flies past the edge and under the map', () => {
    start()
    key('KeyF')
    key('KeyW')
    step(300)
    key('KeyW', 'keyup')
    key('KeyC')
    step(600)
    expect(camera.position.z).toBeLessThan(0)
    expect(camera.position.y).toBeLessThan(0)
  })
})
