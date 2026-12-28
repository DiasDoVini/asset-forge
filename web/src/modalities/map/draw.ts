// Draws the editor overlay on a 2D canvas: base render (terrain + scatter from the server), painted tile cells (while
// the render is stale), regions, paths,
// objects (asset preview or a kind icon in team colors), selection, drafts and brush cursor.
import { catmullRom, heading, islandOutline, objectTarget, toScreen, type ShapeType, type View } from './geometry'
import { isRiver } from './rivers'
import type { Kind, MapDoc, MapObject, MapPath, Point, ResolvedRef, ScatterInstance } from './types'

export type Selection = { type: 'object' | ShapeType; id: string } | null

export type DrawState = {
  doc: MapDoc
  view: View
  base: HTMLImageElement | null
  scatter: ScatterInstance[] | null // shown only while the base render is stale
  kinds: Map<string, Kind>
  refs: Map<string, { ref: ResolvedRef; img: HTMLImageElement | null }>
  selection: Selection
  extraSelection: string[] // object ids selected with the main one (mirrored pair)
  draft: Point[] | null
  draftClosed: boolean
  cursor: Point | null
  circle: { at: Point; radius: number } | null // island being drawn
  draftWidth: number // meters of the line being drawn (bridge, tunnel), 0 = a thin line
  brush: number | null // meters
  grid: boolean
  labels: boolean
  stale: boolean // the render does not show the document yet
  zones: boolean // circles of the shrinking safe area
  hidden: Set<string>
  shape: { lines: Point[][]; points: Point[][] | null; chosen: number | null } | null // outline of a map that is not a rectangle, and the points of a drawing being edited
  tileColors: Map<string, string> | null // terrain id -> color; draws the tile cells as an overlay (null = do not)
}

const REGION_COLORS: Record<string, string> = {
  base: '#f5d76e', jungle: '#2f9e44', lane: '#c9a27a', river: '#3b82f6', water: '#1d4ed8', forest: '#2b8a3e',
  town: '#c08457', plaza: '#e8c48a', brush: '#69db7c', spawn: '#ffd43b', objective: '#e64980', exclusion: '#fa5252', custom: '#adb5bd',
}
const PATH_COLORS: Record<string, string> = {
  lane: '#f1c27d', road: '#d6b08a', trail: '#b08968', river: '#4dabf7', stream: '#74c0fc', wall: '#868e96', fence: '#a8907a',
}

export function teamColor(doc: MapDoc, team: string | null): string | null {
  return team ? doc.teams.find((t) => t.id === team)?.color ?? null : null
}

export function objectRadius(o: MapObject, kinds: Map<string, Kind>): number {
  return (o.radius ?? kinds.get(o.kind)?.radius ?? 1.5) * o.scale
}

function poly(ctx: CanvasRenderingContext2D, v: View, pts: Point[], closed: boolean) {
  ctx.beginPath()
  pts.forEach((p, i) => {
    const [x, y] = toScreen(v, p[0], p[1])
    if (i === 0) ctx.moveTo(x, y)
    else ctx.lineTo(x, y)
  })
  if (closed) ctx.closePath()
}

function trace(ctx: CanvasRenderingContext2D, v: View, lines: Point[][]) {
  ctx.beginPath()
  for (const l of lines) {
    l.forEach((p, i) => {
      const [x, y] = toScreen(v, p[0], p[1])
      if (i === 0) ctx.moveTo(x, y)
      else ctx.lineTo(x, y)
    })
    ctx.closePath()
  }
}

function vertices(ctx: CanvasRenderingContext2D, v: View, pts: Point[], color: string) {
  for (const p of pts) {
    const [x, y] = toScreen(v, p[0], p[1])
    ctx.beginPath()
    ctx.rect(x - 4, y - 4, 8, 8)
    ctx.fillStyle = '#fff'
    ctx.fill()
    ctx.strokeStyle = color
    ctx.lineWidth = 2
    ctx.stroke()
  }
}

