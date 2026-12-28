"""The base models Asset Forge builds by itself (no AI, no download): low-poly props in meters, y up, front at +Z.

A model is a list of convex-ish parts. Every part takes one swatch of a small shared palette texture and is lighter at
the top than at the bottom, which gives flat shapes some depth in any engine: one mesh, one material, one texture.
`SKINS` repaint the palette for other themes. Everything here is original work, free to use in any game (CC0).
"""
from __future__ import annotations

import math
from typing import Callable

import numpy as np
import trimesh
from PIL import Image

PALETTE = {
    "bark": "#7a5a3e", "wood": "#a9794a", "plank": "#c39a64", "dark_wood": "#5f432e", "leaf": "#4f8f45", "leaf2": "#6fae4f",
    "pine": "#2f6b4a", "stone": "#9a9a97", "stone2": "#7d7f82", "dark_stone": "#55585e", "sand_stone": "#c9b38a",
    "metal": "#8d97a5", "dark_metal": "#474e59", "gold": "#e0b040", "red": "#d5493f", "blue": "#3f7fd9", "cream": "#ead9b8",
    "roof": "#b4553f", "roof2": "#4f6f8f", "fire": "#ff9b2e", "glow": "#7fe9ff", "magic": "#b57bff", "green": "#5fd37a",
    "rope": "#b89b6a", "cloth": "#d8cdb8", "black": "#25272c", "white": "#f1f1ee", "flower": "#e77fb0", "team": "#8f98a8",
    "dummy": "#e8a33d", "bone": "#ded6c0",
}
SKINS: dict[str, dict[str, str]] = {
    "": {},
    "snow": {"leaf": "#dfe8ee", "leaf2": "#f2f6f8", "pine": "#a9c3c9", "bark": "#5e5048", "stone": "#aab6c0",
             "stone2": "#8f9ca8", "dark_stone": "#66727e", "roof": "#dfe8ee", "roof2": "#cfdce6"},
    "dark": {"leaf": "#3b4d3b", "leaf2": "#4a5a42", "pine": "#263a35", "bark": "#3f342d", "stone": "#6f6d6b",
             "stone2": "#5a585a", "dark_stone": "#38373b", "roof": "#4a3f4c", "roof2": "#39434f", "cream": "#a89c8a",
             "plank": "#7b634a", "wood": "#664b36"},
    "dry": {"leaf": "#a8a04c", "leaf2": "#c0b45c", "pine": "#7d8b4a", "bark": "#8c6a48", "stone": "#c4a27a",
            "stone2": "#ad8a64", "dark_stone": "#866a50", "roof": "#c98b52", "roof2": "#b9794a", "cream": "#ecd6a8"},
    "blue": {"team": "#3f7fd9"},
    "red": {"team": "#d5493f"},
}
_NAMES = list(PALETTE)
_GRID = 8                                   # swatches per side of the texture
_CELL = 16


class Builder:
    def __init__(self, seed: int = 0):
        self.rng = np.random.default_rng(seed)
        self.parts: list[tuple[trimesh.Trimesh, str]] = []

    def add(self, m: trimesh.Trimesh, color: str, at=(0, 0, 0), rot=(0, 0, 0)) -> "Builder":
        """Rotation in degrees around x, then y, then z; then the move."""
        m = m.copy()
        for deg, axis in zip(rot, ((1, 0, 0), (0, 1, 0), (0, 0, 1))):
            if deg:
                m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(deg), axis))
        m.apply_translation(at)
        self.parts.append((m, color))
        return self

    # ---- shapes; `at` is the middle of the base
    def box(self, w: float, h: float, d: float, color: str, at=(0, 0, 0), rot=(0, 0, 0), top: float = 1.0) -> "Builder":
        m = trimesh.creation.box((w, h, d))
        v = m.vertices.copy()
        up = v[:, 1] > 0
        v[up, 0] *= top
        v[up, 2] *= top
        v[:, 1] += h / 2
        return self.add(trimesh.Trimesh(v, m.faces, process=False), color, at, rot)

    def tube(self, r0: float, r1: float, h: float, color: str, at=(0, 0, 0), rot=(0, 0, 0), n: int = 8,
             turn: float = 0.0) -> "Builder":
        """A cylinder that ends in another radius (0 = a cone)."""
        a = np.arange(n) / n * 2 * math.pi + math.radians(turn)
        ring = lambda r, y: np.stack([np.sin(a) * r, np.full(n, y), np.cos(a) * r], 1)  # noqa: E731
        v = np.vstack([ring(r0, 0), ring(max(r1, 1e-3), h), [[0, 0, 0], [0, h, 0]]])
        f = []
        for i in range(n):
            j = (i + 1) % n
            f += [[i, j, n + j], [i, n + j, n + i], [2 * n, j, i], [2 * n + 1, n + i, n + j]]
        return self.add(trimesh.Trimesh(v, f, process=False), color, at, rot)

    def blob(self, r: float, color: str, at=(0, 0, 0), squash=(1, 1, 1), jitter: float = 0.12, detail: int = 1) -> "Builder":
        """A rough ball; `at` is its center."""
        m = trimesh.creation.icosphere(subdivisions=detail, radius=r)
        v = m.vertices * (1 + self.rng.uniform(-jitter, jitter, (len(m.vertices), 1))) * np.asarray(squash)
        return self.add(trimesh.Trimesh(v, m.faces, process=False), color, at)

    def roof(self, w: float, h: float, d: float, color: str, at=(0, 0, 0), rot=(0, 0, 0)) -> "Builder":
        """A gable whose ridge runs along x."""
        x, z = w / 2, d / 2
        v = [[-x, 0, -z], [x, 0, -z], [x, 0, z], [-x, 0, z], [-x, h, 0], [x, h, 0]]
        f = [[0, 1, 2], [0, 2, 3], [3, 2, 5], [3, 5, 4], [1, 0, 4], [1, 4, 5], [0, 3, 4], [2, 1, 5]]
        return self.add(trimesh.Trimesh(v, f, process=False), color, at, rot)

    def limb(self, a, b, r0: float, r1: float, color: str, n: int = 6) -> "Builder":
        """A tapered stick from one point to another."""
        a, b = np.asarray(a, float), np.asarray(b, float)
        ln = float(np.linalg.norm(b - a))
        self.tube(r0, r1, ln, color, n=n)
        m, c = self.parts.pop()
        m.apply_transform(trimesh.geometry.align_vectors([0, 1, 0], (b - a) / ln))
        m.apply_translation(a)
        self.parts.append((m, c))
        return self

    def ring(self, r: float, w: float, h: float, color: str, at=(0, 0, 0), rot=(0, 0, 0), n: int = 16) -> "Builder":
        """A flat ring lying down."""
        m = trimesh.creation.annulus(r - w, r, h, sections=n)
        m.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2, (1, 0, 0)))
        m.apply_translation((0, h / 2, 0))
        return self.add(m, color, at, rot)

    def mesh(self, skin: str = "") -> trimesh.Trimesh:
        vs, fs, uvs, n = [], [], [], 0
        lo = min(float(m.vertices[:, 1].min()) for m, _ in self.parts)
        for m, color in self.parts:
            tri = m.triangles                       # own corners for every face: flat shading
            y = tri[..., 1]
            t = (y - y.min()) / max(float(np.ptp(y)), 1e-6)
            i = _NAMES.index(color)
            u = (i % _GRID + 0.5) / _GRID
            v0 = i // _GRID
            uv = np.stack([np.full(t.shape, u), 1 - (v0 + 0.9 - 0.8 * t) / _GRID], -1)
            vs.append(tri.reshape(-1, 3) - (0, lo, 0))
            uvs.append(uv.reshape(-1, 2))
            fs.append(np.arange(len(tri) * 3).reshape(-1, 3) + n)
            n += len(tri) * 3
        mat = trimesh.visual.material.PBRMaterial(name="kit" + (f"_{skin}" if skin else ""), baseColorTexture=palette(skin),
                                                  metallicFactor=0.0, roughnessFactor=0.85)
        return trimesh.Trimesh(np.vstack(vs), np.vstack(fs), process=False,
                               visual=trimesh.visual.TextureVisuals(uv=np.vstack(uvs), material=mat))


