// Terrain for the 3D map view: a height grid in meters (from /map/heights.bin), a mesh built from it and a splat
// material — MeshStandardMaterial extended with per-material seamless albedo + normal maps (texture arrays) blended
// by the splat maps, each repeating every `tiling` meters, with a second rotated sample that hides the repetition.
// Light, shadows and fog stay three's own. Also: fast height sampling / ray picking and the client-side previews of
// sculpt and paint strokes (the server result replaces them when it arrives).
import * as THREE from 'three'

export type Heights = { rows: number; cols: number; w: number; h: number; data: Float32Array; water: number | null; edge?: Float32Array | null }
export type SurfaceMaterial = { id: string; name: string; tiling: number; roughness: number; splat: [number, number]; albedo_url: string; normal_url: string }
/** `walls`: materials that only the sides of the map use, without a splat channel. */
export type Surface = {
  splat: string[]; splat_width: number; splat_height: number; materials: SurfaceMaterial[]
  walls?: Pick<SurfaceMaterial, 'id' | 'roughness' | 'albedo_url' | 'normal_url'>[]
}

export const MAX_LAYERS = 12
const MESH_MAX_SIDE = 513

function sampleGrid(hm: Heights, data: Float32Array, x: number, y: number): number {
  const { rows, cols, w, h } = hm
  const fx = Math.min(cols - 1, Math.max(0, (x / w) * (cols - 1)))
  const fy = Math.min(rows - 1, Math.max(0, (y / h) * (rows - 1)))
  const c0 = Math.floor(fx), r0 = Math.floor(fy)
  const c1 = Math.min(cols - 1, c0 + 1), r1 = Math.min(rows - 1, r0 + 1)
  const tx = fx - c0, ty = fy - r0
  const a = data[r0 * cols + c0] * (1 - tx) + data[r0 * cols + c1] * tx
  const b = data[r1 * cols + c0] * (1 - tx) + data[r1 * cols + c1] * tx
  return a * (1 - ty) + b * ty
}

export const sampleHeight = (hm: Heights, x: number, y: number): number => sampleGrid(hm, hm.data, x, y)

/** Whether there is ground at a point: a map with a shape of its own ends at its outline (`edge`: meters to it). */
export const hasGround = (hm: Heights, x: number, y: number): boolean => !hm.edge || (x >= 0 && y >= 0 && x <= hm.w && y <= hm.h && sampleGrid(hm, hm.edge, x, y) >= 0)

/** Height of the ground, -Infinity where the map has none. */
export const groundAt = (hm: Heights, x: number, y: number): number => (hasGround(hm, x, y) ? sampleHeight(hm, x, y) : -Infinity)

/** Triangles of a grid cut where `d` (one value per vertex, positive inside) is 0. The new vertices come after the grid's:
 * the i-th lies `t[i]` of the way from vertex a[i] to b[i]. Same as outline.cut on the server, so the walls it makes fit. */
export function cutTriangles(faces: number[], d: Float32Array): { faces: number[]; a: number[]; b: number[]; t: number[] } {
  const out: number[] = []
  const a: number[] = [], b: number[] = [], t: number[] = []
  const made = new Map<number, number>()
  const n = d.length
  const cross = (p: number, q: number) => {
    const lo = Math.min(p, q), hi = Math.max(p, q)
    const key = lo * n + hi
    let v = made.get(key)
    if (v === undefined) {
      v = n + a.length
      made.set(key, v)
      a.push(lo)
      b.push(hi)
      t.push(Math.min(1, Math.max(0, d[lo] / (d[lo] - d[hi] || 1))))
    }
    return v
  }
  for (let i = 0; i < faces.length; i += 3) {
    let [p, q, r] = [faces[i], faces[i + 1], faces[i + 2]]
    const inside = Number(d[p] >= 0) + Number(d[q] >= 0) + Number(d[r] >= 0)
    if (inside === 0) continue
    if (inside === 3) {
      out.push(p, q, r)
      continue
    }
    // turned so that the corner that differs from the other two comes first
    const odd = inside === 1
    while (d[p] >= 0 !== odd) [p, q, r] = [q, r, p]
    const u = cross(p, q), v = cross(p, r)
    if (odd) out.push(p, u, v)
    else out.push(u, q, r, u, r, v)
  }
  return { faces: out, a, b, t }
}

