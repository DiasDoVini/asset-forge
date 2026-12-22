"""Parallax layers (distant backgrounds / 2.5D) in deterministic pixel art, no AI.

Everything here repeats horizontally BY CONSTRUCTION: drawing happens on a `LayerCanvas` whose x axis is
circular (x modulo width), height profiles are sums of sines with an INTEGER number of cycles per
width and scattered details fall at positions modulo width. The seam (last column × 0) is,
therefore, equal to any internal boundary.

Parts:
    LayerCanvas        indexed canvas (locked palette, -1 = transparent) with circular x: rect, column,
                       silhouette, disc, ring, poly, put; image() -> binary alpha RGBA
    periodic_profile   periodic 1D profile (silhouette heights, band undulation)
    periodic_scatter   x positions scattered by seed, periodic (one per "slice" of the width)
    banded_gradient    vertical gradient by palette color bands (no dithering), optional wavy
                       and periodic border
    tile_x / composite / scroll_frames / stack_sheet / upscale
                       assembly of the review sheets (1x/2x stack, scroll, 2x seam)

Convention: (x, y) in IMAGE coordinates (y = 0 at the top), unlike `.meta`; the drawing functions
receive y from top to bottom because the background is thought of as "sky on top, ground below".
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np
from PIL import Image, ImageDraw

from forge_core.i18n import tr
from .palette import hex_to_rgb
from .spec import norm_hex

# assumed parallax speeds (fraction of the camera's displacement), from the web prototype:
# layer(FAR, .08, .04); layer(MID, .25, .12). The "near" layer is new: 0.5 x / 0.25 y.
DEFAULT_SPEEDS: dict[str, tuple[float, float]] = {"far": (0.08, 0.04), "mid": (0.25, 0.12), "near": (0.5, 0.25)}
VIEW = (640, 360)          # game camera: orthographic, 360 px high (orthographicSize 11.25 @ 16 PPU), 16:9


# ---------------------------------------------------------------- deterministic randomness

def rng(seed: int) -> np.random.Generator:
    """Seeded PCG64 generator: same seed = same numbers on any machine."""
    return np.random.default_rng(int(seed) & 0xFFFFFFFF)


def periodic_profile(width: int, seed: int, terms: Sequence[tuple[int, float]] = ((1, 0.5), (3, 0.3), (7, 0.2)),
                     ) -> np.ndarray:
    """1D profile (width,) in ~[-1, 1]: sum of sines with `k` INTEGER cycles per width (so the
    value at x = width is the same as at x = 0) and phase drawn by the seed. terms = ((k, amplitude), ...)."""
    r = rng(seed)
    x = np.arange(width, dtype=np.float64) / width
    out = np.zeros(width)
    total = sum(abs(a) for _, a in terms) or 1.0
    for k, a in terms:
        if int(k) != k or k < 1:
            raise ValueError(tr("k must be an integer ≥ 1 (cycles per width), got {k!r}", k=k))
        out += a * np.sin(2 * math.pi * (k * x + r.random()))
    return out / total


def periodic_scatter(width: int, count: int, seed: int, jitter: float = 0.8) -> list[int]:
    """`count` x positions in [0, width): one per slice of width/count, randomly shifted within
    the slice (jitter 0 = regular spacing). Periodic: the distance from the last to the first
    (through the seam) follows the same rule as the internal ones."""
    if count <= 0:
        return []
    r = rng(seed)
    slot = width / count
    out = []
    for i in range(count):
        off = (r.random() - 0.5) * jitter * slot
        out.append(int(math.floor(i * slot + slot / 2 + off)) % width)
    return out


def banded_gradient(height: int, width: int, stops: Sequence[tuple[int, int]], wobble: np.ndarray | None = None,
                    ) -> np.ndarray:
    """Vertical gradient by bands: stops = [(y_start, color_index), ...] in increasing y order.
    Each band goes from its y to the next stop. `wobble` (width,) shifts the boundaries per column
    (integer, in px; use periodic_profile to keep the seam). Returns indices (height, width)."""
    ys = np.arange(height)[:, None]
    shift = np.zeros(width, dtype=np.int64) if wobble is None else np.round(wobble).astype(np.int64)
    out = np.full((height, width), stops[0][1], dtype=np.int16)
    for y0, ci in stops[1:]:
        out[ys >= (y0 + shift)[None, :]] = ci
    return out


# ---------------------------------------------------------------- canvas with circular x

class LayerCanvas:
    """Indexed canvas in the layer's palette. Index -1 = transparent. Every x is taken modulo the width,
    so any shape crossing the right edge continues on the left (seamless repetition)."""

    def __init__(self, width: int, height: int, colors: Sequence[str], fill: str | None = None):
        self.width, self.height = int(width), int(height)
        self.colors: list[str] = [norm_hex(c) for c in colors]
        self._index = {c: i for i, c in enumerate(self.colors)}
        self.idx = np.full((self.height, self.width), -1, dtype=np.int16)
        if fill is not None:
            self.idx[:] = self.ci(fill)

    def ci(self, color: str | int) -> int:
        """Color index (accepts a direct index). A color outside the layer's palette raises KeyError."""
        if isinstance(color, (int, np.integer)):
            return int(color)
        c = norm_hex(color)
        if c not in self._index:
            raise KeyError(tr("color {c} outside the layer's palette: {colors}", c=c, colors=self.colors))
        return self._index[c]

    # ---- primitives (y from top to bottom; circular x)
    def put(self, x: int, y: int, color: str | int) -> None:
        if 0 <= y < self.height:
            self.idx[y, int(x) % self.width] = self.ci(color)

    def column(self, x: int, y0: int, y1: int, color: str | int) -> None:
        """Paints column x from y0 to y1 (inclusive), clipped to the height."""
        a, b = max(0, int(min(y0, y1))), min(self.height - 1, int(max(y0, y1)))
        if a <= b:
            self.idx[a:b + 1, int(x) % self.width] = self.ci(color)

    def rect(self, x: int, y: int, w: int, h: int, color: str | int) -> None:
        if w <= 0 or h <= 0:
            return
        y0, y1 = max(0, int(y)), min(self.height, int(y + h))
        if y0 >= y1:
            return
        cols = (np.arange(int(x), int(x) + int(w)) % self.width)
        self.idx[y0:y1][:, cols] = self.ci(color)

    def silhouette(self, tops: np.ndarray, color: str | int, bottom: int | None = None) -> None:
        """Fills each column x from tops[x] to `bottom` (default: the end of the canvas). tops with the canvas width."""
        c = self.ci(color)
        ys = np.arange(self.height)[:, None]
        t = np.round(np.asarray(tops)).astype(np.int64)[None, :]
        m = ys >= t
        if bottom is not None:
            m &= ys <= bottom
        self.idx[m] = c

    def disc(self, cx: float, cy: float, r: float, color: str | int, only: Iterable[str | int] | None = None) -> None:
        """Disc of radius r (center at pixel + 0.5). only = repaints only pixels of these colors (halo over the sky)."""
        self._region(lambda dx, dy: dx * dx + dy * dy <= r * r, cx, cy, r, color, only)

    def ring(self, cx: float, cy: float, r_out: float, r_in: float, color: str | int,
             only: Iterable[str | int] | None = None) -> None:
        self._region(lambda dx, dy: r_in * r_in < dx * dx + dy * dy <= r_out * r_out, cx, cy, r_out, color, only)

    def ellipse(self, cx: float, cy: float, rx: float, ry: float, color: str | int,
                only: Iterable[str | int] | None = None) -> None:
        self._region(lambda dx, dy: (dx / rx) ** 2 + (dy / ry) ** 2 <= 1.0, cx, cy, max(rx, ry), color, only)

    def _region(self, inside, cx, cy, r, color, only) -> None:
        c = self.ci(color)
        allow = None if only is None else {self.ci(o) for o in only}
        x0, x1 = int(math.floor(cx - r - 1)), int(math.ceil(cx + r + 1))
        y0, y1 = max(0, int(math.floor(cy - r - 1))), min(self.height, int(math.ceil(cy + r + 1)))
        for y in range(y0, y1):
            for x in range(x0, x1 + 1):
                if inside(x + 0.5 - cx, y + 0.5 - cy):
                    xx = x % self.width
                    if allow is None or int(self.idx[y, xx]) in allow:
                        self.idx[y, xx] = c

    def poly(self, pts: Sequence[tuple[float, float]], color: str | int) -> None:
        """Filled polygon (even-odd rule, pixel center), with circular x."""
        c = self.ci(color)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        bx0, bx1 = int(math.floor(min(xs))), int(math.ceil(max(xs)))
        by0, by1 = max(0, int(math.floor(min(ys)))), min(self.height, int(math.ceil(max(ys))) + 1)
        n = len(pts)
        for y in range(by0, by1):
            py = y + 0.5
            nodes = []
            for i in range(n):
                (xa, ya), (xb, yb) = pts[i], pts[(i + 1) % n]
                if (ya <= py < yb) or (yb <= py < ya):
                    nodes.append(xa + (py - ya) / (yb - ya) * (xb - xa))
            nodes.sort()
            for a, b in zip(nodes[0::2], nodes[1::2]):
                for x in range(max(bx0, int(math.ceil(a - 0.5))), min(bx1, int(math.floor(b - 0.5))) + 1):
                    self.idx[y, x % self.width] = c

    def paint_mask(self, mask: np.ndarray, color: str | int) -> None:
        self.idx[mask] = self.ci(color)

    def replace(self, old: str | int, new: str | int, mask: np.ndarray | None = None) -> None:
        m = self.idx == self.ci(old)
        if mask is not None:
            m &= mask
        self.idx[m] = self.ci(new)

    def image(self) -> Image.Image:
        """Binary alpha RGBA (0 or 255)."""
        lut = np.zeros((len(self.colors) + 1, 4), np.uint8)
        for i, c in enumerate(self.colors):
            lut[i, :3] = hex_to_rgb(c)
            lut[i, 3] = 255
        arr = lut[np.where(self.idx < 0, len(self.colors), self.idx)]
        return Image.fromarray(arr, "RGBA")

    def used_colors(self) -> list[str]:
        return [self.colors[i] for i in sorted(set(int(v) for v in np.unique(self.idx)) - {-1})]


