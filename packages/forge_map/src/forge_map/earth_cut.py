"""The walls of a map as a cut through the ground: topsoil under the grass, layers of earth, then rock.

The texture (`pattern`) goes from the surface (first row) to the deepest point of the walls (last row), so it never
repeats downward, and is `ASPECT` times wider than deep in meters. Along the edge the mesh bends the layers with waves
that do not line up with the texture, so its repeats look different, and pushes the wall in a little here and there.
The engines only see an ordinary material (`CUT`) and mesh.
"""
from __future__ import annotations

import math

import numpy as np

from .doc import MapDoc, Material
from .geometry import smoothstep
from .noise import value_noise, worley
from .volumes import Part, _normals, _rock_id

CUT = "_earth_cut"              # material id: `MapDoc.material` knows it, although the map does not list it
PRESET = "earth_cut"
TOP = 0.12                      # share of the texture that is topsoil
ASPECT = 4.0                    # meters across per meter down
EARTH = "#7a5c3e"


# ---------------------------------------------------------------- texture

def _noise(shape: tuple[int, int], period: tuple[float, float], seed: int, octaves: int = 4) -> np.ndarray:
    """Fractal noise in [0, 1], stretched, that repeats across (and down)."""
    rng = np.random.default_rng(seed)
    out, amp = np.zeros(shape, np.float32), 1.0
    for _ in range(octaves):
        out += value_noise(shape, period, rng, True) * amp
        amp, period = amp / 2, (period[0] / 2, period[1] / 2)
        if min(period) < 1:
            break
    return (out - out.min()) / max(1e-9, float(np.ptp(out)))