/** Marks across a selected river where its stretches and waterfalls start. */
function riverMarks(ctx: CanvasRenderingContext2D, v: View, p: MapPath, line: Point[]) {
  const run = [0]
  for (let i = 1; i < line.length; i++) run.push(run[i - 1] + Math.hypot(line[i][0] - line[i - 1][0], line[i][1] - line[i - 1][1]))
  const total = run[run.length - 1]
  if (!total) return
  for (const s of p.sections ?? []) {
    const at = s.at * total
    let i = run.findIndex((r) => r >= at)
    i = Math.max(1, i < 0 ? line.length - 1 : i)
    const [a, b] = [line[i - 1], line[i]]
    const len = run[i] - run[i - 1] || 1, t = (at - run[i - 1]) / len
    const x = a[0] + (b[0] - a[0]) * t, y = a[1] + (b[1] - a[1]) * t
    const h = (s.width ?? p.width) / 2 + 1, nx = -(b[1] - a[1]) / len, ny = (b[0] - a[0]) / len
    const [q, r] = [toScreen(v, x + nx * h, y + ny * h), toScreen(v, x - nx * h, y - ny * h)]
    ctx.beginPath()
    ctx.moveTo(q[0], q[1])
    ctx.lineTo(r[0], r[1])
    ctx.strokeStyle = s.drop > 0 ? '#ffffff' : '#fcc419'
    ctx.lineWidth = s.drop > 0 ? 5 : 2.5
    ctx.stroke()
    ctx.font = '11px sans-serif'
    ctx.fillStyle = '#fff'
    ctx.strokeStyle = 'rgba(0,0,0,0.7)'
    ctx.lineWidth = 3
    const text = `${Math.round(s.at * 100)}%${s.drop > 0 ? ` ↓${s.drop} m` : ''}`
    ctx.strokeText(text, q[0] + 5, q[1])
    ctx.fillText(text, q[0] + 5, q[1])
  }
}

function kindGlyph(ctx: CanvasRenderingContext2D, shape: string, x: number, y: number, r: number) {
  ctx.beginPath()
  if (shape === 'box') ctx.rect(x - r * 0.8, y - r * 0.8, r * 1.6, r * 1.6)
  else if (shape === 'cone') {
    ctx.moveTo(x, y - r)
    ctx.lineTo(x + r * 0.9, y + r * 0.7)
    ctx.lineTo(x - r * 0.9, y + r * 0.7)
    ctx.closePath()
  } else ctx.arc(x, y, r, 0, Math.PI * 2)
}

/** Dashed arc from a jump pad to its target, bent to the same side as in the server's render. */
function drawJump(ctx: CanvasRenderingContext2D, v: View, from: Point, to: Point, r: number, color: string) {
  const [ax, ay] = toScreen(v, from[0], from[1])
  const [bx, by] = toScreen(v, to[0], to[1])
  if (Math.hypot(bx - ax, by - ay) <= r) return
  const cx = (ax + bx) / 2 + (by - ay) * 0.22
  const cy = (ay + by) / 2 - (bx - ax) * 0.22
  const a = Math.atan2(by - cy, bx - cx)
  ctx.save()
  ctx.strokeStyle = ctx.fillStyle = color
  ctx.lineWidth = 2
  ctx.setLineDash([7, 5])
  ctx.beginPath()
  ctx.moveTo(ax, ay)
  ctx.quadraticCurveTo(cx, cy, bx, by)
  ctx.stroke()
  ctx.setLineDash([])
  ctx.beginPath()
  ctx.moveTo(bx, by)
  ctx.lineTo(bx - 11 * Math.cos(a - 0.45), by - 11 * Math.sin(a - 0.45))
  ctx.lineTo(bx - 11 * Math.cos(a + 0.45), by - 11 * Math.sin(a + 0.45))
  ctx.closePath()
  ctx.fill()
  ctx.restore()
}

/** Painted tile cells as semi-transparent squares, one path per terrain. */
function drawTileCells(ctx: CanvasRenderingContext2D, s: DrawState, colors: Map<string, string>) {
  const layer = s.doc.tiles!
  const v = s.view
  const k = layer.cell * v.scale
  const paths = new Map<string, Path2D>()
  layer.grid.forEach((line, r) => {
    for (let c = 0; c < line.length; c++) {
      const ch = line[c]
      if (ch === '.' || !colors.has(ch)) continue
      let p = paths.get(ch)
      if (!p) paths.set(ch, (p = new Path2D()))
      const [x, y] = toScreen(v, c * layer.cell, r * layer.cell)
      p.rect(x, y, k + 0.5, k + 0.5)
    }
  })
  ctx.save()
  ctx.globalAlpha = 0.5
  for (const [ch, p] of paths) {
    ctx.fillStyle = colors.get(ch)!
    ctx.fill(p)
  }
  ctx.restore()
}