/** Mesh grid over the height samples (decimated to at most MESH_MAX_SIDE per side). Vertex (x, h·exag, y).
 * `holes`: terrain cells (row, column) left out at the tunnel mouths; the mesh is finer when there are any. With an
 * outline the triangles are cut along it. */
export function buildGeometry(hm: Heights, exag: number, holes: [number, number][] = []): THREE.BufferGeometry {
  // the same grid as mesh.mesh_grid on the server, whose walls join this mesh
  const step = Math.max(1, Math.ceil((Math.max(hm.rows, hm.cols) - 1) / ((holes.length ? 1025 : MESH_MAX_SIDE) - 1)))
  const cols = Math.floor((hm.cols - 1) / step) + 1
  const rows = Math.floor((hm.rows - 1) / step) + 1
  const pos = new Float32Array(rows * cols * 3)
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const i = (r * cols + c) * 3
      const x = (c / (cols - 1)) * hm.w
      const y = (r / (rows - 1)) * hm.h
      pos[i] = x
      pos[i + 1] = sampleHeight(hm, x, y) * exag
      pos[i + 2] = y
    }
  }
  const skip = new Set(holes.map(([r, c]) => Math.min(rows - 2, Math.floor(r / step)) * cols + Math.min(cols - 2, Math.floor(c / step))))
  if (hm.edge) return cutGeometry(hm, exag, rows, cols, pos, skip)
  const idx = new Uint32Array(((rows - 1) * (cols - 1) - skip.size) * 6)
  let k = 0
  for (let r = 0; r < rows - 1; r++) {
    for (let c = 0; c < cols - 1; c++) {
      const a = r * cols + c, b = a + 1, d = a + cols, e = d + 1
      if (skip.has(a)) continue
      idx[k++] = a; idx[k++] = d; idx[k++] = b
      idx[k++] = b; idx[k++] = d; idx[k++] = e
    }
  }
  const g = new THREE.BufferGeometry()
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3))
  g.setIndex(new THREE.BufferAttribute(idx, 1))
  g.computeVertexNormals()
  g.computeBoundingSphere()
  g.userData = { rows, cols }
  return g
}

function cutGeometry(hm: Heights, exag: number, rows: number, cols: number, pos: Float32Array, skip: Set<number>): THREE.BufferGeometry {
  const d = new Float32Array(rows * cols)
  for (let i = 0; i < d.length; i++) d[i] = sampleGrid(hm, hm.edge!, pos[i * 3], pos[i * 3 + 2])
  const whole: number[] = [], partly: number[] = []
  for (let r = 0; r < rows - 1; r++) {
    for (let c = 0; c < cols - 1; c++) {
      const a = r * cols + c, b = a + 1, e = a + cols, f = e + 1
      const n = Number(d[a] >= 0) + Number(d[b] >= 0) + Number(d[e] >= 0) + Number(d[f] >= 0)
      if (n && !skip.has(a)) (n === 4 ? whole : partly).push(a, e, b, b, e, f)
    }
  }
  const cut = cutTriangles(partly, d)
  const all = new Float32Array(pos.length + cut.a.length * 3)
  all.set(pos)
  cut.a.forEach((a, i) => {
    for (let k = 0; k < 3; k++) all[pos.length + i * 3 + k] = pos[a * 3 + k] + (pos[cut.b[i] * 3 + k] - pos[a * 3 + k]) * cut.t[i]
  })
  // only the vertices in use: the rest would count for the bounds and the normals
  const id = new Int32Array(all.length / 3).fill(-1)
  const from: number[] = []
  const idx = new Uint32Array(whole.length + cut.faces.length)
  let k = 0
  for (const list of [whole, cut.faces]) for (const v of list) {
    if (id[v] < 0) { id[v] = from.length; from.push(v) }
    idx[k++] = id[v]
  }
  const used = new Float32Array(from.length * 3)
  from.forEach((v, i) => used.set(all.subarray(v * 3, v * 3 + 3), i * 3))
  const g = new THREE.BufferGeometry()
  g.setAttribute('position', new THREE.BufferAttribute(used, 3))
  g.setIndex(new THREE.BufferAttribute(idx, 1))
  g.computeVertexNormals()
  g.computeBoundingSphere()
  g.userData = { rows, cols, loose: true, exag }
  return g
}

