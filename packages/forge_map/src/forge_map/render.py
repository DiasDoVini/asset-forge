"""Top-down render of a built map: textured materials, relief shading, water, path edges, scatter and objects
(placeholder icons or the asset's own picture), glows, labels and optional overlays."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy import ndimage

from . import water
from .build import Built
from .doc import MapObject
from .geometry import path_points, resample, smoothstep
from .kinds import kind
from .materials import hex_rgb
from .tiles import layer_coverage, terrain_color
from .terrain import hillshade
from .volumes import IslandSurface, TunnelProfile

SS = 2  # supersampling of the vector overlay (anti-aliasing)


@dataclass
class RenderOptions:
    size: int = 1536               # longest side in pixels
    objects: bool = True
    scatter: bool = True
    labels: bool = False
    regions: bool = False          # region outlines (editor overlay)
    grid: float = 0.0              # grid spacing in meters (0 = none)
    zones: bool = False            # circles of the shrinking safe area (battle royale)
    lighting: bool = True          # look tint/ambient/glows
    assets: bool = True            # draw asset pictures instead of icons when available


def _font(px: int) -> ImageFont.ImageFont:
    for name in ("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf", "segoeuib.ttf"):
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=px)
    except TypeError:
        return ImageFont.load_default()


def _rgba(c: str | None, a: int = 255, default=(160, 160, 160)) -> tuple[int, int, int, int]:
    r, g, b = (int(v) for v in hex_rgb(c, default))
    return (r, g, b, a)


def _lerp_rgb(c1: tuple, c2: tuple, t: float) -> tuple:
    return tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(len(c1)))


def terrain_image(b: Built, width: int, height: int, lighting: bool = True) -> np.ndarray:
    """Float RGB (H, W, 3) 0..255 of materials, relief and water."""
    doc = b.doc
    W, H = doc.size
    ppm_x, ppm_y = width / W, height / H
    out = np.zeros((height, width, 3), np.float32)
    xs = (np.arange(width) + 0.5) / ppm_x
    ys = (np.arange(height) + 0.5) / ppm_y
    if doc.materials:
        for i, m in enumerate(doc.materials):
            wi = resample(b.weights[i], height, width)
            if float(wi.max()) < 1e-3:
                continue
            tex = np.asarray(b.texture(m.id), np.float32)
            th, tw = tex.shape[:2]
            tx = ((xs / m.tiling) * tw).astype(np.int64) % tw
            ty = ((ys / m.tiling) * th).astype(np.int64) % th
            out += tex[ty[:, None], tx[None, :]] * wi[..., None]
    else:
        out[:] = (90, 110, 80)
    out = _flat_tiles(b, out, xs, ys)
    hm = resample(b.heights, height, width)
    look = doc.look
    hs = hillshade(hm, W / width, H / height, doc.terrain.height_scale, look.sun_azimuth, look.sun_altitude,
                   exaggeration=1.5)
    flat = math.sin(math.radians(look.sun_altitude))
    shade = np.clip(1 + (hs / max(flat, 1e-3) - 1) * look.relief, 0.45, 1.45)
    cav = ndimage.gaussian_filter(hm, sigma=max(1.0, 3 * ppm_x)) - hm
    shade *= np.clip(1 - cav * doc.terrain.height_scale * 0.25, 0.7, 1.05)
    out *= shade[..., None]
    # path edges: a soft dark rim (curbs, worn borders)
    for p in doc.paths:
        if len(p.points) < 2:
            continue
        d = resample(b.grid.path_distance(p), height, width)
        half = p.width / 2
        if p.kind in ("lane", "road", "trail"):
            rim = smoothstep(half - 0.9, half - 0.2, d) * smoothstep(half + 1.2, half, d)
            out *= (1 - rim * 0.28)[..., None]
    out = _water(b, out, hm, xs, ys)
    if lighting:
        out *= (hex_rgb(look.tint) / 255.0)[None, None, :] * look.ambient
        if look.vignette > 0:
            vy = np.linspace(-1, 1, height)[:, None]
            vx = np.linspace(-1, 1, width)[None, :]
            v = 1 - look.vignette * smoothstep(0.55, 1.45, np.sqrt(vx * vx + vy * vy))
            out *= v[..., None]
    return out


def _water(b: Built, out: np.ndarray, hm: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """The sea, lakes and rivers over the ground, darker where they are deep, with foam at the shore and the falls."""
    doc, w = b.doc, b.grid.water
    height, width = hm.shape
    wm = resample(b.water, height, width)
    if float(wm.max()) <= 0.01:
        return out
    scale = doc.terrain.height_scale
    sea = (doc.terrain.water_level or 0) * scale
    dry = np.isnan(w.surface)
    # past the shore the level of the nearest water holds, so the edge stays clean when it is scaled up
    level = np.full(b.grid.shape, sea, np.float32)
    if not dry.all():
        i, j = ndimage.distance_transform_edt(dry, return_distances=False, return_indices=True)
        near = w.surface[i, j]
        level = np.where((b.water > 0) & (w.cover > 0), np.maximum(near, sea if doc.terrain.water_level is not None else near), sea)
    depth = np.clip((resample(level, height, width) - hm * scale) / 3, 0, 1)
    mats = water.looks(doc)

    def tex(mid: str) -> np.ndarray:
        m = mats[mid]
        im = np.asarray(b.water_texture(mid), np.float32)
        ty, tx = (((c / m.tiling) * n).astype(np.int64) % n for c, n in ((ys, im.shape[0]), (xs, im.shape[1])))
        return im[ty[:, None], tx[None, :]]

    rgb = tex(water.WATER_ID)
    alpha = np.full((height, width), 0.92, np.float32)
    for item, area in [*((r.path, w.edge[r.path.id] <= b.grid.cell) for r in w.rivers.values()),
                       *((k.region, k.mask) for k in w.lakes.values())]:
        a = np.clip(resample(area.astype(np.float32), height, width) * 2, 0, 1)[..., None]
        if item.water_material in mats:
            rgb = rgb * (1 - a) + tex(item.water_material) * a
        alpha = alpha * (1 - a[..., 0]) + min(1.0, item.water_opacity + 0.12) * a[..., 0]
    rgb = rgb * (1.08 - 0.5 * depth[..., None])
    a = np.clip(wm, 0, 1) * alpha * (0.75 + 0.25 * depth)
    foam = smoothstep(0.15, 0.45, wm) * smoothstep(0.85, 0.5, wm)
    out = out * (1 - a[..., None]) + rgb * a[..., None] + foam[..., None] * 40
    X, Y = np.meshgrid(xs, ys)
    for f in w.falls:
        reach = b.grid.cell * 0.9 + 0.3 * math.sqrt(f.height) + 1.2
        along, across = (X - f.x) * f.dx + (Y - f.y) * f.dy, np.abs((Y - f.y) * f.dx - (X - f.x) * f.dy)
        m = smoothstep(-0.4, 0.2, along) * smoothstep(reach, reach * 0.4, along) * smoothstep(f.width / 2 + 0.4, f.width / 2 - 0.2, across)
        out = out * (1 - m[..., None] * 0.85) + np.array([235, 244, 250], np.float32) * (m[..., None] * 0.85)
    return out


def _flat_tiles(b: Built, out: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Tile terrains without a material are painted in their flat color (terrains with a material are already in the
    material weights), below paths: path surfaces cover them."""
    doc = b.doc
    layer = doc.tiles
    if layer is None:
        return out
    flat = [t for t in layer.terrains if doc.material(t.material) is None]
    if not flat:
        return out
    cov = {tid: a for tid, a in layer_coverage(layer, xs, ys).items() if any(t.id == tid for t in flat)}
    if not cov:
        return out
    height, width = out.shape[:2]
    keep = np.ones((height, width), np.float32)
    for p in doc.paths:
        if p.kind not in ("wall", "fence") and len(p.points) >= 2:
            d = resample(b.grid.path_distance(p), height, width)
            half = p.width / 2
            keep *= 1 - smoothstep(half + 0.6, half - 0.6, d)
    for tid, a in cov.items():
        t = layer.terrain(tid)
        a = (a * keep)[..., None]
        out = out * (1 - a) + terrain_color(doc, t)[None, None, :] * a
    return out