# ---------------------------------------------------------------- assembly / sheets

def _rgba(img: Image.Image) -> Image.Image:
    return img if img.mode == "RGBA" else img.convert("RGBA")


def upscale(img: Image.Image, k: int) -> Image.Image:
    """Integer enlargement by nearest neighbor (for review only; the game's PNG is not enlarged)."""
    return img if k == 1 else img.resize((img.width * k, img.height * k), Image.Resampling.NEAREST)


def tile_x(img: Image.Image, n: int = 2) -> Image.Image:
    """The layer repeated n times side by side (seam proof)."""
    img = _rgba(img)
    out = Image.new("RGBA", (img.width * n, img.height))
    for i in range(n):
        out.paste(img, (i * img.width, 0))
    return out


def shift_x(img: Image.Image, dx: int) -> Image.Image:
    """Shifts with wraparound (like the camera scrolling over the repeated layer): pixel x goes to x + dx."""
    arr = np.asarray(_rgba(img))
    return Image.fromarray(np.roll(arr, int(dx), axis=1), "RGBA")


def composite(layers: Sequence[Image.Image], offsets: Sequence[int] | None = None, background: str = "#0b0a12",
              size: tuple[int, int] | None = None) -> Image.Image:
    """Stacks from the most distant (first) to the nearest. offsets[i] = x displacement (wrapping) of
    layer i; size crops the camera window (default: the size of the first layer)."""
    w, h = size or layers[0].size
    out = Image.new("RGBA", (w, h), hex_to_rgb(background) + (255,))
    for i, lay in enumerate(layers):
        dx = (offsets[i] if offsets else 0)
        lay = shift_x(lay, dx)
        if lay.width < w:
            lay = tile_x(lay, -(-w // lay.width))
        out.alpha_composite(lay.crop((0, 0, w, h)))
    return out


def scroll_offsets(camera_x: float, speeds: Sequence[float]) -> list[int]:
    """Displacement of each layer for the camera at camera_x (world px): -round(x × speed)."""
    return [-int(round(camera_x * s)) for s in speeds]


def scroll_frames(layers: Sequence[Image.Image], speeds: Sequence[float], camera_xs: Sequence[float],
                  foreground: Image.Image | None = None, background: str = "#0b0a12") -> list[Image.Image]:
    """Frames of the scroll simulation: for each camera x, the layers shifted by their
    speed; `foreground` (game scene, speed 1) on top, also shifted."""
    frames = []
    for cx in camera_xs:
        offs = scroll_offsets(cx, speeds)
        f = composite(layers, offs, background)
        if foreground is not None:
            fg = shift_x(foreground, -int(round(cx)))
            f.alpha_composite(fg.crop((0, 0, f.width, f.height)))
        frames.append(f)
    return frames


def save_gif(frames: Sequence[Image.Image], path, ms: int = 120, scale: int = 1) -> None:
    """Looping GIF (exact palette: the art has few colors, no dithering)."""
    fr = [upscale(f.convert("RGB"), scale) for f in frames]
    pal = [f.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for f in fr]
    pal[0].save(path, save_all=True, append_images=pal[1:], duration=ms, loop=0, optimize=False, disposal=1)


def ascii_text(s: str) -> str:
    """Strips accents (PIL's default font has no glyphs for them): accented letters -> plain letters."""
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).encode(
        "ascii", "replace").decode("ascii")


def labeled(img: Image.Image, label: str, bg: str = "#1a1830", fg: str = "#cdc9df", pad: int = 4) -> Image.Image:
    """Image with a title strip on top (text in PIL's default font)."""
    img = _rgba(img)
    out = Image.new("RGBA", (img.width, img.height + 14 + pad), hex_to_rgb(bg) + (255,))
    ImageDraw.Draw(out).text((pad, 2), ascii_text(label), fill=hex_to_rgb(fg))
    out.alpha_composite(img, (0, 14 + pad))
    return out


def stack_vertical(images: Sequence[Image.Image], gap: int = 6, bg: str = "#1a1830") -> Image.Image:
    w = max(i.width for i in images)
    h = sum(i.height for i in images) + gap * (len(images) - 1)
    out = Image.new("RGBA", (w, h), hex_to_rgb(bg) + (255,))
    y = 0
    for i in images:
        out.alpha_composite(_rgba(i), (0, y))
        y += i.height + gap
    return out


def stack_horizontal(images: Sequence[Image.Image], gap: int = 6, bg: str = "#1a1830") -> Image.Image:
    w = sum(i.width for i in images) + gap * (len(images) - 1)
    h = max(i.height for i in images)
    out = Image.new("RGBA", (w, h), hex_to_rgb(bg) + (255,))
    x = 0
    for i in images:
        out.alpha_composite(_rgba(i), (x, 0))
        x += i.width + gap
    return out


def seam_marks(img: Image.Image, xs: Sequence[int], color: str = "#e8b45a", tick: int = 6) -> Image.Image:
    """Margin above and below with marks at columns xs (where the seam is), without painting over the art."""
    img = _rgba(img)
    out = Image.new("RGBA", (img.width, img.height + 2 * tick), (0x1a, 0x18, 0x30, 255))
    out.alpha_composite(img, (0, tick))
    d = ImageDraw.Draw(out)
    for x in xs:
        d.line([(x, 0), (x, tick - 2)], fill=hex_to_rgb(color), width=1)
        d.line([(x, img.height + tick + 1), (x, img.height + 2 * tick - 1)], fill=hex_to_rgb(color), width=1)
    return out


def stack_sheet(layers: Sequence[Image.Image], names: Sequence[str], background: str = "#0b0a12") -> Image.Image:
    """Stack sheet: each layer alone (the transparent one over the dark background) and the stack
    composed at 1x; the 2x goes in a separate sheet (it is large)."""
    parts = [labeled(composite([lay], None, background), f"{n} (1x)") for lay, n in zip(layers, names)]
    parts.append(labeled(composite(list(layers), None, background), tr("composite stack (1x)")))
    return stack_vertical(parts)