/** Rewrites the vertex heights of the geometry inside a map-space box (after a local edit of `hm`). */
export function refreshGeometry(g: THREE.BufferGeometry, hm: Heights, exag: number, box?: [number, number, number, number]) {
  const { rows, cols, loose } = g.userData as { rows: number; cols: number; loose?: boolean }
  const pos = g.getAttribute('position') as THREE.BufferAttribute
  const arr = pos.array as Float32Array
  if (loose) { // cut along an outline: the vertices are not a grid any more
    const pad = (2 * Math.max(hm.w, hm.h)) / (Math.max(rows, cols) - 1)
    for (let i = 0; i < arr.length; i += 3) {
      if (!box || (arr[i] >= box[0] - pad && arr[i] <= box[2] + pad && arr[i + 2] >= box[1] - pad && arr[i + 2] <= box[3] + pad)) arr[i + 1] = sampleHeight(hm, arr[i], arr[i + 2]) * exag
    }
    pos.needsUpdate = true
    g.computeVertexNormals()
    g.computeBoundingSphere()
    return
  }
  const c0 = box ? Math.max(0, Math.floor((box[0] / hm.w) * (cols - 1)) - 1) : 0
  const c1 = box ? Math.min(cols - 1, Math.ceil((box[2] / hm.w) * (cols - 1)) + 1) : cols - 1
  const r0 = box ? Math.max(0, Math.floor((box[1] / hm.h) * (rows - 1)) - 1) : 0
  const r1 = box ? Math.min(rows - 1, Math.ceil((box[3] / hm.h) * (rows - 1)) + 1) : rows - 1
  for (let r = r0; r <= r1; r++) {
    for (let c = c0; c <= c1; c++) {
      const i = (r * cols + c) * 3
      arr[i + 1] = sampleHeight(hm, arr[i], arr[i + 2]) * exag
    }
  }
  pos.needsUpdate = true
  g.computeVertexNormals()
  g.computeBoundingSphere()
}

/** First hit of a ray on the height field (ray march + bisection), in map meters, or null. */
export function pickTerrain(hm: Heights, exag: number, ray: THREE.Ray): THREE.Vector3 | null {
  const o = ray.origin, d = ray.direction
  const span = Math.hypot(hm.w, hm.h) * 4
  const stepLen = Math.max(0.05, Math.min(hm.w / (hm.cols - 1), hm.h / (hm.rows - 1)) * 0.5)
  let t = 0
  let prevAbove = true
  let prevT = 0
  const p = new THREE.Vector3()
  for (let n = 0; n < 20000 && t < span; n++) {
    p.copy(o).addScaledVector(d, t)
    const inside = p.x >= 0 && p.z >= 0 && p.x <= hm.w && p.z <= hm.h && hasGround(hm, p.x, p.z)
    const ground = inside ? sampleHeight(hm, p.x, p.z) * exag : -Infinity
    const above = p.y > ground
    if (inside && !above && prevAbove && n > 0) {
      let a = prevT, b = t
      for (let i = 0; i < 20; i++) {
        const m = (a + b) / 2
        p.copy(o).addScaledVector(d, m)
        if (p.y > sampleHeight(hm, p.x, p.z) * exag || !hasGround(hm, p.x, p.z)) a = m
        else b = m
      }
      p.copy(o).addScaledVector(d, b)
      return p.clone()
    }
    prevAbove = above || !inside
    prevT = t
    const gap = inside ? Math.max(0, p.y - ground) : 0
    t += Math.max(stepLen, gap * 0.25) // longer steps high above the ground
  }
  return null
}

