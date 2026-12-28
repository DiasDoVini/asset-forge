"""Deterministic noise and sampling (numpy only): value-noise fBm, ridged noise, periodic noise for seamless
textures, Worley cells and Poisson-disk sampling."""
from __future__ import annotations

import functools

import numpy as np


def _smooth(t: np.ndarray) -> np.ndarray:
    return t * t * t * (t * (t * 6 - 15) + 10)


def value_noise(shape: tuple[int, int], period: tuple[float, float], rng: np.random.Generator,
                wrap: bool = False) -> np.ndarray:
    """Smooth value noise in [0, 1] with lattice cells of `period` pixels (rows, cols). `wrap`: tiles seamlessly
    (the lattice is rounded to a whole number of cells)."""
    rows, cols = shape
    py, px = max(1.0, period[0]), max(1.0, period[1])
    ny, nx = int(np.ceil(rows / py)) + 2, int(np.ceil(cols / px)) + 2
    if wrap:
        ny, nx = max(1, round(rows / py)), max(1, round(cols / px))
        py, px = rows / ny, cols / nx
    lat = rng.random((ny + 1, nx + 1)).astype(np.float32)
    if wrap:
        lat[-1, :] = lat[0, :]
        lat[:, -1] = lat[:, 0]
    y = np.arange(rows, dtype=np.float32) / py
    x = np.arange(cols, dtype=np.float32) / px
    if not wrap:
        oy, ox = rng.random(2)
        y, x = y + oy, x + ox
    y0, x0 = np.floor(y).astype(int), np.floor(x).astype(int)
    if wrap:
        y0, x0 = y0 % ny, x0 % nx
    ty, tx = _smooth(y - np.floor(y))[:, None], _smooth(x - np.floor(x))[None, :]
    a = lat[y0][:, x0]
    b = lat[y0][:, x0 + 1]
    c = lat[y0 + 1][:, x0]
    d = lat[y0 + 1][:, x0 + 1]
    return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty


def gradient_noise(shape: tuple[int, int], period: float, rng: np.random.Generator) -> np.ndarray:
    """Perlin noise in about [-0.7, 0.7] on a lattice turned by a random angle, so hills do not line up with the map."""
    rows, cols = shape
    a = rng.uniform(0, 2 * np.pi)
    ox, oy = rng.uniform(0, 256, 2)
    Y, X = np.meshgrid(np.arange(rows, dtype=np.float64), np.arange(cols, dtype=np.float64), indexing="ij")
    x = (X * np.cos(a) - Y * np.sin(a)) / period + ox + 512
    y = (X * np.sin(a) + Y * np.cos(a)) / period + oy + 512
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = x - x0, y - y0
    perm = rng.permutation(256)
    ang = rng.uniform(0, 2 * np.pi, 256)
    gx, gy = np.cos(ang), np.sin(ang)

    def corner(dx: int, dy: int) -> np.ndarray:
        h = perm[(perm[(x0 + dx) & 255] + y0 + dy) & 255]
        return gx[h] * (fx - dx) + gy[h] * (fy - dy)

    u, v = _smooth(fx), _smooth(fy)
    top = corner(0, 0) * (1 - u) + corner(1, 0) * u
    return (top * (1 - v) + (corner(0, 1) * (1 - u) + corner(1, 1) * u) * v).astype(np.float32)


@functools.lru_cache(maxsize=12)
def gradient_fbm(shape: tuple[int, int], period: float, seed: int, octaves: int = 5, gain: float = 0.5,
                 ridged: bool = False) -> np.ndarray:
    """Like `fbm`, from gradient noise: rounder shapes without the square grain, for terrain. The last results are kept
    (read-only): editing a map asks for the same hills over and over."""
    rng = np.random.default_rng(seed)
    out = np.zeros(shape, np.float32)
    amp, total, p = 1.0, 0.0, float(period)
    for _ in range(octaves):
        n = gradient_noise(shape, p, rng) * 1.5
        out += ((1 - np.minimum(np.abs(n) * 1.6, 1)) ** 2 if ridged else np.clip(n * 0.5 + 0.5, 0, 1)) * amp
        total += amp
        amp *= gain
        p /= 2.0
        if p < 2.0:
            break
    out /= total
    out.setflags(write=False)
    return out