def palette(skin: str = "") -> Image.Image:
    """The shared texture: one swatch per color, darker at the bottom."""
    colors = {**PALETTE, **SKINS[skin]}
    im = np.zeros((_GRID * _CELL, _GRID * _CELL, 3), np.float32)
    shade = np.linspace(1.12, 0.72, _CELL, dtype=np.float32)[:, None, None]
    for i, name in enumerate(_NAMES):
        c = colors[name].lstrip("#")
        rgb = np.array([int(c[k:k + 2], 16) for k in (0, 2, 4)], np.float32)
        r, q = i // _GRID * _CELL, i % _GRID * _CELL
        im[r:r + _CELL, q:q + _CELL] = rgb * shade
    return Image.fromarray(np.clip(im, 0, 255).astype(np.uint8), "RGB")


# ---------------------------------------------------------------- the models

def tree_a(b: Builder) -> None:                     # conifer
    b.tube(0.32, 0.2, 2.0, "bark")
    for i, (r, h) in enumerate(((2.1, 2.6), (1.7, 2.4), (1.25, 2.1), (0.8, 1.8))):
        b.tube(r, 0.05, h, "pine", at=(b.rng.uniform(-0.1, 0.1), 1.3 + i * 1.6, b.rng.uniform(-0.1, 0.1)), n=9, turn=i * 17)


def tree_b(b: Builder) -> None:                     # broad crown
    b.tube(0.42, 0.24, 3.6, "bark")
    b.limb((0, 2.6, 0), (1.1, 4.3, 0.3), 0.18, 0.1, "bark").limb((0, 2.9, 0), (-0.9, 4.4, -0.5), 0.16, 0.09, "bark")
    for x, y, z, r, c in ((0, 5.9, 0, 1.9, "leaf"), (1.2, 4.9, 0.4, 1.35, "leaf2"), (-1.15, 5.0, -0.5, 1.4, "leaf"),
                          (0.1, 4.9, 1.2, 1.2, "leaf2"), (0.2, 5.0, -1.2, 1.25, "leaf")):
        b.blob(r, c, (x, y, z), (1, 0.85, 1))


def tree_c(b: Builder) -> None:                     # slim, tall
    b.tube(0.24, 0.12, 5.4, "bone", n=7)
    for y, r, x in ((4.0, 1.0, 0.25), (5.2, 1.25, -0.15), (6.6, 1.0, 0.1), (7.4, 0.6, 0)):
        b.blob(r, "leaf2", (x, y, -x), (1, 1.05, 1))


def palm(b: Builder) -> None:
    pts = [(0, 0, 0), (0.25, 2.2, 0), (0.7, 4.3, 0.1), (1.3, 6.2, 0.15)]
    for i in range(3):
        b.limb(pts[i], pts[i + 1], 0.3 - i * 0.05, 0.25 - i * 0.05, "bark", 7)
    for i in range(8):
        a = i * math.pi / 4 + 0.2
        c, s = math.cos(a), math.sin(a)
        mid = (1.3 + c * 1.1, 6.7, 0.15 + s * 1.1)
        b.limb((1.3, 6.2, 0.15), mid, 0.12, 0.3, "leaf", 4).limb(mid, (1.3 + c * 2.2, 5.6, 0.15 + s * 2.2), 0.3, 0.03, "leaf2", 4)


def cactus(b: Builder) -> None:
    b.tube(0.42, 0.36, 3.4, "pine", n=9).blob(0.38, "pine", (0, 3.4, 0), jitter=0.02)
    for s, y, h in ((1, 1.3, 1.5), (-1, 1.9, 1.0)):
        b.limb((0, y, 0), (s * 1.0, y + 0.15, 0), 0.24, 0.24, "pine", 8).tube(0.25, 0.2, h, "pine", at=(s * 1.0, y, 0))


def dead_tree_a(b: Builder) -> None:
    b.limb((0, 0, 0), (0.2, 3.4, 0.1), 0.42, 0.24, "bark", 7)
    for q, w in (((1.7, 5.6, 0.4), 0.17), ((-1.5, 5.2, -0.6), 0.16), ((0.3, 6.9, -0.3), 0.18), ((0.2, 4.9, 1.5), 0.13)):
        mid = np.array([0.2, 3.3, 0.1]) * 0.45 + np.array(q) * 0.55 + b.rng.uniform(-0.25, 0.25, 3)
        b.limb((0.2, 3.2, 0.1), mid, w, w * 0.7, "bark", 5).limb(mid, q, w * 0.7, 0.03, "bark", 5)
        b.limb(mid, np.array(q) + b.rng.uniform(-0.9, 0.9, 3), w * 0.5, 0.02, "bark", 4)