def pattern(n: int, seed: int, rock: np.ndarray, earth: np.ndarray) -> np.ndarray:
    """n rows (depth) × 2n columns, seamless across."""
    size = rows, cols = n, 2 * n
    rng = np.random.default_rng(seed)
    y = ((np.arange(rows) + 0.5) / rows)[:, None]
    line = lambda k, period: _noise((1, cols), (1, n * period), seed + k)  # noqa: E731
    grit, grain = _noise(size, (6, 3), seed + 1, 2), _noise(size, (n * 0.012, n * 0.16), seed + 2)
    fold = (_noise(size, (n * 0.4, n * 0.7), seed + 3) - 0.5) * 0.10
    patch = _noise(size, (n * 0.5, n * 0.45), seed + 4, 3)

    soil = TOP * (0.72 + 0.5 * line(5, 0.3))                 # where the topsoil ends, ragged
    q = (y - soil) / (1 - soil) + fold
    count = 11
    width = rng.uniform(0.35, 1.0, count) * np.linspace(0.7, 1.35, count)
    edges = np.cumsum(width / width.sum())[:-1]
    layer = np.zeros(size, np.int64)
    seam = np.full(size, 1.0, np.float32)
    for i, e in enumerate(edges):
        off = q - e - (line(20 + i, 0.5) - 0.5) * 0.07       # every layer gets thicker and thinner by itself
        layer += off > 0
        seam = np.where(off > 0, np.minimum(seam, off), seam)
    hard = smoothstep(0.22, 0.62, (np.arange(count) + 0.5) / count + rng.uniform(-0.12, 0.12, count))
    tone = 1 + rng.uniform(-0.2, 0.2, count)
    warm = rng.uniform(-1, 1, count)[:, None] * np.array([7, 1, -7], np.float32)
    color = (earth * (1 - hard[:, None]) + rock * hard[:, None]) * tone[:, None] + warm
    out = color[layer] * (0.76 + 0.34 * grain + 0.16 * grit)[..., None]
    solid = hard[layer]

    # rock breaks along upright joints, with every block in a tone of its own
    x = np.arange(cols)[None, :] + (_noise(size, (n * 0.05, n * 0.05), seed + 6, 3) - 0.5) * n * 0.03
    joint = np.ones(size, np.float32)
    for i in np.flatnonzero(hard > 0.35):
        k = int(rng.integers(9, 20))
        at = (np.arange(k) + rng.uniform(0.1, 0.9, k)) * cols / k
        band = layer == i
        xi = x[band] % cols
        k = np.searchsorted(at, xi) % len(at)
        gap = np.minimum(np.abs(xi - at[k - 1]), np.abs(at[k] - xi))
        joint[band] = (0.88 + 0.24 * rng.random(len(at))[k]) * (1 - 0.35 * smoothstep(n * 0.005, 0, gap))
    out *= (1 + (joint - 1) * solid)[..., None]

    # loose stones in the earth
    f1, _, cell = worley((n, n // 2), 13, seed + 7, jitter=0.9)
    f1, cell = np.tile(f1, 4)[:, :cols], np.concatenate([cell + k * 169 for k in range(4)], 1)[:, :cols]
    big = (rng.uniform(0.12, 0.36, 169 * 4) * (rng.random(169 * 4) < 0.3))[cell]          # 0: no stone there
    f1 = f1 + (_noise(size, (n * 0.03, n * 0.015), seed + 9, 3) - 0.5) * 0.22 + (q < 0.01)
    stone = smoothstep(0, 0.05, big - f1) * (big > 0) * (1 - solid)
    pale = (rock * 0.65 + earth * 0.35) * (0.7 + 0.35 * grit + 0.8 * (big - f1))[..., None]
    out = out * (1 - stone[..., None]) + pale * stone[..., None]

    out *= (1 - 0.32 * smoothstep(0.02, 0, seam))[..., None]           # the layer above throws a little shadow
    out *= (0.82 + 0.36 * patch)[..., None]                            # damp and dry stretches
    out *= (1.06 - 0.26 * y)[..., None]
    humus = earth * np.array([0.5, 0.47, 0.44], np.float32) * (0.72 + 0.4 * grit + 0.25 * grain)[..., None]
    root = smoothstep(0.80, 0.9, _noise(size, (n * 0.09, n * 0.012), seed + 8, 2)) * smoothstep(TOP * 1.7, TOP * 0.3, y)
    top = smoothstep(0.012, -0.012, y - soil + (grit - 0.5) * 0.02)[..., None]
    out = out * (1 - top) + humus * top
    return out * (1 - 0.35 * root)[..., None] + earth * 0.35 * root[..., None]


def material(doc: MapDoc) -> Material:
    """The look of the cut: the colors of the map's rock and earth, or those of the layers chosen for the walls."""
    from .materials import preset

    chosen = doc.body and next((m for m in doc.materials if m.id == doc.body.material), None)
    if chosen is not None and is_cut(chosen):
        p = preset(chosen.preset)
        rock, earth = "#8a7d6c" if not chosen.color else chosen.color, chosen.color2 or p.color2
    else:
        r = next((m for m in doc.materials if m.id == _rock_id(doc)), None)
        e = next((m for m in doc.materials if m.preset == "dirt"), None)
        rock = (r and r.color) or preset("rock").color
        earth = (e and (e.color or preset(e.preset).color)) or EARTH
    return Material(id=CUT, name="Cut of the ground", preset=PRESET, color=rock, color2=earth, tiling=1, roughness=0.95)


def is_cut(m: Material | None) -> bool:
    """Whether walls of this material are drawn as a cut of the ground (None: nothing chosen)."""
    return m is None or (m.preset == "strata" and not m.texture)


# ---------------------------------------------------------------- mesh

def _waves(p: np.ndarray, length: float, seed: int) -> np.ndarray:
    """Smooth noise in about [-1, 1] at points in space: the same place has the same value on any mesh."""
    rng = np.random.default_rng(seed)
    out = np.zeros(p.shape[:-1])
    for i in range(6):
        way = rng.normal(size=3)
        way *= 2 * math.pi / (length * (0.6 + 0.22 * i)) / np.linalg.norm(way)
        out += np.sin(p @ way + rng.uniform(0, 2 * math.pi))
    return out / 3.2


def wall(xz: np.ndarray, top: np.ndarray, low: np.ndarray, chains: list[list[int]], mat: str | None, seed: int,
         tiling: float | None = None, room: float = math.inf) -> Part | None:
    """The wall under the border of the ground, in rows from the surface to the bottom. `tiling` None: the cut, else
    meters per repeat of an ordinary texture. `room`: meters from the edge to the middle of the map. The first and last row
    stay on the ground and the bottom, so nothing gapes."""
    lines = []
    for line in chains:
        p = xz[line]
        idx = np.asarray(line)[np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-6]]
        if len(idx) >= 2:
            lines.append((idx, line[0] == line[-1]))
    if not lines:
        return None
    count = sum(len(i) for i, _ in lines)
    deep = max(float(max((top[i] - low[i]).max() for i, _ in lines)), 0.02)
    whole = max(deep, 4.0)                                      # meters the texture covers
    soil = float(np.clip(whole * 0.07, 0.35, 5.0))
    inner = int(np.clip(24000 // count, 3, 9)) if deep > 1 else 1
    push = min(whole * 0.022, 2.5, room * 0.08, deep * 0.05) if tiling is None or deep > 1 else 0.0
    vs, uvs, fs, outs, twins = [], [], [], [], []
    at = 0
    for idx, closed in lines:
        p = xz[idx]
        step = np.diff(p, axis=0)
        ln = np.hypot(*step.T)
        run = np.r_[0, np.cumsum(ln)]
        out = np.stack([-step[:, 1], step[:, 0]], 1) / ln[:, None]       # away from the ground
        before = np.vstack([out[-1:] if closed else out[:1], out])
        after = np.vstack([out, out[:1] if closed else out[-1:]])
        soft = (before * after).sum(1) > 0.866                  # smooth along a curve, sharp past 30 degrees
        away = before + after
        away /= np.maximum(np.hypot(*away.T), 1e-9)[:, None]
        # columns of vertices: one per point, two where the wall turns sharply
        twice = ~soft
        twice[[0, -1]] = False
        col = np.repeat(np.arange(len(idx)), 1 + twice)
        first = np.r_[0, np.cumsum(1 + twice)[:-1]]             # first column of each point
        h = (top - low)[idx][col]
        s = np.minimum(soil, h * 0.3)
        depth = np.stack([np.zeros(len(h)), s, *(s + (h - s) * f for f in np.linspace(0, 1, inner + 1)[1:])])
        v = np.stack([np.broadcast_to(p[col, 0], depth.shape), top[idx][col] - depth, np.broadcast_to(p[col, 1], depth.shape)], -1)
        hold = np.sin(math.pi * np.clip(depth / h, 0, 1)) ** 0.5
        hold[[0, -1]] = 0
        corners = run[~soft]                                    # straight there: the two sides would fold into each other
        if len(corners):
            far = np.abs(run[:, None] - corners)
            far = (np.minimum(far, run[-1] - far) if closed else far).min(1)
            hold *= smoothstep(0, max(push * 5, 1e-6), far)[col]
        dent = push * hold * np.clip(0.5 + 0.5 * _waves(v, max(whole * 0.45, 2.0), seed + 5), 0, 1)
        bend = _waves(v * [1, 0.35, 1], whole * 2.3, seed + 6)
        # which way is in: from a stretch of the edge, because the shortest sides point anywhere
        reach = max(push * 3, 1e-3)
        ahead, behind = run + reach, run - reach
        if closed:
            ahead, behind = ahead % run[-1], behind % run[-1]
        chord = np.stack([np.interp(ahead, run, p[:, i]) - np.interp(behind, run, p[:, i]) for i in (0, 1)], 1)
        size = np.hypot(*chord.T)
        inward = np.where(size[:, None] > reach * 0.2, np.stack([chord[:, 1], -chord[:, 0]], 1) / np.maximum(size, 1e-9)[:, None], -away)
        v[..., 0] += inward[col, 0] * dent
        v[..., 2] += inward[col, 1] * dent
        # texture across: a whole number of repeats around the shape, or there and back around a small one
        tile = whole * ASPECT if tiling is None else tiling
        total = run[-1]
        if not closed:
            u = run / tile
        elif total < tile * 0.7:
            u = np.minimum(run, total - run) / tile
        else:
            u = run / total * round(total / tile)
        if tiling is None:
            under = np.clip((depth - s) / max(whole - soil, 1e-6), 0, 1)
            w = np.where(depth < s, TOP * depth / np.maximum(s, 1e-9), TOP + (1 - TOP) * under)
            w = w + bend * 0.07 * np.clip(under / 0.25, 0, 1)
            w = 0.004 + 0.99 * np.clip(w, 0, 1)
        else:
            w = v[..., 1] / tile + bend * 0.12
        vs.append(v.reshape(-1, 3))
        outs.append(np.tile(np.stack([away[col, 0], np.zeros(len(col)), away[col, 1]], 1), (len(depth), 1)))
        uvs.append(np.stack([np.broadcast_to(u[col], w.shape), w], -1).reshape(-1, 2))
        m = len(col)
        i0 = first[:-1] + twice[:-1]                            # a side starts in the second column of its point
        i1 = first[1:]
        r = (np.arange(len(depth) - 1)[:, None] * m)
        a, b = (at + r + i0).ravel(), (at + r + i1).ravel()
        fs += [np.stack([a, a + m, b], 1), np.stack([b, a + m, b + m], 1)]
        if closed and soft[0]:
            k = at + np.arange(len(depth)) * m
            twins.append(np.stack([k, k + m - 1], 1))
        at += m * len(depth)
    v, f = np.concatenate(vs), np.concatenate(fs)
    turn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    keep = np.linalg.norm(turn, axis=1) > 1e-9
    f, turn = f[keep], turn[keep]
    if not len(f):
        return None
    if (turn * np.concatenate(outs)[f[:, 0]]).sum() < 0:
        f = f[:, ::-1]
    n = _normals(v, f)
    for t in twins:                                             # no seam where a curve closes
        both = n[t].sum(1)
        n[t] = (both / np.maximum(np.linalg.norm(both, axis=1, keepdims=True), 1e-9))[:, None]
    return Part(mat, "rock", v.astype(np.float32), n.astype(np.float32), np.concatenate(uvs).astype(np.float32), f.astype(np.int32))