class _Overlay:
    """Vector layer drawn at SS× and downsampled; glows go to a separate additive layer."""

    def __init__(self, b: Built, width: int, height: int):
        self.b = b
        self.w, self.h = width, height
        self.ppm = width / b.doc.size[0] * SS
        self.img = Image.new("RGBA", (width * SS, height * SS), (0, 0, 0, 0))
        self.shadow = Image.new("L", (width * SS, height * SS), 0)
        self.glow = Image.new("RGB", (width, height), (0, 0, 0))
        self.d = ImageDraw.Draw(self.img)
        self.ds = ImageDraw.Draw(self.shadow)
        self.dg = ImageDraw.Draw(self.glow)
        self._pics: dict[tuple[str, int], Image.Image | None] = {}

    def p(self, x: float, y: float) -> tuple[float, float]:
        return x * self.ppm, y * self.ppm

    def r(self, meters: float) -> float:
        return max(1.0, meters * self.ppm)

    # ---- primitives
    def circle(self, x, y, rad, fill, outline=None, width=1):
        cx, cy = self.p(x, y)
        r = self.r(rad)
        self.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill, outline=outline, width=max(1, int(width * SS)))

    def cast(self, x, y, rad, height=1.0, alpha=120):
        sx, sy = self.p(x + height * 0.35, y + height * 0.35)
        r = self.r(rad)
        self.ds.ellipse((sx - r, sy - r * 0.9, sx + r, sy + r * 0.9), fill=alpha)

    def poly(self, x, y, rad, n, rot, fill, outline=None, width=1, jitter=None):
        cx, cy = self.p(x, y)
        r = self.r(rad)
        pts = []
        for i in range(n):
            a = math.radians(rot) + i * 2 * math.pi / n
            rr = r * (jitter[i] if jitter is not None else 1)
            pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
        self.d.polygon(pts, fill=fill, outline=outline, width=max(1, int(width * SS)))

    def light(self, x, y, rad, color, strength=1.0):
        cx, cy = x * self.ppm / SS, y * self.ppm / SS
        r = max(2.0, rad * self.ppm / SS)
        steps = 10
        for i in range(steps, 0, -1):
            t = i / steps
            k = (1 - t) ** 2 * 0.14 * strength
            c = tuple(int(min(255, v * k)) for v in color[:3])
            rr = r * t
            self.dg.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=tuple(int(a + b) for a, b in zip(c, (0, 0, 0))))
        # brighter core
        self.dg.ellipse((cx - r * 0.25, cy - r * 0.25, cx + r * 0.25, cy + r * 0.25),
                        fill=tuple(int(min(255, v * 0.35 * strength)) for v in color[:3]))

    def picture(self, ref: str, x: float, y: float, rad: float, rot: float, scale: float = 1.0) -> bool:
        a = self.b.resolver.resolve(ref)
        src = (a.top or a.preview or a.image) if a else None
        if src is None:
            return False
        if a.top:                               # a picture from above has its real size
            rad = a.top_radius * scale
        size = max(4, int(self.r(rad) * 2))
        key = (ref, size)
        if key not in self._pics:
            try:
                im = Image.open(src).convert("RGBA")
                im.thumbnail((size, size), Image.LANCZOS)
                self._pics[key] = im
            except OSError:
                self._pics[key] = None
        im = self._pics[key]
        if im is None:
            return False
        if a and (a.top or not a.is_3d) and rot:
            im = im.rotate(-rot, expand=True, resample=Image.BICUBIC)
        cx, cy = self.p(x, y)
        self.img.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))
        return True