def dead_tree_b(b: Builder) -> None:                # broken trunk
    b.limb((0, 0, 0), (-0.15, 2.6, 0), 0.5, 0.36, "bark", 7).tube(0.36, 0.0, 1.1, "bark", at=(-0.25, 2.5, 0), n=5)
    b.limb((-0.1, 1.9, 0), (1.3, 3.6, 0.3), 0.18, 0.04, "bark", 5).limb((-0.1, 1.5, 0), (-1.2, 2.7, -0.5), 0.15, 0.03, "bark", 5)


def bush_a(b: Builder) -> None:
    for x, y, z, r, c in ((0, 0.55, 0, 0.72, "leaf"), (0.65, 0.4, 0.2, 0.5, "leaf2"), (-0.6, 0.42, 0.25, 0.52, "leaf"),
                          (0.05, 0.4, -0.6, 0.5, "leaf2")):
        b.blob(r, c, (x, y, z), (1, 0.85, 1))


def bush_b(b: Builder) -> None:                     # tall grass
    for i in range(16):
        a, r = b.rng.uniform(0, 6.28), b.rng.uniform(0.05, 0.9)
        x, z = math.cos(a) * r, math.sin(a) * r
        b.limb((x, 0, z), (x * 1.35, b.rng.uniform(0.8, 1.3), z * 1.35), 0.11, 0.01, "leaf" if i % 3 else "leaf2", 3)


def flowers(b: Builder) -> None:
    for i in range(7):
        a, r = i * 2.4, 0.2 + 0.08 * i
        x, z, h = math.cos(a) * r, math.sin(a) * r, b.rng.uniform(0.25, 0.42)
        b.limb((x, 0, z), (x, h, z), 0.025, 0.02, "leaf", 3).blob(0.09, ("flower", "gold", "white")[i % 3], (x, h, z), detail=0)


def rock_a(b: Builder) -> None:
    b.blob(1.15, "stone", (0, 0.45, 0), (1.15, 0.8, 0.95), 0.16).blob(0.55, "stone2", (0.95, 0.2, 0.55), (1, 0.8, 1), 0.16)


def rock_b(b: Builder) -> None:
    b.blob(0.9, "stone2", (0, 0.4, 0), (1.3, 0.75, 1), 0.18).blob(0.7, "stone", (-0.6, 0.75, -0.2), (0.9, 1, 0.9), 0.18)


def rock_c(b: Builder) -> None:                     # standing stone
    b.box(1.5, 2.3, 1.1, "stone", rot=(4, 15, 5), top=0.6).blob(0.5, "stone2", (0.8, 0.15, 0.4), (1, 0.7, 1), 0.2)


def cliff_a(b: Builder) -> None:
    for x, z, w, h, c in ((0, 0, 3.6, 5.0, "stone"), (1.9, 0.6, 2.4, 3.4, "stone2"), (-2.0, -0.3, 2.6, 3.9, "stone2"),
                          (0.4, 1.7, 2.4, 2.1, "stone"), (-0.5, -1.7, 2.6, 2.8, "stone")):
        b.box(w, h, w * 0.9, c, at=(x, -0.2, z), rot=(0, b.rng.uniform(-25, 25), b.rng.uniform(-5, 5)), top=0.72)


def cliff_b(b: Builder) -> None:
    for i, (r, h) in enumerate(((2.9, 1.7), (2.4, 1.6), (1.8, 1.5))):
        b.tube(r, r * 0.88, h, "stone" if i % 2 == 0 else "stone2", at=(i * 0.25, -0.1 + i * 1.5, i * -0.15), n=7, turn=i * 24)


def grave_a(b: Builder) -> None:
    b.box(0.95, 0.12, 0.5, "stone2").box(0.7, 0.85, 0.16, "stone", at=(0, 0.1, 0))
    b.tube(0.35, 0.35, 0.18, "stone", at=(0, 0.95, -0.09), rot=(90, 0, 0), n=12)


def grave_b(b: Builder) -> None:
    b.box(0.7, 0.18, 0.5, "stone2").box(0.16, 1.15, 0.14, "stone", at=(0, 0.1, 0)).box(0.62, 0.16, 0.14, "stone", at=(0, 0.78, 0))


def statue(b: Builder) -> None:
    b.box(1.7, 0.35, 1.7, "stone2").box(1.2, 0.8, 1.2, "stone", at=(0, 0.35, 0))
    b.tube(0.42, 0.26, 1.35, "stone", at=(0, 1.15, 0)).box(0.85, 0.3, 0.4, "stone", at=(0, 2.35, 0))
    b.blob(0.27, "stone", (0, 2.95, 0), jitter=0.03).limb((0.4, 2.5, 0), (0.55, 1.6, 0.35), 0.1, 0.08, "stone")
    b.limb((-0.4, 2.5, 0), (-0.75, 3.2, 0.2), 0.1, 0.08, "stone").box(0.08, 1.5, 0.08, "metal", at=(-0.75, 2.2, 0.22))


def fence(b: Builder) -> None:
    for x in (-1.1, 0, 1.1):
        b.box(0.14, 1.35, 0.14, "dark_wood", at=(x, 0, 0), top=0.8)
    b.box(2.4, 0.13, 0.07, "wood", at=(0, 0.45, 0.06), rot=(0, 0, 1)).box(2.4, 0.13, 0.07, "wood", at=(0, 0.95, 0.06), rot=(0, 0, -1))


def crate(b: Builder) -> None:
    b.box(0.92, 0.92, 0.92, "plank", at=(0, 0.04, 0))
    for x in (-0.45, 0.45):
        for z in (-0.45, 0.45):
            b.box(0.12, 1.0, 0.12, "wood", at=(x, 0, z))
    for y in (0.0, 0.88):
        for z in (-0.45, 0.45):
            b.box(1.0, 0.12, 0.1, "wood", at=(0, y, z)).box(0.1, 0.12, 1.0, "wood", at=(z, y, 0))


def crates(b: Builder) -> None:
    b.box(0.8, 0.8, 0.8, "plank", at=(-0.35, 0, 0)).box(0.7, 0.7, 0.7, "wood", at=(0.5, 0, 0.1), rot=(0, 20, 0))
    b.box(0.6, 0.6, 0.6, "plank", at=(-0.2, 0.8, 0.05), rot=(0, 35, 0))