// ---------------------------------------------------------------- client-side stroke previews

const smooth = (e0: number, e1: number, x: number) => {
  const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0)))
  return t * t * (3 - 2 * t)
}

/** Same falloff as the server (terrain._profile): 1 inside `inner`, 0 beyond `outer`. */
const profile = (d: number, inner: number, outer: number) => 1 - smooth(inner, outer, d)

export type SculptMode = 'raise' | 'lower' | 'flatten' | 'smooth' | 'ramp'

/** Applies one brush dab to `hm` in place (approximation of the server op, for live feedback). Returns the box. */
export function sculptDab(hm: Heights, heightScale: number, mode: SculptMode, x: number, y: number, radius: number,
  strength: number, target: number | null): [number, number, number, number] {
  const { rows, cols, w, h, data } = hm
  const dx = w / (cols - 1), dy = h / (rows - 1)
  const c0 = Math.max(0, Math.floor((x - radius) / dx)), c1 = Math.min(cols - 1, Math.ceil((x + radius) / dx))
  const r0 = Math.max(0, Math.floor((y - radius) / dy)), r1 = Math.min(rows - 1, Math.ceil((y + radius) / dy))
  const k = strength * 0.35 // a dab is a fraction of a stroke: the dabs along a stroke add up to about one op
  let avg = 0, n = 0
  if (mode === 'smooth') {
    for (let r = r0; r <= r1; r++) for (let c = c0; c <= c1; c++) { avg += data[r * cols + c]; n++ }
    avg /= Math.max(1, n)
  }
  for (let r = r0; r <= r1; r++) {
    for (let c = c0; c <= c1; c++) {
      const d = Math.hypot(c * dx - x, r * dy - y)
      const m = profile(d, radius * 0.35, radius) * k
      if (m <= 0) continue
      const i = r * cols + c
      if (mode === 'raise') data[i] = Math.min(heightScale, data[i] + m * 0.15 * heightScale)
      else if (mode === 'lower') data[i] = Math.max(0, data[i] - m * 0.15 * heightScale)
      else if (mode === 'flatten') data[i] = data[i] * (1 - m) + (target ?? data[i]) * m
      else data[i] = data[i] * (1 - m) + avg * m
    }
  }
  return [x - radius, y - radius, x + radius, y + radius]
}

export type SplatData = { w: number; h: number; width: number; height: number; pages: { data: Uint8Array; texture: THREE.DataTexture }[] }

/** Paints material `index` over the splat data (alpha-over, like the server) around (x, y). */
export function paintDab(splat: SplatData, index: number, x: number, y: number, radius: number, strength: number) {
  const { w, h, width, height, pages } = splat
  const page = Math.floor(index / 4), ch = index % 4
  if (page >= pages.length) return
  const px = (x / w) * (width - 1), py = (y / h) * (height - 1)
  const rx = (radius / w) * (width - 1), ry = (radius / h) * (height - 1)
  const c0 = Math.max(0, Math.floor(px - rx)), c1 = Math.min(width - 1, Math.ceil(px + rx))
  const r0 = Math.max(0, Math.floor(py - ry)), r1 = Math.min(height - 1, Math.ceil(py + ry))
  for (let r = r0; r <= r1; r++) {
    for (let c = c0; c <= c1; c++) {
      const d = Math.hypot(((c - px) / (width - 1)) * w, ((r - py) / (height - 1)) * h)
      const a = smooth(radius, radius * 0.5, d) * strength * 0.5
      if (a <= 0) continue
      const o = (r * width + c) * 4
      for (const p of pages) for (let q = 0; q < 4; q++) p.data[o + q] = p.data[o + q] * (1 - a)
      const arr = pages[page].data
      arr[o + ch] = Math.min(255, arr[o + ch] + 255 * a)
    }
  }
  for (const p of pages) p.texture.needsUpdate = true
}

// ---------------------------------------------------------------- loading