def fbm(shape: tuple[int, int], period: float, seed: int, octaves: int = 5, gain: float = 0.5,
        wrap: bool = False, ridged: bool = False) -> np.ndarray:
    """Fractal sum of value noise, normalized to [0, 1]."""
    rng = np.random.default_rng(seed)
    out = np.zeros(shape, np.float32)
    amp, total, p = 1.0, 0.0, float(period)
    for _ in range(octaves):
        n = value_noise(shape, (p, p), rng, wrap)
        if ridged:
            n = 1.0 - np.abs(n * 2 - 1)
            n = n * n
        out += n * amp
        total += amp
        amp *= gain
        p /= 2.0
        if p < 1.0:
            break
    out /= total
    lo, hi = float(out.min()), float(out.max())
    return (out - lo) / (hi - lo) if hi > lo else np.zeros(shape, np.float32)


def worley(shape: tuple[int, int], cells: int, seed: int, jitter: float = 0.85) -> tuple[np.ndarray, np.ndarray,
                                                                                            np.ndarray]:
    """Periodic Worley cells on a `cells`×`cells` lattice: (F1, F2 - F1, cell id) per pixel. Tiles seamlessly."""
    rows, cols = shape
    rng = np.random.default_rng(seed)
    pts = (np.stack(np.meshgrid(np.arange(cells), np.arange(cells), indexing="ij"), -1)
           + 0.5 + (rng.random((cells, cells, 2)) - 0.5) * jitter)
    ids = rng.permutation(cells * cells).reshape(cells, cells)
    yy = (np.arange(rows, dtype=np.float32) + 0.5) / rows * cells
    xx = (np.arange(cols, dtype=np.float32) + 0.5) / cols * cells
    gy, gx = np.meshgrid(yy, xx, indexing="ij")
    cy, cx = np.floor(gy).astype(int), np.floor(gx).astype(int)
    f1 = np.full(shape, 1e9, np.float32)
    f2 = np.full(shape, 1e9, np.float32)
    best = np.zeros(shape, np.int64)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            ny, nx = cy + dy, cx + dx
            py = pts[ny % cells, nx % cells, 0] + (ny - ny % cells)
            px = pts[ny % cells, nx % cells, 1] + (nx - nx % cells)
            d = np.hypot(gy - py, gx - px)
            closer = d < f1
            f2 = np.where(closer, f1, np.minimum(f2, d))
            best = np.where(closer, ids[ny % cells, nx % cells], best)
            f1 = np.where(closer, d, f1)
    return f1, f2 - f1, best


def poisson_disk(width: float, height: float, radius: float, seed: int, k: int = 20,
                 limit: int = 200_000) -> np.ndarray:
    """Cached Poisson-disk samples (the editor rebuilds the same rules often). Returns a read-only (N, 2) array."""
    return _poisson_disk(round(float(width), 4), round(float(height), 4), round(float(radius), 4), int(seed), k, limit)


@functools.lru_cache(maxsize=64)
def _poisson_disk(width: float, height: float, radius: float, seed: int, k: int, limit: int) -> np.ndarray:
    """Bridson Poisson-disk sampling in [0,w)×[0,h): points at least `radius` apart. Returns (N, 2) as (x, y)."""
    rng = np.random.default_rng(seed)
    # bound the acceleration grid (and the point count) to about 4M cells: huge maps get a coarser minimum spacing
    radius = max(radius, float(np.sqrt(width * height / 4e6) * np.sqrt(2)))
    cell = radius / np.sqrt(2)
    gw, gh = int(np.ceil(width / cell)), int(np.ceil(height / cell))
    grid = -np.ones((gh, gw), np.int64)
    pts: list[tuple[float, float]] = []
    active: list[int] = []

    def fits(x: float, y: float) -> bool:
        gx, gy = int(x / cell), int(y / cell)
        for yy in range(max(0, gy - 2), min(gh, gy + 3)):
            for xx in range(max(0, gx - 2), min(gw, gx + 3)):
                i = grid[yy, xx]
                if i >= 0 and (pts[i][0] - x) ** 2 + (pts[i][1] - y) ** 2 < radius * radius:
                    return False
        return True

    def add(x: float, y: float) -> None:
        pts.append((x, y))
        grid[int(y / cell), int(x / cell)] = len(pts) - 1
        active.append(len(pts) - 1)

    add(float(rng.random() * width), float(rng.random() * height))
    while active and len(pts) < limit:
        j = int(rng.integers(len(active)))
        ox, oy = pts[active[j]]
        for _ in range(k):
            a = rng.random() * 2 * np.pi
            r = radius * (1 + rng.random())
            x, y = ox + r * np.cos(a), oy + r * np.sin(a)
            if 0 <= x < width and 0 <= y < height and fits(x, y):
                add(float(x), float(y))
                break
        else:
            active[j] = active[-1]
            active.pop()
    out = np.array(pts, np.float64).reshape(-1, 2)
    out.flags.writeable = False
    return out