def barrel(b: Builder) -> None:
    b.tube(0.34, 0.44, 0.5, "wood", n=12).tube(0.44, 0.34, 0.5, "wood", at=(0, 0.5, 0), n=12)
    for y, r in ((0.12, 0.38), (0.84, 0.38)):
        b.tube(r + 0.02, r + 0.02, 0.08, "dark_metal", at=(0, y, 0), n=12)


def ruin_a(b: Builder) -> None:                     # broken arch
    b.box(1.0, 3.2, 1.0, "stone", at=(-1.9, 0, 0)).box(1.0, 2.1, 1.0, "stone", at=(1.9, 0, 0), top=0.9)
    b.box(1.7, 0.7, 1.0, "stone2", at=(-1.3, 3.1, 0), rot=(0, 0, 9)).box(1.3, 0.6, 0.9, "stone2", at=(1.2, 0, 1.5), rot=(0, 30, 8))
    b.box(0.8, 0.5, 0.7, "stone", at=(0.2, 0, -1.2), rot=(0, 50, 0)).box(5.0, 0.18, 2.4, "stone2", at=(0, -0.05, 0))


def ruin_b(b: Builder) -> None:                     # columns
    b.box(5.4, 0.35, 5.0, "stone2").box(4.8, 0.2, 4.4, "stone", at=(0, 0.35, 0))
    for x, z, h in ((-1.9, -1.7, 3.6), (0, -1.7, 2.3), (1.9, -1.7, 3.6), (-1.9, 1.7, 1.2), (1.9, 1.7, 2.8)):
        b.tube(0.4, 0.34, h, "stone", at=(x, 0.55, z), n=10)
        if h > 3:
            b.box(1.0, 0.25, 1.0, "stone2", at=(x, 0.55 + h, z))
    b.tube(0.36, 0.34, 2.2, "stone", at=(0.4, 0.9, 1.4), rot=(0, 0, 90), n=10)


def _windows(b: Builder, w: float, d: float, y: float) -> None:
    for x in (-w * 0.28, w * 0.28):
        for z, s in ((d / 2, 1), (-d / 2, -1)):
            b.box(0.8, 1.0, 0.12, "dark_wood", at=(x, y, z)).box(0.6, 0.8, 0.16, "glow" if s > 0 else "roof2", at=(x, y + 0.1, z))


def house_a(b: Builder) -> None:
    b.box(7.6, 0.5, 6.4, "stone2").box(7.0, 3.2, 5.8, "cream", at=(0, 0.5, 0)).roof(8.0, 3.4, 7.0, "roof", at=(0, 3.7, 0))
    b.box(1.3, 2.2, 0.2, "dark_wood", at=(0, 0.5, 2.9)).box(0.9, 2.4, 0.9, "stone", at=(2.2, 5.2, -1.2))
    for x in (-3.45, 3.45):
        for z in (-2.85, 2.85):
            b.box(0.3, 3.2, 0.3, "dark_wood", at=(x, 0.5, z))
    _windows(b, 7.0, 5.8, 1.7)


def house_b(b: Builder) -> None:                    # two floors
    b.box(6.6, 3.0, 6.2, "stone").box(7.2, 2.7, 6.8, "cream", at=(0, 3.0, 0)).roof(7.8, 3.0, 7.8, "roof2", at=(0, 5.7, 0))
    b.box(1.4, 2.3, 0.2, "dark_wood", at=(1.2, 0, 3.1)).box(7.3, 0.25, 6.9, "dark_wood", at=(0, 2.95, 0))
    for x in (-3.55, 0, 3.55):
        b.box(0.28, 2.7, 0.2, "dark_wood", at=(x, 3.0, 3.42)).box(0.28, 2.7, 0.2, "dark_wood", at=(x, 3.0, -3.42))
    _windows(b, 7.2, 6.8, 3.8)


def house_c(b: Builder) -> None:                    # barn / warehouse
    b.box(8.4, 3.6, 6.0, "wood").roof(9.0, 2.6, 6.8, "dark_wood", at=(0, 3.6, 0)).box(2.8, 2.9, 0.2, "plank", at=(0, 0, 3.0))
    b.box(0.2, 2.9, 0.26, "dark_wood", at=(0, 0, 3.02))
    for x in (-4.0, -2.1, 2.1, 4.0):
        b.box(0.25, 3.6, 0.2, "dark_wood", at=(x, 0, 3.02))


def lamp(b: Builder) -> None:
    b.tube(0.24, 0.16, 0.35, "dark_metal").tube(0.07, 0.05, 3.1, "dark_metal", at=(0, 0.3, 0), n=6)
    b.tube(0.12, 0.22, 0.1, "dark_metal", at=(0, 3.35, 0), n=6).tube(0.16, 0.2, 0.42, "fire", at=(0, 3.45, 0), n=6)
    b.tube(0.28, 0.02, 0.28, "dark_metal", at=(0, 3.87, 0), n=6)


def brazier(b: Builder) -> None:
    for i in range(3):
        a = i * 2.094
        b.limb((math.cos(a) * 0.45, 0, math.sin(a) * 0.45), (math.cos(a) * 0.15, 0.75, math.sin(a) * 0.15), 0.05, 0.05, "dark_metal", 4)
    b.tube(0.25, 0.52, 0.35, "dark_metal", at=(0, 0.7, 0), n=9).tube(0.4, 0.0, 0.7, "fire", at=(0, 0.95, 0), n=6)
    b.tube(0.2, 0.0, 0.45, "gold", at=(0.12, 0.98, 0.1), n=5)


def tower(b: Builder) -> None:
    b.tube(2.1, 1.9, 0.6, "stone2", n=10).tube(1.55, 1.2, 5.2, "stone", at=(0, 0.6, 0), n=10)
    b.tube(1.25, 1.75, 0.8, "stone2", at=(0, 5.8, 0), n=10)
    for i in range(10):
        a = i * math.pi / 5
        b.box(0.42, 0.6, 0.3, "stone2", at=(math.sin(a) * 1.55, 6.6, math.cos(a) * 1.55), rot=(0, math.degrees(a), 0))
    b.tube(0.5, 0.75, 0.5, "dark_stone", at=(0, 6.5, 0), n=6).tube(0.05, 0.55, 0.9, "team", at=(0, 7.1, 0), n=6)
    b.tube(0.55, 0.0, 1.1, "team", at=(0, 8.0, 0), n=6)
    for a in (0, 120, 240):
        s, c = math.sin(math.radians(a)), math.cos(math.radians(a))
        b.box(0.75, 2.2, 0.08, "team", at=(s * 1.5, 2.6, c * 1.5), rot=(0, a, 0))