export async function fetchHeights(url: string, doc: unknown, w: number, h: number, signal?: AbortSignal): Promise<Heights> {
  const r = await fetch(url, { method: 'POST', body: JSON.stringify({ doc }), headers: { 'Content-Type': 'application/json' }, signal })
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
  const rows = Number(r.headers.get('X-Rows')), cols = Number(r.headers.get('X-Cols'))
  const water = r.headers.get('X-Water')
  const data = new Float32Array(await r.arrayBuffer())
  return { rows, cols, w, h, data, water: water ? Number(water) : null }
}

/** Meters from every height sample to the outline of the map (see /map/edge.bin), null when it fills its rectangle. */
export async function fetchEdge(url: string, doc: unknown, signal?: AbortSignal): Promise<Float32Array | null> {
  const r = await fetch(url, { method: 'POST', body: JSON.stringify({ doc }), headers: { 'Content-Type': 'application/json' }, signal })
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
  return r.status === 204 ? null : new Float32Array(await r.arrayBuffer())
}

async function imageData(url: string, size?: number): Promise<ImageData> {
  const blob = await (await fetch(url)).blob()
  const bmp = await createImageBitmap(blob, { colorSpaceConversion: 'none', premultiplyAlpha: 'none' })
  const W = size ?? bmp.width, H = size ?? bmp.height
  const c = new OffscreenCanvas(W, H)
  const ctx = c.getContext('2d', { willReadFrequently: true })!
  ctx.drawImage(bmp, 0, 0, W, H)
  bmp.close()
  return ctx.getImageData(0, 0, W, H)
}

/** Splat pages from the surface route: raw RGBA bytes (a PNG would come back alpha-premultiplied from the browser). */
export async function loadSplat(surface: Surface, w: number, h: number): Promise<SplatData> {
  const { splat_width: width, splat_height: height } = surface
  const pages = await Promise.all(surface.splat.map(async (u) => {
    const data = new Uint8Array(await (await fetch(u)).arrayBuffer())
    const tex = new THREE.DataTexture(data, width, height, THREE.RGBAFormat)
    tex.magFilter = THREE.LinearFilter
    tex.minFilter = THREE.LinearFilter
    tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping
    tex.needsUpdate = true
    return { data, texture: tex }
  }))
  return { w, h, width, height, pages }
}

/** Albedo and normal maps of every material as two texture arrays (layer = material index). */
export async function loadLayers(mats: SurfaceMaterial[], size: number, maxAniso: number): Promise<{ albedo: THREE.DataArrayTexture; normal: THREE.DataArrayTexture }> {
  const n = Math.max(1, Math.min(MAX_LAYERS, mats.length))
  const alb = new Uint8Array(size * size * 4 * n)
  const nrm = new Uint8Array(size * size * 4 * n)
  await Promise.all(mats.slice(0, n).flatMap((m, i) => [
    imageData(m.albedo_url, size).then((im) => alb.set(im.data, i * size * size * 4)),
    imageData(m.normal_url, size).then((im) => nrm.set(im.data, i * size * size * 4)),
  ]))
  const make = (data: Uint8Array, srgb: boolean) => {
    const t = new THREE.DataArrayTexture(data, size, size, n)
    t.format = THREE.RGBAFormat
    t.wrapS = t.wrapT = THREE.RepeatWrapping
    t.magFilter = THREE.LinearFilter
    t.minFilter = THREE.LinearMipmapLinearFilter
    t.generateMipmaps = true
    t.anisotropy = maxAniso
    t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace
    t.needsUpdate = true
    return t
  }
  return { albedo: make(alb, true), normal: make(nrm, false) }
}

// ---------------------------------------------------------------- material

export type SplatUniforms = {
  uSplat: { value: THREE.Texture[] }
  uAlbedo: { value: THREE.DataArrayTexture | null }
  uNormal: { value: THREE.DataArrayTexture | null }
  uTiling: { value: number[] }
  uCount: { value: number }
  uMapSize: { value: THREE.Vector2 }
  uNormalStrength: { value: number }
  uVariation: { value: number }
}

const EMPTY = new THREE.DataTexture(new Uint8Array([255, 0, 0, 0]), 1, 1)
EMPTY.needsUpdate = true

