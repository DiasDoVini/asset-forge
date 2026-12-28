"""Terrain materials: procedural seamless textures (no AI needed) and the per-material weights (splat maps).

Weights are composited in layers, like painting: the first material covers everything, then material rules, regions,
tile cells (see tiles.py), paths and paint strokes cover what is under them. The result always sums to 1 per sample.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image
from scipy import ndimage

from .doc import MapDoc, Material
from .geometry import Grid, smoothstep
from .noise import fbm, worley
from .tiles import masks as tile_masks
from .terrain import raised_walls, slope_degrees, wall_band


def hex_rgb(c: str | None, default: tuple[int, int, int] = (128, 128, 128)) -> np.ndarray:
    if not c:
        return np.array(default, np.float32)
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], np.float32)
    except ValueError:
        return np.array(default, np.float32)


def rgb_hex(rgb: np.ndarray | tuple) -> str:
    r, g, b = (int(max(0, min(255, round(float(v))))) for v in rgb[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def _shade(c: np.ndarray, f: float) -> np.ndarray:
    return np.clip(c * f, 0, 255)


# ---------------------------------------------------------------- procedural textures

Pattern = Callable[[int, int, np.ndarray, np.ndarray], np.ndarray]


def _mix(a: np.ndarray, b: np.ndarray, t: np.ndarray) -> np.ndarray:
    return a[None, None, :] * (1 - t[..., None]) + b[None, None, :] * t[..., None]


def _grass(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    big = fbm((n, n), n / 3, seed, wrap=True)
    fine = fbm((n, n), 6, seed + 1, octaves=2, wrap=True)
    blades = (np.random.default_rng(seed + 2).random((n, n)) ** 6)
    t = np.clip(big * 0.7 + fine * 0.3, 0, 1)
    out = _mix(c2, c1, t) * (0.85 + 0.3 * fine[..., None]) + blades[..., None] * 40
    return out


def _dirt(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    big = fbm((n, n), n / 2, seed, wrap=True)
    fine = fbm((n, n), 4, seed + 1, octaves=3, wrap=True)
    pebbles = (fbm((n, n), 3, seed + 3, octaves=1, wrap=True) > 0.82).astype(np.float32)
    out = _mix(c2, c1, np.clip(big * 0.6 + fine * 0.4, 0, 1)) * (0.88 + 0.24 * fine[..., None])
    return out * (1 - pebbles[..., None] * 0.25)


def _stones(cells: int, mortar_w: float) -> Pattern:
    def pat(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
        f1, edge, cid = worley((n, n), cells, seed)
        rng = np.random.default_rng(seed + 9)
        tone = rng.random(cells * cells)[cid] * 0.35 + 0.8
        bump = fbm((n, n), n / cells / 1.5, seed + 4, octaves=3, wrap=True)
        stone = c1[None, None, :] * (tone * (0.85 + 0.3 * bump))[..., None]
        mortar = smoothstep(mortar_w, mortar_w * 0.35, edge)
        bevel = smoothstep(mortar_w * 3.2, mortar_w, edge)[..., None] * 0.18
        out = stone * (1 - bevel)
        return _mix(np.zeros(3, np.float32), c2, mortar) + out * (1 - mortar[..., None])
    return pat


def _rock(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    r = fbm((n, n), n / 2, seed, octaves=6, wrap=True, ridged=True)
    f = fbm((n, n), n / 6, seed + 1, wrap=True)
    return _mix(c2, c1, np.clip(r * 0.7 + f * 0.3, 0, 1)) * (0.8 + 0.35 * r[..., None])


def _strata(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    """Level layers of earth and rock, for the walls of a map (v = height)."""
    rng = np.random.default_rng(seed)
    warp = (fbm((n, n), n / 2, seed, wrap=True) - 0.5) * n * 0.05
    y = (np.arange(n)[:, None] + warp) % n
    edges = np.sort(rng.uniform(0, n, 9))
    tone = rng.permutation(np.linspace(0, 1, len(edges)))[np.searchsorted(edges, y) % len(edges)]
    seam = np.min([np.abs((y - e + n / 2) % n - n / 2) for e in edges], 0)
    fine = fbm((n, n), 5, seed + 1, octaves=3, wrap=True)
    out = _mix(c2, c1, np.clip(tone * 0.75 + fine * 0.3, 0, 1)) * (0.85 + 0.25 * fine[..., None])
    return out * (0.72 + 0.28 * np.clip(seam / (n * 0.008), 0, 1))[..., None]


def _gravel(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    f1, edge, cid = worley((n, n), max(8, n // 12), seed, jitter=1.0)
    tone = np.random.default_rng(seed).random(cid.max() + 1)[cid]
    pebble = smoothstep(0.45, 0.2, f1)
    return _mix(c2, c1, tone) * (0.55 + 0.55 * pebble[..., None])


def _asphalt(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    grain = fbm((n, n), max(2.0, n / 128), seed, wrap=True)
    wear = fbm((n, n), n / 3, seed + 3, wrap=True)
    return _mix(c2, c1, smoothstep(0.3, 0.7, grain)) * (0.88 + 0.24 * wear[..., None])


def _sand(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    ripple = (np.sin((np.arange(n)[None, :] / n * 2 * np.pi * 7) + fbm((n, n), n / 2, seed, wrap=True) * 6) + 1) / 2
    grain = np.random.default_rng(seed).random((n, n))
    return _mix(c2, c1, ripple * 0.6 + 0.4) * (0.92 + 0.12 * grain[..., None])


def _water(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    w = fbm((n, n), n / 3, seed, wrap=True)
    caust = fbm((n, n), n / 8, seed + 1, octaves=2, wrap=True, ridged=True)
    return _mix(c2, c1, w) + caust[..., None] ** 3 * 35


def _lava(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    """Molten rock with plates of dark crust drifting on it: it glows most far from the crust."""
    _, edge, _ = worley((n, n), 4, seed, jitter=1.0)
    big, small = fbm((n, n), n / 4, seed + 1, wrap=True), fbm((n, n), n / 14, seed + 2, wrap=True)
    heat = smoothstep(0.42, -0.12, edge + (big - 0.5) * 0.7 + (small - 0.5) * 0.35)
    crust = c2[None, None, :] * (0.6 + 0.8 * small)[..., None]
    melt = _mix(c1 * 0.55, c1, smoothstep(0.3, 0.7, heat)) + (heat ** 6)[..., None] * np.array([0, 70, 10], np.float32)
    return crust * (1 - heat[..., None]) + melt * heat[..., None]


def _swamp(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    scum = smoothstep(0.5, 0.62, fbm((n, n), n / 4, seed, wrap=True))
    dots = fbm((n, n), 5, seed + 1, octaves=2, wrap=True)
    return _mix(c2, c1, scum * (0.6 + 0.4 * dots)) * (0.88 + 0.24 * dots[..., None])


def _ice(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    _, edge, _ = worley((n, n), 4, seed, jitter=1.0)
    frost = fbm((n, n), n / 3, seed + 1, octaves=5, wrap=True)
    return _mix(c2, c1, frost) + smoothstep(0.03, 0.0, edge)[..., None] * 60


def _waterfall(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    """Streaks along the fall (down the image)."""
    rng = np.random.default_rng(seed)
    streak = sum(ndimage.gaussian_filter(rng.random((n, n)), (n / a, n / b), mode="wrap") for a, b in ((5, 90), (10, 45)))
    streak = (streak - streak.min()) / max(1e-9, float(np.ptp(streak)))
    return _mix(c2, c1, smoothstep(0.25, 0.7, streak))


def _moss(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    blot = fbm((n, n), n / 4, seed, wrap=True)
    fine = fbm((n, n), 3, seed + 1, octaves=2, wrap=True)
    return _mix(c2, c1, smoothstep(0.35, 0.65, blot)) * (0.8 + 0.4 * fine[..., None])


def _bricks(rows_n: int) -> Pattern:
    def pat(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
        bh = n / rows_n
        y = np.arange(n)[:, None].repeat(n, 1).astype(np.float32)
        x = np.arange(n)[None, :].repeat(n, 0).astype(np.float32)
        row = np.floor(y / bh)
        bw = bh * 2
        xo = x + (row % 2) * bw / 2
        col = np.floor(xo / bw)
        fy, fx = (y % bh) / bh, (xo % bw) / bw
        mortar = np.maximum(smoothstep(0.1, 0.0, np.minimum(fy, 1 - fy)), smoothstep(0.05, 0.0, np.minimum(fx, 1 - fx)))
        tone = np.random.default_rng(seed).random((rows_n + 1, int(n / bw) + 3))[row.astype(int), col.astype(int) % (int(n / bw) + 3)]
        stone = c1[None, None, :] * (0.8 + 0.35 * tone[..., None]) * (0.9 + 0.2 * fbm((n, n), 8, seed + 2, wrap=True)[..., None])
        return stone * (1 - mortar[..., None]) + c2[None, None, :] * mortar[..., None]
    return pat


def _planks(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    k = 6
    x = np.arange(n)[None, :].repeat(n, 0)
    board = (x * k // n)
    tone = np.random.default_rng(seed).random(k)[board]
    grain = fbm((n, n), n / 2, seed + 1, octaves=4, wrap=True)
    gap = smoothstep(0.04, 0.0, np.minimum((x * k / n) % 1, 1 - (x * k / n) % 1))
    out = _mix(c2, c1, np.clip(tone * 0.5 + grain * 0.5, 0, 1))
    return out * (1 - gap[..., None] * 0.7)


def _snow(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    f = fbm((n, n), n / 3, seed, wrap=True)
    sparkle = np.random.default_rng(seed).random((n, n)) ** 30 * 60
    return _mix(c2, c1, f * 0.5 + 0.5) + sparkle[..., None]


def _marble(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    f = fbm((n, n), n / 2, seed, octaves=5, wrap=True)
    x = np.arange(n)[None, :] / n
    vein = np.abs(np.sin((x + f * 1.5) * np.pi * 4)) ** 0.25
    tiles = _stones(4, 0.03)(n, seed + 3, np.array([255, 255, 255], np.float32), np.array([90, 90, 90], np.float32)) / 255
    return _mix(c2, c1, vein) * tiles


def _leaves(n: int, seed: int, c1: np.ndarray, c2: np.ndarray) -> np.ndarray:
    f1, edge, cid = worley((n, n), max(8, n // 10), seed, jitter=1.0)
    tone = np.random.default_rng(seed).random(cid.max() + 1)[cid]
    leaf = smoothstep(0.5, 0.15, f1)
    base = _dirt(n, seed + 1, c2, _shade(c2, 0.7))
    return base * (1 - leaf[..., None]) + _mix(_shade(c1, 0.8), c1, tone) * leaf[..., None]


@dataclass(frozen=True)
class Preset:
    id: str
    title: str
    color: str
    color2: str
    pattern: Pattern
    roughness: float = 0.85


PRESETS: dict[str, Preset] = {p.id: p for p in [
    Preset("grass", "Grass", "#5a8a3c", "#38602a", _grass),
    Preset("dirt", "Dirt", "#7a5c3e", "#5a4130", _dirt),
    Preset("mud", "Mud", "#4b3a2c", "#2f241b", _dirt, 0.4),
    Preset("cobblestone", "Cobblestone", "#77736d", "#2e2b29", _stones(9, 0.07)),
    Preset("flagstone", "Flagstone", "#8a837a", "#3a3632", _stones(5, 0.045)),
    Preset("bricks", "Bricks", "#8a4b3a", "#3b3430", _bricks(8)),
    Preset("rock", "Rock", "#7d7a76", "#4a4744", _rock),
    Preset("strata", "Layers of earth", "#9a7a56", "#5e4a3a", _strata),
    Preset("asphalt", "Asphalt", "#55565a", "#434448", _asphalt),
    Preset("gravel", "Gravel", "#8b857c", "#4f4a44", _gravel),
    Preset("sand", "Sand", "#d8c08a", "#b89a62", _sand),
    Preset("water", "Water", "#2f5f7a", "#1b3a4f", _water, 0.05),
    Preset("swamp", "Swamp water", "#6f7f34", "#2c3a24", _swamp, 0.25),
    Preset("ice", "Ice", "#d9ecf5", "#8fb8cf", _ice, 0.12),
    Preset("lava", "Lava", "#ff6a1a", "#2a1a17", _lava, 0.7),
    Preset("waterfall", "Waterfall", "#ffffff", "#7fa9c4", _waterfall, 0.3),
    Preset("moss", "Moss", "#4f6b35", "#2f3f22", _moss),
    Preset("leaves", "Forest floor", "#6b4a2a", "#3a2c1e", _leaves),
    Preset("planks", "Wood planks", "#7a5434", "#4a321f", _planks),
    Preset("snow", "Snow", "#eef3f7", "#c9d6e2", _snow, 0.6),
    Preset("marble", "Marble", "#e7e2da", "#9d968c", _marble, 0.3),
]}


def preset(pid: str | None) -> Preset:
    if pid == "earth_cut":                  # not offered for the ground: only makes sense on a wall
        from .earth_cut import pattern

        return Preset(pid, "Cut of the ground", "#7d7a76", "#7a5c3e", pattern, 0.95)
    return PRESETS.get(pid or "grass") or PRESETS["grass"]


def procedural_texture(m: Material, size: int = 256, seed: int = 0) -> Image.Image:
    """Seamless RGB tile for a material (preset pattern in the material's colors), `size` pixels high."""
    p = preset(m.preset)
    c1 = hex_rgb(m.color or p.color)
    c2 = hex_rgb(m.color2 or p.color2)
    arr = p.pattern(size, (seed * 7919 + sum(map(ord, m.id))) % (2 ** 31), c1, c2)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def texture_for(m: Material, resolve: Callable[[str], Path | None] | None = None, size: int = 256,
                seed: int = 0) -> Image.Image:
    """The material's texture: its image (asset or file) when it resolves, else the procedural one."""
    if m.texture and resolve:
        path = resolve(m.texture)
        if path and path.exists():
            try:
                im = Image.open(path).convert("RGB")
                im.load()
                return im
            except OSError:
                pass
    return procedural_texture(m, size, seed)


def average_color(m: Material, tex: Image.Image | None = None) -> np.ndarray:
    if tex is not None:
        return np.asarray(tex.resize((8, 8))).reshape(-1, 3).mean(0).astype(np.float32)
    return hex_rgb(m.color or preset(m.preset).color)


# ---------------------------------------------------------------- weights

def _alpha_over(weights: np.ndarray, idx: int, a: np.ndarray) -> None:
    a = np.clip(a, 0, 1).astype(np.float32)
    weights *= (1 - a)[None]
    weights[idx] += a


def weights(doc: MapDoc, hm: np.ndarray, g: Grid) -> np.ndarray:
    """(materials, rows, cols) float32 weights that sum to 1. Empty material list: shape (0, rows, cols)."""
    mats = doc.materials
    if not mats:
        return np.zeros((0, *g.shape), np.float32)
    index = {m.id: i for i, m in enumerate(mats)}
    w = np.zeros((len(mats), *g.shape), np.float32)
    w[0] = 1.0
    slope = None
    for i, m in enumerate(mats):
        if i == 0 or m.rule is None:
            continue
        r = m.rule
        a = np.full(g.shape, r.coverage, np.float32)
        soft = 0.02
        if r.height_min is not None:
            a *= smoothstep(r.height_min - soft, r.height_min + soft, hm)
        if r.height_max is not None:
            a *= smoothstep(r.height_max + soft, r.height_max - soft, hm)
        if r.slope_min is not None or r.slope_max is not None:
            slope = slope if slope is not None else slope_degrees(hm, g, doc.terrain.height_scale)
            if r.slope_min is not None:
                a *= smoothstep(r.slope_min - 3, r.slope_min + 3, slope)
            if r.slope_max is not None:
                a *= smoothstep(r.slope_max + 3, r.slope_max - 3, slope)
        if r.noise > 0:
            n = fbm(g.shape, max(2.0, 12 / g.cell), doc.seed + 31 * i)
            a *= smoothstep(r.noise * 0.7, r.noise * 0.7 + 0.25, n)
        _alpha_over(w, i, a)
    for r in doc.regions:
        if r.material in index and len(r.polygon) >= 3:
            _alpha_over(w, index[r.material], g.region_soft(r, feather=min(r.feather, 3.0)))
    if doc.tiles is not None:
        # the tile coverages are a partition (they never add up to more than 1), so they go over together
        cov = [(index[t.material], a) for tid, a in tile_masks(doc, g).items()
               if (t := doc.tiles.terrain(tid)) is not None and t.material in index]
        if cov:
            w *= (1 - np.clip(sum(a for _, a in cov), 0, 1))[None]
            for i, a in cov:
                w[i] += a
    edge_noise = fbm(g.shape, max(2.0, 3 / g.cell), doc.seed + 77, octaves=3)
    for p in doc.paths:
        if p.material in index and len(p.points) >= 2:
            d = g.path_distance(p) + (edge_noise - 0.5) * min(1.6, p.width * 0.25)
            half = p.width / 2
            _alpha_over(w, index[p.material], smoothstep(half + 0.6, half - 0.6, d))
    rock = next((m.id for m in mats if m.id == "rock"), next((m.id for m in mats if m.preset == "rock"), None))
    for p in raised_walls(doc):  # over the ground and the roads, down to the foot of the wall
        mid = p.material if p.material in index else rock
        band = wall_band(p, g, reach=g.cell) if mid else None
        if band:
            box, outside, _ = band
            _alpha_over(w[(slice(None), *box)], index[mid], smoothstep(g.cell * 2, g.cell, outside))
    for s in doc.paint:
        if s.material in index and s.points:
            d = g.stroke_distance(s.points)
            _alpha_over(w, index[s.material], smoothstep(s.radius, s.radius * 0.5, d) * s.strength)
    total = w.sum(0, keepdims=True)
    return w / np.maximum(total, 1e-6)


def dominant(w: np.ndarray) -> np.ndarray:
    return np.argmax(w, axis=0) if len(w) else np.zeros(w.shape[1:], np.int64)