def inhibitor(b: Builder) -> None:
    b.tube(2.0, 1.8, 0.5, "stone2", n=8).ring(1.55, 0.25, 0.15, "gold", at=(0, 0.5, 0))
    b.tube(0.05, 0.75, 1.4, "team", at=(0, 0.9, 0), n=6).tube(0.75, 0.0, 1.7, "team", at=(0, 2.3, 0), n=6)
    for i in range(4):
        a = i * math.pi / 2 + math.pi / 4
        b.box(0.35, 1.8, 0.35, "stone", at=(math.sin(a) * 1.45, 0.4, math.cos(a) * 1.45), top=0.5)


def core(b: Builder) -> None:
    b.tube(4.4, 4.2, 0.5, "stone2", n=12).tube(3.6, 3.4, 0.5, "stone", at=(0, 0.5, 0), n=12)
    b.tube(2.2, 1.7, 1.2, "dark_stone", at=(0, 1.0, 0), n=8)
    b.tube(0.2, 1.7, 2.6, "team", at=(0, 2.4, 0), n=7).tube(1.7, 0.0, 4.6, "team", at=(0, 5.0, 0), n=7)
    for i in range(6):
        a = i * math.pi / 3
        s, c = math.sin(a), math.cos(a)
        b.limb((s * 3.2, 1.0, c * 3.2), (s * 3.4, 4.2, c * 3.4), 0.4, 0.28, "stone", 5)
        b.limb((s * 3.4, 4.2, c * 3.4), (s * 2.3, 6.0, c * 2.3), 0.28, 0.05, "gold", 5)


def spawn(b: Builder) -> None:
    b.tube(6.0, 5.8, 0.25, "stone2", n=16).tube(5.0, 4.9, 0.2, "stone", at=(0, 0.25, 0), n=16)
    b.ring(4.2, 0.45, 0.06, "team", at=(0, 0.45, 0)).ring(2.0, 0.35, 0.06, "team", at=(0, 0.45, 0))
    for i in range(6):
        a = i * math.pi / 3 + 0.52
        b.tube(0.3, 0.2, 1.5, "stone2", at=(math.sin(a) * 5.4, 0.2, math.cos(a) * 5.4), n=6)
        b.tube(0.25, 0.0, 0.5, "team", at=(math.sin(a) * 5.4, 1.7, math.cos(a) * 5.4), n=6)


def shop(b: Builder) -> None:
    b.box(3.6, 0.2, 2.8, "dark_wood").box(3.0, 1.0, 0.7, "plank", at=(0, 0.2, 0.9))
    for x in (-1.6, 1.6):
        b.box(0.16, 2.8, 0.16, "wood", at=(x, 0.2, 1.2)).box(0.16, 3.2, 0.16, "wood", at=(x, 0.2, -1.2))
    for i in range(6):
        b.box(0.62, 0.1, 3.0, "team" if i % 2 else "cloth", at=(-1.55 + i * 0.62, 3.1, 0.1), rot=(8, 0, 0))
    b.box(3.2, 1.8, 0.15, "wood", at=(0, 0.2, -1.2)).tube(0.14, 0.1, 0.35, "magic", at=(-0.8, 1.2, 0.9), n=6)
    b.tube(0.14, 0.1, 0.3, "green", at=(-0.3, 1.2, 0.95), n=6).box(0.5, 0.3, 0.4, "gold", at=(0.7, 1.2, 0.9))


def _dummy(b: Builder, x: float = 0, z: float = 0, h: float = 1.0, color: str = "dummy", face: float = 0) -> None:
    """A mannequin about 1.8 m tall, for scale."""
    c, s = math.cos(math.radians(face)), math.sin(math.radians(face))
    p = lambda a, y, d: (x + (a * c + d * s) * h, y * h, z + (d * c - a * s) * h)  # noqa: E731
    for k in (-1, 1):
        b.limb(p(k * 0.13, 0.85, 0), p(k * 0.16, 0.05, 0), 0.1 * h, 0.08 * h, color).limb(
            p(k * 0.16, 0.05, -0.05), p(k * 0.17, 0.05, 0.16), 0.07 * h, 0.06 * h, "dark_wood", 5)
        b.limb(p(k * 0.26, 1.38, 0), p(k * 0.42, 0.85, 0.08), 0.07 * h, 0.055 * h, color)
        b.blob(0.09 * h, "dark_wood", p(k * 0.43, 0.8, 0.08), jitter=0.02, detail=0)
    b.limb(p(0, 0.8, 0), p(0, 1.42, 0), 0.17 * h, 0.25 * h, color, 8).blob(0.16 * h, color, p(0, 1.66, 0), (1, 1.15, 1), 0.02)
    b.blob(0.05 * h, "black", p(0.06, 1.69, 0.14), jitter=0, detail=0).blob(0.05 * h, "black", p(-0.06, 1.69, 0.14), jitter=0, detail=0)


def dummy(b: Builder) -> None:
    _dummy(b)


def training_dummy(b: Builder) -> None:
    b.box(1.0, 0.14, 0.24, "dark_wood").box(0.24, 0.14, 1.0, "dark_wood").tube(0.08, 0.08, 1.0, "wood", n=6)
    b.tube(0.24, 0.3, 0.75, "cloth", at=(0, 0.75, 0), n=9).limb((-0.75, 1.3, 0), (0.75, 1.3, 0), 0.07, 0.07, "wood", 6)
    b.blob(0.2, "cloth", (0, 1.72, 0), jitter=0.04)
    for r, y, c in ((0.2, 0.02, "red"), (0.12, 0.04, "white"), (0.05, 0.06, "red")):
        b.tube(r, r, 0.04, c, at=(0, 1.12, 0.26 + y), rot=(90, 0, 0), n=12)


def camp(b: Builder) -> None:
    for x, z, r in ((-1.6, -0.9, 25), (1.6, -0.8, -25)):
        b.roof(1.9, 1.5, 1.7, "cloth", at=(x, 0, z), rot=(0, 90 + r, 0))
    for i in range(7):
        a = i * 0.9
        b.blob(0.17, "stone2", (math.cos(a) * 0.6, 0.1, 0.9 + math.sin(a) * 0.6), detail=0)
    b.tube(0.38, 0.0, 0.85, "fire", at=(0, 0.05, 0.9), n=6)
    for x, z, f in ((-1.0, 1.7, 150), (1.1, 1.6, 210), (0, -0.4, 0)):
        _dummy(b, x, z, 0.72, "green", f)