export function drawMap(ctx: CanvasRenderingContext2D, s: DrawState, w: number, h: number) {
  const { doc, view: v } = s
  const [W, H] = doc.size
  ctx.clearRect(0, 0, w, h)
  // map frame
  const [x0, y0] = toScreen(v, 0, 0)
  const [x1, y1] = toScreen(v, W, H)
  ctx.fillStyle = '#1b1d22'
  if (s.shape) {
    // only the ground: the last render may still show the shape from before
    ctx.save()
    trace(ctx, v, s.shape.lines)
    ctx.fill('evenodd')
    ctx.clip('evenodd')
  } else ctx.fillRect(x0, y0, x1 - x0, y1 - y0)
  if (s.base) {
    ctx.imageSmoothingEnabled = true
    ctx.drawImage(s.base, x0, y0, x1 - x0, y1 - y0)
  }
  if (s.shape) ctx.restore()
  // stale base: scatter as dots
  if (s.scatter && !s.hidden.has('scatter')) {
    ctx.fillStyle = 'rgba(40,80,40,0.8)'
    for (const i of s.scatter) {
      const [sx, sy] = toScreen(v, i.x, i.y)
      ctx.beginPath()
      ctx.arc(sx, sy, Math.max(1.5, i.radius * v.scale * 0.6), 0, Math.PI * 2)
      ctx.fill()
    }
  }
  if (s.tileColors && doc.tiles && !s.hidden.has(doc.tiles.layer)) drawTileCells(ctx, s, s.tileColors)
  if (s.grid) {
    const step = W > 600 ? 50 : W > 150 ? 10 : 5
    ctx.strokeStyle = 'rgba(255,255,255,0.08)'
    ctx.lineWidth = 1
    ctx.beginPath()
    for (let gx = 0; gx <= W; gx += step) {
      const [a] = toScreen(v, gx, 0)
      ctx.moveTo(a, y0)
      ctx.lineTo(a, y1)
    }
    for (let gy = 0; gy <= H; gy += step) {
      const [, b] = toScreen(v, 0, gy)
      ctx.moveTo(x0, b)
      ctx.lineTo(x1, b)
    }
    ctx.stroke()
  }
  // regions
  if (!s.hidden.has('regions'))
    for (const r of doc.regions) {
      if (s.hidden.has(r.layer)) continue
      const sel = s.selection?.type === 'region' && s.selection.id === r.id
      const c = teamColor(doc, r.team) ?? REGION_COLORS[r.kind] ?? '#adb5bd'
      poly(ctx, v, r.polygon, true)
      ctx.fillStyle = sel ? `${c}33` : `${c}14`
      ctx.fill()
      ctx.setLineDash(r.kind === 'exclusion' ? [6, 4] : [])
      ctx.strokeStyle = sel ? '#fff' : `${c}cc`
      ctx.lineWidth = sel ? 2 : 1
      ctx.stroke()
      ctx.setLineDash([])
      if (sel) vertices(ctx, v, r.polygon, c)
    }
  // paths
  if (!s.hidden.has('paths'))
    for (const p of doc.paths) {
      if (s.hidden.has(p.layer)) continue
      const sel = s.selection?.type === 'path' && s.selection.id === p.id
      const c = teamColor(doc, p.team) ?? PATH_COLORS[p.kind] ?? '#ced4da'
      const line = p.smooth ? catmullRom(p.points, p.closed) : p.points
      poly(ctx, v, line, p.closed)
      ctx.lineJoin = 'round'
      ctx.lineCap = 'round'
      if (sel) {
        ctx.strokeStyle = 'rgba(255,255,255,0.35)'
        ctx.lineWidth = Math.max(3, p.width * v.scale)
        ctx.stroke()
      }
      ctx.strokeStyle = sel ? '#fff' : `${c}d9`
      ctx.lineWidth = sel ? 2 : 1.25
      ctx.setLineDash(p.kind === 'wall' || p.kind === 'fence' ? [] : [8, 5])
      ctx.stroke()
      ctx.setLineDash([])
      if (sel) vertices(ctx, v, p.points, c)
      if (sel && isRiver(p.kind)) riverMarks(ctx, v, p, line)
    }
  // tunnels, islands, bridges: outlines over the server's render
  const isSel = (type: ShapeType, id: string) => s.selection?.type === type && s.selection.id === id
  for (const t of doc.tunnels ?? []) {
    if (s.hidden.has(t.layer)) continue
    const sel = isSel('tunnel', t.id)
    poly(ctx, v, t.smooth ? catmullRom(t.points) : t.points, false)
    ctx.lineCap = 'butt'
    if (sel) {
      ctx.strokeStyle = 'rgba(255,255,255,0.3)'
      ctx.lineWidth = Math.max(3, t.width * v.scale)
      ctx.stroke()
    }
    ctx.setLineDash([4, 6])
    ctx.strokeStyle = sel ? '#fff' : '#e8c48acc'
    ctx.lineWidth = sel ? 2 : 1.25
    ctx.stroke()
    ctx.setLineDash([])
    if (sel) vertices(ctx, v, t.points, '#e8c48a')
  }
  for (const i of doc.islands ?? []) {
    if (s.hidden.has(i.layer)) continue
    const sel = isSel('island', i.id)
    const c = teamColor(doc, i.team) ?? '#a5d8ff'
    poly(ctx, v, islandOutline(i), true)
    if (s.stale) {
      ctx.fillStyle = `${c}55`
      ctx.fill()
    }
    ctx.strokeStyle = sel ? '#fff' : `${c}cc`
    ctx.lineWidth = sel ? 2 : 1.25
    ctx.stroke()
    if (sel) vertices(ctx, v, i.polygon, c)
  }
  for (const b of doc.bridges ?? []) {
    if (s.hidden.has(b.layer)) continue
    const sel = isSel('bridge', b.id)
    poly(ctx, v, b.points, false)
    if (s.stale || sel) {
      ctx.strokeStyle = sel ? 'rgba(255,255,255,0.35)' : '#8a6340aa'
      ctx.lineWidth = Math.max(3, b.width * v.scale)
      ctx.stroke()
    }
    if (sel) vertices(ctx, v, b.points, '#c08457')
  }
  if (s.zones)
    (doc.zones ?? []).forEach((z, i, all) => {
      const [zx, zy] = toScreen(v, z.x, z.y)
      ctx.beginPath()
      ctx.arc(zx, zy, z.radius * v.scale, 0, Math.PI * 2)
      ctx.strokeStyle = i === all.length - 1 ? '#fff' : '#74c0fc'
      ctx.lineWidth = 2
      ctx.stroke()
      ctx.font = '11px ui-sans-serif, system-ui'
      ctx.textAlign = 'center'
      ctx.fillStyle = '#fff'
      ctx.fillText(String(i + 1), zx, zy - z.radius * v.scale + 14)
    })
  // objects
  if (!s.hidden.has('objects'))
    for (const o of doc.objects) {
      if (s.hidden.has(o.layer)) continue
      const k = s.kinds.get(o.kind)
      const r = Math.max(5, objectRadius(o, s.kinds) * v.scale)
      const [sx, sy] = toScreen(v, o.x, o.y)
      const sel = (s.selection?.type === 'object' && s.selection.id === o.id) || s.extraSelection.includes(o.id)
      const tc = teamColor(doc, o.team)
      const color = doc.look.colors[o.kind] ?? tc ?? k?.color ?? '#adb5bd'
      const res = o.asset ? s.refs.get(o.asset) : undefined
      ctx.save()
      ctx.shadowColor = 'rgba(0,0,0,0.6)'
      ctx.shadowBlur = 6
      if (res?.img && res.img.complete && res.img.naturalWidth && res.ref.top_url) {
        // seen from above, at its real size and turned like the object
        const half = Math.max(5, (res.ref.top_radius ?? 1) * o.scale * v.scale)
        ctx.translate(sx, sy)
        ctx.rotate((o.rotation * Math.PI) / 180)
        ctx.drawImage(res.img, -half, -half, half * 2, half * 2)
      } else if (res?.img && res.img.complete && res.img.naturalWidth) {
        ctx.beginPath()
        ctx.arc(sx, sy, r, 0, Math.PI * 2)
        ctx.fillStyle = 'rgba(0,0,0,0.35)'
        ctx.fill()
        ctx.clip()
        const iw = res.img.naturalWidth
        const ih = res.img.naturalHeight
        const k2 = (2 * r) / Math.max(iw, ih)
        ctx.drawImage(res.img, sx - (iw * k2) / 2, sy - (ih * k2) / 2, iw * k2, ih * k2)
      } else {
        kindGlyph(ctx, k?.shape ?? 'sphere', sx, sy, r)
        ctx.fillStyle = `${color}e6`
        ctx.fill()
      }
      ctx.restore()
      kindGlyph(ctx, res?.img ? 'sphere' : k?.shape ?? 'sphere', sx, sy, r)
      ctx.strokeStyle = sel ? '#fff' : tc ?? 'rgba(0,0,0,0.7)'
      ctx.lineWidth = sel ? 3 : tc ? 2 : 1
      ctx.stroke()
      const to = o.kind === 'jump_pad' || o.kind === 'portal' ? objectTarget(o) : null
      if (to) drawJump(ctx, v, [o.x, o.y], to, r, sel ? '#fff' : color)
      // facing
      const [hx, hy] = heading(o.rotation)
      ctx.beginPath()
      ctx.moveTo(sx, sy)
      ctx.lineTo(sx + hx * r * 1.25, sy + hy * r * 1.25)
      ctx.strokeStyle = sel ? '#fff' : 'rgba(255,255,255,0.6)'
      ctx.lineWidth = 1.5
      ctx.stroke()
      if (s.labels || sel) {
        const label = o.name || k?.title || o.kind
        ctx.font = '11px ui-sans-serif, system-ui'
        ctx.textAlign = 'center'
        ctx.lineWidth = 3
        ctx.strokeStyle = 'rgba(0,0,0,0.75)'
        ctx.strokeText(label, sx, sy - r - 5)
        ctx.fillStyle = '#fff'
        ctx.fillText(label, sx, sy - r - 5)
      }
    }
  // draft (path/region being drawn)
  if (s.draft && s.draft.length) {
    const pts = s.cursor ? [...s.draft, s.cursor] : s.draft
    poly(ctx, v, pts, s.draftClosed)
    if (s.draftWidth > 0) {
      ctx.strokeStyle = 'rgba(255,212,59,0.35)'
      ctx.lineWidth = Math.max(3, s.draftWidth * v.scale)
      ctx.stroke()
    }
    ctx.strokeStyle = '#ffd43b'
    ctx.lineWidth = 2
    ctx.setLineDash([6, 4])
    ctx.stroke()
    ctx.setLineDash([])
    vertices(ctx, v, s.draft, '#ffd43b')
  }
  if (s.circle) {
    const [sx, sy] = toScreen(v, s.circle.at[0], s.circle.at[1])
    ctx.beginPath()
    ctx.arc(sx, sy, s.circle.radius * v.scale, 0, Math.PI * 2)
    ctx.fillStyle = 'rgba(165,216,255,0.25)'
    ctx.fill()
    ctx.strokeStyle = '#ffd43b'
    ctx.lineWidth = 2
    ctx.stroke()
  }
  // brush
  if (s.brush && s.cursor) {
    const [sx, sy] = toScreen(v, s.cursor[0], s.cursor[1])
    ctx.beginPath()
    ctx.arc(sx, sy, s.brush * v.scale, 0, Math.PI * 2)
    ctx.strokeStyle = 'rgba(255,255,255,0.85)'
    ctx.lineWidth = 1.5
    ctx.stroke()
  }
  // frame, and the edge of a map that is not a rectangle
  ctx.strokeStyle = s.shape ? 'rgba(255,255,255,0.12)' : 'rgba(255,255,255,0.25)'
  ctx.lineWidth = 1
  ctx.strokeRect(x0, y0, x1 - x0, y1 - y0)
  if (s.shape) {
    trace(ctx, v, s.shape.lines)
    ctx.strokeStyle = s.shape.points ? '#ffd43b' : 'rgba(255,255,255,0.55)'
    ctx.lineWidth = s.shape.points ? 2 : 1.25
    ctx.stroke()
    s.shape.points?.forEach((pts, i) => {
      // many points hide the line they are on: those of the chosen line, or of short ones
      if (i === s.shape!.chosen) vertices(ctx, v, pts, '#e8590c')
      else if (pts.length <= 60) vertices(ctx, v, pts, '#ffd43b')
    })
  }
}