export type SplatMaterial = THREE.MeshStandardMaterial & { userData: { uniforms: SplatUniforms } }

export function splatMaterial(): SplatMaterial {
  const uniforms: SplatUniforms = {
    uSplat: { value: [EMPTY, EMPTY, EMPTY] },
    uAlbedo: { value: null },
    uNormal: { value: null },
    uTiling: { value: new Array(MAX_LAYERS).fill(4) },
    uCount: { value: 0 },
    uMapSize: { value: new THREE.Vector2(100, 100) },
    uNormalStrength: { value: 1 },
    uVariation: { value: 1 },
  }
  const mat = new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.92, metalness: 0 }) as SplatMaterial
  mat.userData.uniforms = uniforms
  mat.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms)
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vTWorld;\nvarying vec3 vTNormal;')
      .replace('#include <worldpos_vertex>', '#include <worldpos_vertex>\nvTWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;\nvTNormal = normalize(mat3(modelMatrix) * objectNormal);')
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
varying vec3 vTWorld;
varying vec3 vTNormal;
uniform sampler2D uSplat[3];
uniform highp sampler2DArray uAlbedo;
uniform highp sampler2DArray uNormal;
uniform float uTiling[${MAX_LAYERS}];
uniform int uCount;
uniform vec2 uMapSize;
uniform float uNormalStrength;
uniform float uVariation;
vec3 tNormalAcc;
vec2 rot(vec2 p, float a) { float c = cos(a), s = sin(a); return vec2(c * p.x - s * p.y, s * p.x + c * p.y); }`)
      .replace('#include <map_fragment>', `
{
  vec2 suv = clamp(vTWorld.xz / uMapSize, 0.0, 1.0);
  vec4 s0 = texture2D(uSplat[0], suv);
  vec4 s1 = texture2D(uSplat[1], suv);
  vec4 s2 = texture2D(uSplat[2], suv);
  float ws[${MAX_LAYERS}];
  ws[0] = s0.r; ws[1] = s0.g; ws[2] = s0.b; ws[3] = s0.a;
  ws[4] = s1.r; ws[5] = s1.g; ws[6] = s1.b; ws[7] = s1.a;
  ws[8] = s2.r; ws[9] = s2.g; ws[10] = s2.b; ws[11] = s2.a;
  vec3 acc = vec3(0.0);
  vec3 nacc = vec3(0.0);
  float wsum = 0.0;
  for (int i = 0; i < ${MAX_LAYERS}; i++) {
    if (i >= uCount) break;
    float w = ws[i];
    if (w < 0.003) continue;
    vec2 t = vTWorld.xz / max(uTiling[i], 0.01);
    vec2 t2 = rot(t, 0.71) * 0.41 + vec2(0.37, 0.19);
    vec3 a = texture(uAlbedo, vec3(t, float(i))).rgb;
    vec3 a2 = texture(uAlbedo, vec3(t2, float(i))).rgb;
    a = mix(a, a2, 0.33 * uVariation);
    vec3 n = texture(uNormal, vec3(t, float(i))).xyz * 2.0 - 1.0;
    acc += a * w;
    nacc += n * w;
    wsum += w;
  }
  acc = wsum > 0.0 ? acc / wsum : vec3(0.42, 0.43, 0.40);
  tNormalAcc = wsum > 0.0 ? nacc / wsum : vec3(0.0, 0.0, 1.0);
  diffuseColor.rgb *= acc;
}`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
{
  vec3 tn = normalize(vec3(tNormalAcc.xy * uNormalStrength, max(tNormalAcc.z, 0.15)));
  vec3 Nw = normalize(vTNormal);
  vec3 T = normalize(vec3(1.0, 0.0, 0.0) - Nw * Nw.x);
  vec3 B = normalize(cross(Nw, T));
  vec3 nW = normalize(T * tn.x + B * tn.y + Nw * tn.z);
  normal = normalize((viewMatrix * vec4(nW, 0.0)).xyz);
}`)
  }
  mat.customProgramCacheKey = () => 'af-splat-terrain-v1'
  return mat
}