def buff_camp(b: Builder) -> None:
    b.tube(3.0, 2.8, 0.2, "dark_stone", n=9)
    for i in range(5):
        a = i * 1.2566
        b.box(0.7, 1.9, 0.45, "stone2", at=(math.sin(a) * 2.5, 0.1, math.cos(a) * 2.5), rot=(6, math.degrees(a), 0), top=0.75)
    b.tube(0.8, 1.05, 1.3, "red", at=(0, 0.75, 0), n=8).blob(0.5, "red", (0, 2.45, 0.15), jitter=0.05)
    for k in (-1, 1):
        b.limb((k * 0.4, 0.9, 0), (k * 0.5, 0.15, 0.1), 0.32, 0.36, "red").limb((k * 0.95, 1.9, 0), (k * 1.3, 0.8, 0.5), 0.32, 0.4, "red")
        b.limb((k * 0.3, 2.75, 0.1), (k * 0.65, 3.35, 0.1), 0.13, 0.01, "bone", 5)
        b.blob(0.08, "gold", (k * 0.2, 2.55, 0.6), jitter=0, detail=0)


def objective(b: Builder) -> None:                  # a big beast on its nest
    b.tube(5.4, 5.0, 0.35, "dark_stone", n=12)
    b.blob(2.0, "magic", (0, 2.3, -0.6), (1.0, 0.95, 1.35), 0.07).limb((0, 3.0, 1.2), (0, 4.6, 2.3), 0.9, 0.6, "magic", 8)
    b.blob(0.85, "magic", (0, 4.8, 2.7), (0.9, 0.8, 1.2), 0.05).limb((0, 2.2, -2.6), (1.6, 0.8, -4.4), 0.8, 0.08, "magic", 7)
    for k in (-1, 1):
        for z in (0.6, -1.7):
            b.limb((k * 1.3, 1.9, z), (k * 1.8, 0.35, z + 0.3), 0.55, 0.4, "magic", 7)
        b.limb((k * 0.4, 5.3, 2.4), (k * 0.9, 6.3, 1.8), 0.2, 0.02, "bone", 5).blob(0.12, "gold", (k * 0.4, 5.0, 3.5), jitter=0, detail=0)
    for i in range(5):
        b.tube(0.35, 0.0, 0.9, "bone", at=(0, 4.0 - abs(i - 2) * 0.35, 0.7 - i * 0.75), rot=(-20, 0, 0), n=4)


def river_spirit(b: Builder) -> None:
    b.blob(0.6, "glow", (0, 0.95, 0), (1, 1, 1), 0.04).tube(0.45, 0.0, 0.9, "glow", at=(0, 1.25, -0.1), rot=(-15, 0, 0), n=7)
    for k in (-1, 1):
        b.blob(0.1, "black", (k * 0.22, 1.05, 0.52), jitter=0, detail=0).blob(0.2, "glow", (k * 0.8, 0.8, 0.1), jitter=0.02)


def artifact(b: Builder) -> None:
    b.tube(1.1, 0.9, 0.3, "stone2", n=8).tube(0.6, 0.45, 0.6, "stone", at=(0, 0.3, 0), n=8)
    b.tube(0.02, 0.4, 0.5, "gold", at=(0, 1.0, 0), n=6).tube(0.4, 0.0, 0.6, "gold", at=(0, 1.5, 0), n=6)


def ward(b: Builder) -> None:
    b.tube(0.35, 0.25, 0.2, "stone2", n=7).tube(0.07, 0.05, 0.7, "wood", at=(0, 0.2, 0), n=5).blob(0.18, "green", (0, 1.0, 0), jitter=0.02)


def jump_pad(b: Builder) -> None:
    b.tube(2.0, 1.85, 0.2, "dark_metal", n=12).ring(1.7, 0.3, 0.1, "glow", at=(0, 0.18, 0)).tube(0.95, 0.8, 0.2, "metal", at=(0, 0.2, 0), n=12)
    for i in range(3):
        b.box(0.9 - i * 0.2, 0.05, 0.16, "glow", at=(0, 0.4, 0.4 - i * 0.35))


def portal(b: Builder) -> None:
    b.tube(2.0, 1.8, 0.3, "stone2", n=10)
    for i in range(14):
        a = i / 14 * 2 * math.pi
        b.box(0.62, 0.75, 0.55, "stone" if i % 2 else "stone2", at=(math.sin(a) * 1.55, 1.75 + math.cos(a) * 1.55, 0), rot=(0, 0, -math.degrees(a)))
    b.tube(1.4, 1.4, 0.08, "magic", at=(0, 2.1, -0.04), rot=(90, 0, 0), n=14)


def heal(b: Builder) -> None:
    b.tube(1.8, 1.7, 0.55, "stone", n=10).tube(1.45, 1.45, 0.06, "glow", at=(0, 0.52, 0), n=10)
    b.tube(0.35, 0.25, 0.9, "stone2", at=(0, 0.5, 0), n=8).tube(0.25, 0.65, 0.25, "stone", at=(0, 1.35, 0), n=8)
    b.box(0.5, 0.16, 0.16, "green", at=(0, 1.95, 0)).box(0.16, 0.5, 0.16, "green", at=(0, 1.78, 0))


def loot(b: Builder) -> None:                       # chest
    b.box(1.1, 0.5, 0.75, "wood", at=(0, 0.02, 0)).tube(0.375, 0.375, 1.1, "wood", at=(-0.55, 0.52, 0), rot=(0, 0, -90), n=12)
    for x in (-0.45, 0.45):
        b.box(0.1, 0.55, 0.8, "gold", at=(x, 0, 0)).tube(0.4, 0.4, 0.1, "gold", at=(x - 0.05, 0.52, 0), rot=(0, 0, -90), n=12)
    b.box(0.2, 0.24, 0.1, "gold", at=(0, 0.42, 0.38))