def _draw_instance(o: _Overlay, it, rng: np.random.Generator) -> None:
    k = kind(it.kind)
    x, y, r = it.x, it.y, it.radius
    if it.asset and o.picture(it.asset, x, y, r, it.rotation, it.scale):
        o.cast(x, y, r * 0.8, k.height * it.scale * 0.3)
        return
    icon = k.icon
    base = _rgba(o.b.doc.look.colors.get(it.kind) or k.color)
    if icon == "tree":
        o.cast(x, y, r, k.height * it.scale * 0.35, 110)
        if it.kind == "dead_tree":
            cx, cy = o.p(x, y)
            rr = o.r(r)
            for i in range(7):
                a = math.radians(it.rotation + i * 51 + rng.uniform(-12, 12))
                ln = rr * rng.uniform(0.6, 1.05)
                o.d.line((cx, cy, cx + ln * math.cos(a), cy + ln * math.sin(a)), fill=(52, 42, 36, 255),
                         width=max(1, int(rr * 0.13)))
            o.circle(x, y, r * 0.22, (70, 56, 46, 255))
            return
        dark = _lerp_rgb(base, (0, 0, 0, 255), 0.35)
        o.circle(x, y, r, dark)
        o.circle(x - r * 0.12, y - r * 0.12, r * 0.8, base)
        hi = _lerp_rgb(base, (255, 255, 230, 255), 0.22)
        o.circle(x - r * 0.3, y - r * 0.3, r * 0.42, hi)
    elif icon == "bush":
        o.cast(x, y, r, 0.6, 80)
        for dx, dy, s in ((-0.35, 0.1, 0.65), (0.35, 0.05, 0.6), (0.0, -0.3, 0.7)):
            o.circle(x + dx * r, y + dy * r, r * s, _lerp_rgb(base, (0, 0, 0, 255), 0.25))
            o.circle(x + dx * r - r * 0.08, y + dy * r - r * 0.08, r * s * 0.7, base)
    elif icon == "rock":
        o.cast(x, y, r, 0.8, 100)
        jit = rng.uniform(0.75, 1.1, 7)
        o.poly(x, y, r, 7, it.rotation, _lerp_rgb(base, (0, 0, 0, 255), 0.25), jitter=jit)
        o.poly(x - r * 0.12, y - r * 0.12, r * 0.75, 7, it.rotation, base, jitter=jit)
    elif icon == "grave":
        o.cast(x, y, r, 1.2, 110)
        cx, cy = o.p(x, y)
        hw, hh = o.r(r * 0.55), o.r(r)
        a = math.radians(it.rotation)
        pts = [(cx + px * math.cos(a) - py * math.sin(a), cy + px * math.sin(a) + py * math.cos(a))
               for px, py in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
        o.d.polygon(pts, fill=base, outline=(40, 38, 36, 255), width=max(1, SS))
    elif icon in ("lamp", "brazier"):
        o.circle(x, y, max(r, 0.35), (30, 28, 26, 255))
        col = (255, 196, 110) if icon == "lamp" else (255, 120, 40)
        o.light(x, y, 7.5 if icon == "lamp" else 6.0, col)
        o.circle(x, y, max(r * 0.5, 0.2), _rgba("#ffe7a8"))
    elif icon == "fence":
        cx, cy = o.p(x, y)
        ln = o.r(r * 1.6)
        a = math.radians(it.rotation)
        o.d.line((cx - ln * math.cos(a), cy - ln * math.sin(a), cx + ln * math.cos(a), cy + ln * math.sin(a)),
                 fill=(28, 28, 32, 255), width=max(2, int(o.r(0.18))))
        if it.kind in ("checkpoint", "climb_wall"):         # it matters to the game: bright, over the dark line
            wide = o.r(0.8 if it.kind == "checkpoint" else 0.6)
            ln = o.r(r)
            o.d.line((cx - ln * math.cos(a), cy - ln * math.sin(a), cx + ln * math.cos(a), cy + ln * math.sin(a)),
                     fill=_rgba(kind(it.kind).color), width=max(4, int(wide)))
    elif icon == "statue":
        o.cast(x, y, r, 2.5, 110)
        o.poly(x, y, r, 4, it.rotation + 45, _lerp_rgb(base, (0, 0, 0, 255), 0.3))
        o.circle(x, y, r * 0.55, base)
    elif icon == "crate":
        o.cast(x, y, r, 0.8, 90)
        o.poly(x, y, r, 4, it.rotation + 45, base, outline=(60, 40, 20, 255))
    elif icon == "ruin":
        o.cast(x, y, r, 2.0, 100)
        o.poly(x, y, r, 4, it.rotation + 45, None, outline=base, width=max(2, int(o.r(0.5)) // SS + 1))
        o.poly(x + r * 0.2, y - r * 0.1, r * 0.35, 5, it.rotation, base)
    else:  # flowers, dots, props
        o.circle(x, y, max(r * 0.5, 0.25), base)


def _team_rgba(b: Built, obj: MapObject, default: str) -> tuple[int, int, int, int]:
    t = b.doc.team(obj.team)
    return _rgba(t.color if t else default)


def _draw_object(o: _Overlay, b: Built, obj: MapObject, labels: bool, font, use_assets: bool) -> None:
    k = kind(obj.kind)
    r = (obj.radius or k.radius) * obj.scale
    x, y = obj.x, obj.y
    team = _team_rgba(b, obj, k.color)
    dark = (24, 22, 28, 255)
    o.cast(x, y, r, k.height * obj.scale * 0.25, 130)
    drawn = bool(obj.asset) and use_assets and o.picture(obj.asset, x, y, r * 1.25, obj.rotation, obj.scale)
    icon = k.icon
    if drawn and use_assets and k.category in ("decor", "building", "vegetation", "rock", "light") and not obj.team:
        pass                                    # scenery needs no ring around its picture
    elif drawn:
        o.circle(x, y, r * 1.25, None, outline=team, width=max(1.0, r * 0.12 * o.ppm / SS))
    elif icon == "tower":
        o.circle(x, y, r, dark)
        o.circle(x, y, r * 0.86, team)
        o.poly(x, y, r * 0.66, 8, 22.5, (88, 86, 96, 255), outline=dark, width=1)
        o.poly(x, y, r * 0.34, 4, 45, (200, 198, 210, 255))
        o.light(x, y, r * 2.2, team, 0.6)
    elif icon == "inhibitor":
        o.poly(x, y, r * 1.1, 4, 45, dark)
        o.poly(x, y, r * 0.9, 4, 45, team)
        o.poly(x, y, r * 0.45, 4, 45, (240, 236, 255, 255))
        o.light(x, y, r * 2.5, team, 0.8)
    elif icon == "core":
        o.poly(x, y, r * 1.05, 6, 0, dark)
        o.poly(x, y, r * 0.92, 6, 0, team)
        o.poly(x, y, r * 0.62, 6, 30, (60, 58, 70, 255))
        o.poly(x, y, r * 0.36, 4, 45, (255, 250, 255, 255))
        o.light(x, y, r * 3.0, team, 1.2)
    elif icon == "spawn":
        o.circle(x, y, r, (70, 68, 78, 230), outline=team, width=max(2.0, r * 0.1 * o.ppm / SS))
        o.circle(x, y, r * 0.62, None, outline=team, width=max(1.0, r * 0.04 * o.ppm / SS))
        o.light(x, y, r * 1.6, team, 0.7)
    elif icon == "camp":
        col = team if obj.team else _rgba(k.color)
        o.circle(x, y, r, (40, 34, 30, 120), outline=_lerp_rgb(col, (0, 0, 0, 255), 0.2), width=1.5)
        n = max(1, int(obj.props.get("monsters", 3)))
        for i in range(n):
            a = math.radians(obj.rotation + i * 360 / n)
            mr = r * (0.42 if n > 1 else 0.6)
            o.circle(x + math.cos(a) * r * 0.45 * (n > 1), y + math.sin(a) * r * 0.45 * (n > 1), mr * 0.55, col,
                     outline=dark, width=1)
    elif icon == "objective":
        col = _rgba(obj.props.get("color") or k.color)
        o.circle(x, y, r, (24, 20, 30, 170), outline=col, width=max(2.0, r * 0.08 * o.ppm / SS))
        o.poly(x, y, r * 0.55, 5, -90, col, outline=dark, width=1)
        o.light(x, y, r * 1.8, col, 1.0)
    elif icon == "artifact":
        col = _rgba(obj.props.get("color") or k.color)
        o.poly(x, y, r, 5, -90, dark)
        o.poly(x, y, r * 0.75, 5, -90, col)
        o.light(x, y, r * 3.5, col, 0.9)
    elif icon == "jump_pad":
        o.circle(x, y, r, dark, outline=team, width=max(2.0, r * 0.12 * o.ppm / SS))
        to = obj.target
        a = math.atan2(to[1] - y, to[0] - x) if to else math.radians(obj.rotation - 90)
        for back in (0.35, -0.2):  # two chevrons pointing where it throws
            tip = (x + math.cos(a) * r * (0.6 - back), y + math.sin(a) * r * (0.6 - back))
            wings = [(tip[0] + math.cos(a + s) * r * 0.55, tip[1] + math.sin(a + s) * r * 0.55) for s in (2.35, -2.35)]
            o.d.line([o.p(*wings[0]), o.p(*tip), o.p(*wings[1])], fill=team, width=max(SS, int(o.r(r * 0.16))), joint="curve")
        o.light(x, y, r * 1.8, team, 0.7)
    elif icon == "portal":
        o.circle(x, y, r, dark)
        o.circle(x, y, r * 0.9, None, outline=team, width=max(2.0, r * 0.2 * o.ppm / SS))
        o.circle(x, y, r * 0.5, _lerp_rgb(team, (255, 255, 255, 255), 0.35))
        o.circle(x, y, r * 0.28, _lerp_rgb(team, (255, 255, 255, 255), 0.75))
        o.light(x, y, r * 2.5, team, 1.0)
    elif icon == "heal":
        o.circle(x, y, r, dark, outline=team, width=max(1.5, r * 0.1 * o.ppm / SS))
        for w, h in ((0.2, 0.62), (0.62, 0.2)):
            o.d.rectangle((*o.p(x - r * w, y - r * h), *o.p(x + r * w, y + r * h)), fill=team)
        o.light(x, y, r * 2.2, team, 0.8)
    elif icon in ("building", "ruin"):
        o.poly(x, y, r, 4, obj.rotation + 45, _lerp_rgb(_rgba(k.color), (0, 0, 0, 255), 0.2), outline=dark, width=1)
        o.poly(x, y, r * 0.7, 4, obj.rotation + 45, _rgba(k.color))
    else:
        _draw_instance(o, type("I", (), {"kind": obj.kind, "asset": None, "x": x, "y": y, "radius": r,
                                         "rotation": obj.rotation, "scale": obj.scale})(), np.random.default_rng(1))
    if labels and obj.name:
        cx, cy = o.p(x, y + r + 0.6)
        # keep the label inside the picture: shift it in from the edges, or put it above when it falls off the bottom
        x0, y0, x1, y1 = o.d.textbbox((cx, cy), obj.name, font=font, anchor="mt", stroke_width=SS * 2)
        iw, ih = o.img.size
        cx += max(0, -x0) - max(0, x1 - iw)
        if y1 > ih:
            cy = o.p(x, y - r - 0.6)[1] - (y1 - y0)
        o.d.text((cx, cy), obj.name, font=font, fill=(245, 242, 235, 255), anchor="mt", stroke_width=SS * 2,
                 stroke_fill=(15, 12, 18, 255))


def _draw_jump(o: _Overlay, b: Built, obj: MapObject) -> None:
    """Dashed arc from a jump pad to its target, with an arrow head and a landing ring."""
    to = obj.target
    k = kind(obj.kind)
    r = (obj.radius or k.radius) * obj.scale
    if to is None or math.dist((obj.x, obj.y), to) <= r:
        return
    a, c = np.array((obj.x, obj.y)), np.array(to)
    d = c - a
    # bends to one side of the jump, so a pair of pads that throw at each other shows two arcs
    mid = (a + c) / 2 + np.array((d[1], -d[0])) * 0.22
    t = np.linspace(0, 1, 200)[:, None]
    pts = a * (1 - t) ** 2 + mid * 2 * t * (1 - t) + c * t ** 2
    pts = pts[np.linalg.norm(pts - a, axis=1) >= r]
    col = _team_rgba(b, obj, b.doc.look.colors.get(obj.kind) or k.color)
    wide = max(2 * SS, int(o.r(0.35)))
    dash = max(wide * 3.0, o.r(1.2))
    px = pts * o.ppm
    run = np.r_[0, np.cumsum(np.linalg.norm(np.diff(px, axis=0), axis=1))]
    head = max(wide * 2.5, o.r(1.1))
    for width, fill in ((wide + 2 * SS, (15, 12, 18, 200)), (wide, col)):
        s = 0.0
        while s < run[-1] - head:
            e = min(s + dash, run[-1] - head)
            along = np.r_[s, run[(run > s) & (run < e)], e]
            o.d.line([(float(np.interp(q, run, px[:, 0])), float(np.interp(q, run, px[:, 1]))) for q in along],
                     fill=fill, width=width, joint="curve")
            s += dash * 1.7
    u = (px[-1] - px[-2]) / max(1e-6, float(np.linalg.norm(px[-1] - px[-2])))
    n = np.array((-u[1], u[0]))
    tri = [px[-1], px[-1] - u * head + n * head * 0.6, px[-1] - u * head - n * head * 0.6]
    o.d.polygon([tuple(map(float, q)) for q in tri], fill=col, outline=(15, 12, 18, 255), width=SS)
    o.circle(*to, r * 0.6, None, outline=col, width=max(1.5, r * 0.08 * o.ppm / SS))


def _part_texture(b: Built, material: str | None, color: str, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """RGB of a material (or a flat color) at map positions."""
    m = b.doc.material(material)
    if m is None:
        return np.broadcast_to(hex_rgb(color).astype(np.float32), (*x.shape, 3)).copy()
    tex = np.asarray(b.texture(m.id), np.float32)
    th, tw = tex.shape[:2]
    return tex[(y / m.tiling * th).astype(np.int64) % th, (x / m.tiling * tw).astype(np.int64) % tw]


def _draw_island(o: _Overlay, b: Built, s: IslandSurface, lighting: bool) -> None:
    """The top seen from above, with a strip of its rock side toward the bottom right and a soft shadow on the ground."""
    look, i = b.doc.look, s.island
    above = max(1.0, s.altitude - b.height_at(*s.ring.mean(0)))
    drop = min(above * 0.35, max(b.doc.size) * 0.05)
    o.ds.polygon([o.p(x + drop, y + drop) for x, y in s.ring], fill=150)
    lip = min(i.thickness * 0.18, float(s.edge.max()) * 0.35)
    lo, hi = s.ring.min(0), s.ring.max(0) + lip
    x0, y0 = (max(0, int(v * o.ppm)) for v in lo)
    x1, y1 = min(o.img.width, int(hi[0] * o.ppm) + 2), min(o.img.height, int(hi[1] * o.ppm) + 2)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    X, Y = np.meshgrid((np.arange(x0, x1) + 0.5) / o.ppm, (np.arange(y0, y1) + 0.5) / o.ppm)

    def mask(shift: float) -> np.ndarray:
        im = Image.new("L", (x1 - x0, y1 - y0), 0)
        ImageDraw.Draw(im).polygon([((x + shift) * o.ppm - x0, (y + shift) * o.ppm - y0) for x, y in s.ring], fill=255)
        return np.asarray(im) > 0

    top = mask(0)
    side = np.zeros_like(top)
    for k in np.linspace(0, lip, max(2, min(12, int(lip * o.ppm / 3)))):
        side |= mask(float(k))
    parts = {v.id: v for v in b.volume_meshes()}[i.id].parts
    shade = hillshade(s.top, s.cell, s.cell, 1.0, look.sun_azimuth, look.sun_altitude, exaggeration=1.5)
    sh = s.sample(shade, X.ravel(), Y.ravel()).reshape(X.shape) / max(math.sin(math.radians(look.sun_altitude)), 1e-3)
    sh = np.clip(1 + (sh - 1) * look.relief, 0.5, 1.4)
    edge = s.sample(s.edge, X.ravel(), Y.ravel()).reshape(X.shape)
    sh = sh * (0.72 + 0.28 * smoothstep(0, 1.2, edge))
    rgb = np.where(top[..., None], _part_texture(b, parts[0].material, parts[0].color, X, Y) * sh[..., None],
                   _part_texture(b, parts[1].material, parts[1].color, X, Y) * 0.55)
    if lighting:
        rgb = rgb * (hex_rgb(look.tint) / 255.0) * look.ambient
    alpha = ((top | side) * 255).astype(np.uint8)
    o.img.alpha_composite(Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha]), "RGBA"), (x0, y0))


def _draw_bridge(o: _Overlay, b: Built, deck) -> None:
    p = deck.line[:, :2]
    u = (p[-1] - p[0]) / max(float(np.linalg.norm(p[-1] - p[0])), 1e-6)
    line = [o.p(*q) for q in p]
    w = deck.bridge.width
    mat = b.doc.material(deck.bridge.material)
    wood = _rgba((mat.color if mat else None) or "#8a6340")
    o.ds.line([o.p(x + 0.8, y + 0.8) for x, y in p], fill=120, width=max(2, int(o.r(w))))
    o.d.line(line, fill=(40, 28, 18, 255), width=max(3, int(o.r(w))), joint="curve")
    o.d.line(line, fill=wood, width=max(2, int(o.r(w * 0.86))), joint="curve")
    n = np.array((-u[1], u[0])) * w * 0.43
    length = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
    run = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    for t in np.arange(0.5, length, max(0.6, w * 0.2)):       # planks
        q = np.array((np.interp(t, run, p[:, 0]), np.interp(t, run, p[:, 1])))
        o.d.line([o.p(*(q - n)), o.p(*(q + n))], fill=_lerp_rgb(wood, (0, 0, 0, 255), 0.4), width=max(1, SS // 2))


def _draw_tunnel(o: _Overlay, p: TunnelProfile) -> None:
    """The stretch under the ground as two dashed lines, and a dark arch at each mouth."""
    if p.roof is None:
        return
    half = p.tunnel.width / 2
    s = np.arange(p.roof[0], p.roof[1], 0.5)
    q = p.at(s)[:, :2]
    if len(q) < 2:
        return
    d = np.gradient(q, axis=0)
    n = np.stack([-d[:, 1], d[:, 0]], 1) / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)
    wide = max(SS, int(o.r(0.25)))
    for sg in (-1, 1):
        side = q + n * half * sg
        for i in range(0, len(side) - 1, 6):
            seg = [o.p(*v) for v in side[i:i + 4]]
            if len(seg) > 1:
                o.d.line(seg, fill=(20, 16, 14, 150), width=wide + SS)
                o.d.line(seg, fill=(236, 226, 200, 210), width=wide)
    for i, away in ((0, 1), (-1, -1)):
        a, b_ = q[i] + n[i] * half, q[i] - n[i] * half
        into = d[i] / max(np.linalg.norm(d[i]), 1e-9) * away * min(half, 1.6)
        o.d.polygon([o.p(*v) for v in (a, b_, b_ + into, a + into)], fill=(12, 10, 12, 235))
        o.d.line([o.p(*a), o.p(*b_)], fill=(120, 116, 110, 255), width=max(SS, int(o.r(0.5))))


def _draw_zones(o: _Overlay, b: Built) -> None:
    for i, z in enumerate(b.doc.zones):
        last = i == len(b.doc.zones) - 1
        o.circle(z.x, z.y, z.radius, None, outline=(255, 255, 255, 235) if last else (120, 200, 255, 220),
                 width=max(1.5, o.h / 700))


def _off_ground(o: _Overlay, b: Built, size: tuple[int, int], visible: set[str]) -> np.ndarray:
    """0..255 coverage of the floating islands and bridges."""
    im = Image.new("L", o.img.size, 0)
    d = ImageDraw.Draw(im)
    if "islands" in visible:
        for s in b.volumes.islands.values():
            d.polygon([o.p(*q) for q in s.ring], fill=255)
        for deck in b.volumes.bridges.values():
            d.line([o.p(*q[:2]) for q in deck.line], fill=255, width=max(2, int(o.r(deck.bridge.width))))
    return np.asarray(im.resize(size, Image.LANCZOS), np.float32)


def render(b: Built, opts: RenderOptions | None = None) -> Image.Image:
    opts = opts or RenderOptions()
    doc = b.doc
    W, H = doc.size
    scale = opts.size / max(W, H)
    width, height = max(8, round(W * scale)), max(8, round(H * scale))
    base = terrain_image(b, width, height, opts.lighting)
    o = _Overlay(b, width, height)
    visible = {layer.id for layer in doc.layers if layer.visible}
    # walls and fences drawn as paths
    for p in doc.paths:
        if p.kind == "wall" and p.height > 0:
            continue  # part of the terrain: its material and the light show it
        if p.kind in ("wall", "fence") and p.layer in visible and len(p.points) >= 2:
            pts = [o.p(*q) for q in path_points(p)]
            col = (58, 54, 52, 255) if p.kind == "wall" else (26, 26, 30, 255)
            o.d.line(pts, fill=col, width=max(2, int(o.r(p.width if p.kind == "wall" else 0.25))), joint="curve")
            if p.kind == "wall":
                o.ds.line([(x + o.r(0.6), y + o.r(0.6)) for x, y in pts], fill=120, width=max(2, int(o.r(p.width))))
    if opts.scatter and "scatter" in visible:
        rng = np.random.default_rng(doc.seed)
        for it in b.instances:
            if not it.on:
                _draw_instance(o, it, rng)
    font = _font(max(10, int(height / 70)) * SS)
    if opts.objects:
        order = sorted((ob for ob in doc.objects if ob.layer in visible or ob.layer not in {la.id for la in doc.layers}),
                       key=lambda ob: kind(ob.kind).radius)
        for ob in order:
            if not ob.on:
                _draw_object(o, b, ob, opts.labels, font, opts.assets)
    v = b.volumes
    if "tunnels" in visible:
        for p in v.tunnels.values():
            _draw_tunnel(o, p)
    if "islands" in visible:
        # from the lowest up; what stands on an island goes over it
        for s in sorted(v.islands.values(), key=lambda s: s.altitude):
            _draw_island(o, b, s, opts.lighting)
            if opts.scatter and "scatter" in visible:
                rng = np.random.default_rng(doc.seed + 1)
                for it in b.instances:
                    if it.on == s.island.id:
                        _draw_instance(o, it, rng)
        for deck in v.bridges.values():
            _draw_bridge(o, b, deck)
    if opts.objects:
        for ob in order:
            if ob.on:
                _draw_object(o, b, ob, opts.labels, font, opts.assets)
        for ob in order:
            if ob.kind == "jump_pad":
                _draw_jump(o, b, ob)
    if opts.zones:
        _draw_zones(o, b)
    if opts.regions and "regions" in visible:
        for r in doc.regions:
            if len(r.polygon) >= 3:
                team = doc.team(r.team)
                col = _rgba(team.color if team else "#ffffff", 200)
                o.d.line([o.p(*q) for q in [*r.polygon, r.polygon[0]]], fill=col, width=SS * 2)
    if opts.grid > 0:
        step = opts.grid
        for gx in np.arange(step, W, step):
            o.d.line((*o.p(gx, 0), *o.p(gx, H)), fill=(255, 255, 255, 40), width=1)
        for gy in np.arange(step, H, step):
            o.d.line((*o.p(0, gy), *o.p(W, gy)), fill=(255, 255, 255, 40), width=1)
    # compose: terrain × shadow, + vector layer, + glow (screen)
    sh = o.shadow.filter(ImageFilter.GaussianBlur(SS * 2.5)).resize((width, height), Image.LANCZOS)
    img = base * (1 - np.asarray(sh, np.float32)[..., None] / 255 * 0.55)
    over = o.img.resize((width, height), Image.LANCZOS)
    ov = np.asarray(over, np.float32)
    a = ov[..., 3:4] / 255
    img = img * (1 - a) + ov[..., :3] * a
    if opts.lighting:
        glow = np.asarray(o.glow.filter(ImageFilter.GaussianBlur(3)), np.float32) * doc.look.glow
        img = 255 - (255 - np.clip(img, 0, 255)) * (255 - np.clip(glow, 0, 255)) / 255
    rgb = np.clip(img, 0, 255).astype(np.uint8)
    if b.grid.outside is None:
        return Image.fromarray(rgb, "RGB")
    # nothing outside the outline (floating islands and bridges may stick out)
    d = resample(b.grid.edge, height, width) * scale
    alpha = np.maximum(np.clip(d + 0.5, 0, 1) * 255, _off_ground(o, b, (width, height), visible))
    return Image.fromarray(np.dstack([rgb, alpha.astype(np.uint8)]), "RGBA")