def vehicle(b: Builder) -> None:                    # buggy
    b.box(1.7, 0.45, 3.6, "team", at=(0, 0.5, 0)).box(1.5, 0.35, 1.1, "team", at=(0, 0.95, 1.2), top=0.85)
    b.box(1.4, 0.2, 1.2, "black", at=(0, 0.95, -0.3)).box(1.4, 0.55, 0.15, "black", at=(0, 1.0, -0.95))
    for x in (-0.95, 0.95):
        for z in (-1.15, 1.2):
            b.tube(0.46, 0.46, 0.34, "black", at=(x - 0.17, 0.46, z), rot=(0, 0, -90), n=12)
            b.tube(0.2, 0.2, 0.36, "metal", at=(x - 0.18, 0.46, z), rot=(0, 0, -90), n=8)
        s = 0.7 if x > 0 else -0.7
        b.limb((s, 0.95, 0.55), (s, 1.85, 0.1), 0.05, 0.05, "dark_metal", 4).limb((s, 1.85, 0.1), (s, 1.0, -1.1), 0.05, 0.05, "dark_metal", 4)
        b.box(0.3, 0.16, 0.06, "gold", at=(s * 0.8, 1.0, 1.76))
    b.limb((-0.7, 1.85, 0.1), (0.7, 1.85, 0.1), 0.05, 0.05, "dark_metal", 4)


def supply_drop(b: Builder) -> None:
    b.box(1.8, 1.4, 1.8, "red", at=(0, 0.15, 0)).box(2.0, 0.15, 2.0, "dark_wood")
    b.box(0.25, 1.46, 1.86, "white", at=(0, 0.13, 0)).box(1.86, 1.46, 0.25, "white", at=(0, 0.13, 0))
    b.tube(0.12, 0.3, 0.5, "fire", at=(0, 1.6, 0), n=6)


def landing(b: Builder) -> None:
    b.tube(5.0, 4.9, 0.1, "dark_stone", n=20).ring(4.6, 0.4, 0.04, "white", at=(0, 0.1, 0), n=24)
    for x in (-1.1, 1.1):
        b.box(0.5, 0.04, 3.4, "white", at=(x, 0.1, 0))
    b.box(1.8, 0.04, 0.5, "white", at=(0, 0.1, 0))


def checkpoint(b: Builder) -> None:                 # a gate to drive or run through
    for x in (-4.8, 4.8):
        b.box(0.9, 0.4, 1.4, "dark_metal", at=(x, 0, 0)).tube(0.22, 0.18, 4.4, "metal", at=(x, 0.3, 0), n=8)
        b.tube(0.3, 0.0, 0.4, "gold", at=(x, 4.7, 0), n=6)
    b.box(9.6, 0.9, 0.25, "dark_metal", at=(0, 3.9, 0))
    for i in range(12):
        for j in range(2):
            b.box(0.8, 0.4, 0.3, "white" if (i + j) % 2 else "black", at=(-4.4 + i * 0.8, 3.95 + j * 0.4, 0))


def flag(b: Builder) -> None:
    b.tube(0.8, 0.6, 0.35, "stone2", n=8).tube(0.07, 0.05, 3.7, "metal", at=(0, 0.3, 0), n=6).blob(0.12, "gold", (0, 4.05, 0), jitter=0)
    b.box(0.95, 0.9, 0.05, "team", at=(0.52, 2.95, 0)).box(0.35, 0.6, 0.05, "team", at=(1.1, 3.05, 0.02))


def capture_point(b: Builder) -> None:
    b.tube(5.0, 4.8, 0.18, "stone2", n=20).ring(4.6, 0.45, 0.08, "team", at=(0, 0.16, 0), n=24)
    b.tube(1.2, 1.1, 0.12, "stone", at=(0, 0.16, 0), n=12).ring(0.95, 0.2, 0.06, "glow", at=(0, 0.26, 0), n=14)


def enemy_spawn(b: Builder) -> None:                # claws of stone around a glowing crack
    b.tube(2.0, 1.7, 0.2, "dark_stone", n=9).tube(1.3, 1.3, 0.06, "red", at=(0, 0.18, 0), n=9)
    for i in range(6):
        s, c = math.sin(i / 3 * math.pi), math.cos(i / 3 * math.pi)
        b.limb((s * 1.7, 0.1, c * 1.7), (s * 1.75, 1.7, c * 1.75), 0.28, 0.2, "dark_stone", 5)
        b.limb((s * 1.75, 1.7, c * 1.75), (s, 2.8, c), 0.2, 0.02, "dark_stone", 5)


def build_spot(b: Builder) -> None:
    b.tube(1.8, 1.65, 0.25, "stone2", n=8, turn=22.5).box(1.7, 0.1, 1.7, "stone", at=(0, 0.24, 0))
    b.box(1.0, 0.06, 0.22, "green", at=(0, 0.34, 0)).box(0.22, 0.06, 1.0, "green", at=(0, 0.34, 0))


def pickup(b: Builder) -> None:                     # a stand with something on it
    b.box(1.0, 0.75, 0.6, "dark_metal").box(1.1, 0.08, 0.7, "metal", at=(0, 0.75, 0)).box(0.9, 0.05, 0.08, "glow", at=(0, 0.4, 0.3))
    b.box(0.75, 0.1, 0.12, "black", at=(0, 0.95, 0)).box(0.14, 0.24, 0.1, "wood", at=(-0.2, 0.83, 0)).box(0.1, 0.18, 0.1, "black", at=(0.05, 0.83, 0))


def extraction(b: Builder) -> None:
    b.tube(4.0, 3.9, 0.12, "dark_metal", n=18).ring(3.7, 0.3, 0.05, "green", at=(0, 0.11, 0), n=22)
    for x in (-2.55, 2.55):
        for z in (-2.55, 2.55):
            b.tube(0.12, 0.1, 2.6, "metal", at=(x, 0.1, z), n=6).tube(0.22, 0.16, 0.35, "green", at=(x, 2.65, z), n=6)
    b.box(0.5, 0.05, 2.0, "white", at=(0, 0.12, -0.3)).box(1.4, 0.05, 0.5, "white", at=(0, 0.12, 0.9))


def ore(b: Builder) -> None:
    b.blob(1.1, "dark_stone", (0, 0.6, 0), squash=(1.1, 0.55, 1.0))
    for x, z, h, tilt in ((0, 0, 0.95, 5), (0.5, 0.3, 0.7, -25), (-0.45, 0.25, 0.75, 25), (0.1, -0.5, 0.6, 10)):
        b.tube(0.24, 0.05, h, "blue", at=(x, 0.7, z), rot=(0, 0, tilt), n=6)


def teleport_anchor(b: Builder) -> None:
    b.tube(0.8, 0.75, 0.06, "dark_metal", n=16).ring(0.68, 0.12, 0.04, "glow", at=(0, 0.05, 0), n=18)
    b.box(0.12, 0.03, 0.4, "glow", at=(0, 0.06, 0.1)).box(0.34, 0.03, 0.12, "glow", at=(0, 0.06, 0.22))


def climb_wall(b: Builder) -> None:                 # the holds are on the front (+Z)
    b.box(4.0, 4.0, 0.5, "stone", at=(0, 0, -0.2)).box(4.1, 0.2, 0.7, "plank", at=(0, 3.85, -0.2))
    colors = ("red", "blue", "gold", "green")
    for i in range(7):
        for j in range(4):
            b.box(0.24, 0.14, 0.2, colors[(i + j) % 4], at=(-1.5 + j + (0.25 if i % 2 else -0.15), 0.4 + i * 0.5, 0.12),
                  rot=(0, 0, (i * 37 + j * 53) % 40 - 20))


def target(b: Builder) -> None:
    b.box(0.7, 0.08, 0.5, "dark_metal").box(0.1, 0.75, 0.08, "wood", at=(0, 0.05, 0))
    for r, c, z in ((0.55, "red", 0.0), (0.4, "white", 0.04), (0.25, "red", 0.08), (0.1, "gold", 0.12)):
        b.tube(r, r, 0.05, c, at=(0, 1.25, z), rot=(90, 0, 0), n=14)


def prop(b: Builder) -> None:                       # prototype cube, 1 m
    b.box(1, 1, 1, "metal")
    for y in (-0.01, 0.93):
        b.box(1.04, 0.08, 1.04, "dummy", at=(0, y, 0))


MODELS: dict[str, tuple[str, str, Callable[[Builder], None]]] = {   # slug -> (kind, title, function)
    "tree-pine": ("tree", "Pine", tree_a), "tree-broad": ("tree", "Broad tree", tree_b), "tree-slim": ("tree", "Slim tree", tree_c),
    "tree-palm": ("tree", "Palm", palm), "cactus": ("tree", "Cactus", cactus),
    "dead-tree-a": ("dead_tree", "Dead tree", dead_tree_a), "dead-tree-b": ("dead_tree", "Broken trunk", dead_tree_b),
    "bush": ("bush", "Bush", bush_a), "tall-grass": ("bush", "Tall grass", bush_b), "flowers": ("flowers", "Flowers", flowers),
    "rock-a": ("rock", "Rock", rock_a), "rock-b": ("rock", "Rock pile", rock_b), "rock-c": ("rock", "Standing stone", rock_c),
    "cliff-a": ("cliff", "Cliff", cliff_a), "cliff-b": ("cliff", "Layered cliff", cliff_b),
    "grave-a": ("grave", "Gravestone", grave_a), "grave-b": ("grave", "Grave cross", grave_b), "statue": ("statue", "Statue", statue),
    "fence": ("fence", "Wooden fence", fence), "crate": ("crate", "Crate", crate), "crates": ("crate", "Stacked crates", crates),
    "barrel": ("crate", "Barrel", barrel), "ruin-arch": ("ruin", "Broken arch", ruin_a), "ruin-columns": ("ruin", "Columns", ruin_b),
    "house": ("building", "House", house_a), "house-tall": ("building", "Two-story house", house_b), "barn": ("building", "Barn", house_c),
    "lamp": ("lamp", "Lamp post", lamp), "brazier": ("brazier", "Brazier", brazier),
    "tower": ("tower", "Tower", tower), "inhibitor": ("inhibitor", "Inhibitor", inhibitor), "core": ("core", "Core", core),
    "spawn": ("spawn", "Spawn platform", spawn), "shop": ("shop", "Shop stall", shop),
    "camp": ("camp", "Creature camp", camp), "buff-camp": ("buff_camp", "Buff monster", buff_camp),
    "objective": ("objective", "Great beast", objective), "river-spirit": ("river_spirit", "River spirit", river_spirit),
    "artifact": ("artifact", "Relic", artifact), "ward": ("ward_spot", "Vision ward", ward),
    "jump-pad": ("jump_pad", "Jump pad", jump_pad), "portal": ("portal", "Portal", portal), "heal": ("heal", "Healing fountain", heal),
    "chest": ("loot", "Chest", loot), "buggy": ("vehicle", "Buggy", vehicle), "supply-drop": ("supply_drop", "Supply drop", supply_drop),
    "landing": ("landing", "Landing pad", landing), "dummy": ("dummy", "Mannequin (1.8 m)", dummy),
    "checkpoint": ("checkpoint", "Checkpoint gate", checkpoint), "flag": ("flag", "Flag", flag),
    "capture-point": ("capture_point", "Capture point", capture_point), "enemy-spawn": ("enemy_spawn", "Enemy spawn", enemy_spawn),
    "build-spot": ("build_spot", "Tower building spot", build_spot), "pickup": ("pickup", "Weapon stand", pickup),
    "extraction": ("extraction", "Extraction point", extraction), "ore": ("ore", "Ore", ore),
    "teleport-anchor": ("teleport_anchor", "Teleport anchor", teleport_anchor),
    "climb-wall": ("climb_wall", "Climbing wall", climb_wall), "target": ("target", "Shooting target", target),
    "training-dummy": ("dummy", "Training dummy", training_dummy), "cube": ("prop", "Prototype cube (1 m)", prop),
}
TEAM_MODELS = ("tower", "inhibitor", "core", "spawn", "shop", "buggy", "flag", "capture-point")
NATURE = ("tree-pine", "tree-broad", "tree-slim", "dead-tree-a", "dead-tree-b", "bush", "tall-grass", "rock-a", "rock-b", "rock-c",
          "cliff-a", "cliff-b", "house", "house-tall", "barn", "ruin-arch", "ruin-columns")


def build_model(name: str) -> trimesh.Trimesh:
    """`name`, or `name--skin`."""
    base, _, skin = name.partition("--")
    b = Builder(seed=sum(map(ord, base)))
    MODELS[base][2](b)
    return b.mesh(skin)


def all_names() -> list[str]:
    return [*MODELS, *(f"{n}--{s}" for s in ("blue", "red") for n in TEAM_MODELS),
            *(f"{n}--{s}" for s in ("snow", "dark", "dry") for n in NATURE)]
