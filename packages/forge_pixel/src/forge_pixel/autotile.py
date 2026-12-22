"""Autotile: the 16 edge variants of a base tile, test map and atlas.

Mask convention (4-bit cardinal bitmask, same as acceptance §B "up, right, down, left"):

    bit 1 (UP)    = the UP neighbor is solid
    bit 2 (RIGHT) = the RIGHT neighbor is solid
    bit 4 (DOWN)  = the DOWN neighbor is solid
    bit 8 (LEFT)  = the LEFT neighbor is solid

    mask 15 = surrounded on all 4 sides = the base tile (no exposed edge)
    mask 14 = only the top exposed (right+down+left solid) = `<mat>_top`
    mask  6 = top and left exposed (right+down solid)      = `<mat>_top_l`
    mask 12 = top and right exposed (down+left solid)      = `<mat>_top_r`
    mask  0 = isolated block (all 4 sides exposed)

An "exposed" side (bit 0) touches air and gets the `edge_style` edge treatment:
the top gets the crust (grass/moss/moonlight, with hanging tips), the sides and bottom get the
darkened rim, and the corners (two exposed sides that meet) are rounded/cut.
Solid sides stay equal to the base tile: so the column/row where two solids join is the same
seam as the base itself (seamless repetition). Everything depends only on (x, y, seed): deterministic.

File names: `<prefix>_mNN_v01.png` (NN = mask with 2 digits) and the game's minimal set
(`minimal_set`): `<mat>_top`, `<mat>_top_l`, `<mat>_top_r`, `<mat>_top_b`. In the current game `_top_b` is the
**variation b** of the top (shorter grass with little flowers), not "top+bottom"; see MINIMAL_MASKS.

Atlas coordinates: rectangles [x, y, w, h] with origin at the image's TOP left corner.

Tile size: any square with side ≥ MIN_TILE (16 px is the historical default; the 11 px blocks of
spec-blocos-11px.md use the same algorithms). The size always comes from the base tile itself; the 11 px
edge styles have their own presets (`grass11`, `stone11`, `brick11`, see `edge_preset_for_size`).

Block shapes (`shape_mask`): full, slope "\\" and "/", peak and half-block, with the 1 px stair of the
hypotenuse defined here (validators' check_shape compares the alpha with these masks).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from forge_core.i18n import tr
from .palette import hex_to_rgb, js_round, rgb_to_hex, rgb_to_oklab
from .raster import to_image, to_rgba
from .spec import norm_hex

UP, RIGHT, DOWN, LEFT = 1, 2, 4, 8
ALL_MASKS: tuple[int, ...] = tuple(range(16))
BASE_MASK = 15
TILE = 16          # default size (16 px tiles already delivered)
TILE11 = 11        # 11 px blocks (World.T = 11)
MIN_TILE = 10      # minimum side: crust, tips and rim need a core
PPU = 16
# half-block: bottom rows filled (spec-blocos-11px.md §5: "half = rows 5 to 10" -> 6 of 11);
# for other sizes, half rounded up
HALF_ROWS: dict[int, int] = {11: 6}

# minimal set used by the game today: name -> (mask, variation). `top_b` = "b" variation of the top.
MINIMAL_MASKS: dict[str, tuple[int, int]] = {
    "top": (UP ^ 15, 0),            # 14
    "top_l": (RIGHT | DOWN, 0),     # 6
    "top_r": (DOWN | LEFT, 0),      # 12
    "top_b": (UP ^ 15, 1),          # 14, variation b
}


def mask_name(mask: int) -> str:
    """'m00'..'m15'."""
    return f"m{int(mask):02d}"


def exposed(mask: int) -> dict[str, bool]:
    """Sides of a mask exposed to air (bit 0)."""
    return {"up": not mask & UP, "right": not mask & RIGHT, "down": not mask & DOWN, "left": not mask & LEFT}


def describe_mask(mask: int) -> str:
    ex = [k for k, v in exposed(mask).items() if v]
    return tr("base (enclosed)") if not ex else tr("exposed: ") + ", ".join(ex)


# ---------------------------------------------------------------- block shapes

def half_rows(size: int) -> int:
    """Half-block height in px (11 -> 6: rows 5 to 10)."""
    return HALF_ROWS.get(int(size), (int(size) + 1) // 2)


def shape_mask(shape: str, size: int = TILE11) -> np.ndarray:
    """Canonical mask (rows, columns) of bool, True = solid; row 0 = top, column 0 = left.

    full        everything solid;
    slope_down  "\\": right angle at the bottom left; column x has height size - x (x=0 full, x=size-1
                1 px); solid if y >= x. The hypotenuse is the regular 1 px stair of the (0,0)-(n-1,n-1) diagonal;
    slope_up    "/": the mirror; solid if y >= (size-1) - x;
    peak        triangle with the apex at the top of the center column and the full base: column x has height
                size - 2·|x - c| (c = (size-1)/2), 2 px high stair per column; for 11 px the
                heights are 1, 3, 5, 7, 9, 11, 9, 7, 5, 3, 1 (symmetric around column 5);
    half        the bottom `half_rows(size)` rows (11 px: rows 5 to 10)."""
    n = int(size)
    y, x = np.mgrid[0:n, 0:n]
    if shape == "full":
        return np.ones((n, n), bool)
    if shape == "slope_down":
        return y >= x
    if shape == "slope_up":
        return y >= (n - 1) - x
    if shape == "peak":
        c = (n - 1) / 2
        return y >= np.ceil(2 * np.abs(x - c)).astype(int)
    if shape == "half":
        return y >= n - half_rows(n)
    raise KeyError(tr("unknown shape: {shape!r} (use full, slope_down, slope_up, peak, half)", shape=shape))


def shape_surface(shape: str, size: int = TILE11) -> np.ndarray:
    """Solid pixels of the shape's exposed edge (touching air above or diagonally): where the
    top crust/highlight goes. 4-neighborhood against the air above, to the left (slope_up/peak) or to the right
    (slope_down/peak); edges that touch a block (base, straight side) don't count."""
    m = shape_mask(shape, size)
    air = ~m
    # the topmost pixel of each column touches the air above (in full, row 0: exposed top)
    top = m & (np.cumsum(m, axis=0) == 1)
    left = np.zeros_like(m)
    left[:, 1:] = air[:, :-1]
    right = np.zeros_like(m)
    right[:, :-1] = air[:, 1:]
    return top | (m & (left | right))


# ---------------------------------------------------------------- edge style

class EdgeStyle(BaseModel):
    """Treatment of exposed edges. Colors in #rrggbb; lists by depth (0 = touching air).

    top_rows:   top crust, one list of colors per row (each pixel's color is picked by x from the row's
                list). E.g. grass: [["#b6c97a", "#9aae63", "#9aae63"], ["#86965a"], ["#86965a", "#74854b"]].
    top_drip:   hanging tips below the crust (colors from the top to the end of the tip); top_drip_max = 0..n px.
    top_lip:    1 px color right below the crust/tips (cut shadow), optional.
    top_accent: detail colors over the 1st row (flowers, sparkle), with probability top_accent_rate
                (only in columns 2..13: the joint between two tops stays equal).
    side_wrap:  how far the top crust goes down the exposed sides: width per row from the top
                (e.g. [2, 2, 2, 1, 1, 1, 1]); the color follows top_rows by distance to the exposed side.
    side_shade: side rim, darkening factor per column (from the edge inward); the color becomes the
                palette color closest to the darkened tone, among the darkest ones (`shade_toward`).
                side_width (optional) limits the width.
    bottom_shade: bottom rim, factor per row (from the edge inward; the width is the list's size).
    side_rows / bottom_rows: fixed colors by depth instead of darkening (optional).
    variants:   per-variation field overrides (variant=1 uses variants[0]...), same surface.
    corner:     "round" = opaque rounded corner (the corner pixel becomes corner_color at the top corners,
                and the darker rim at the bottom ones);
                "cut" = cuts the corner to transparent (radius corner_radius, dx+dy < radius);
                "none" = square corner. Only where TWO exposed sides meet.
    """

    model_config = ConfigDict(extra="forbid")

    top_rows: list[list[str]] = Field(default_factory=list)
    top_drip: list[str] = Field(default_factory=list)
    top_drip_max: int = 0
    top_lip: str | None = None
    top_accent: list[str] = Field(default_factory=list)
    top_accent_rate: float = 0.0
    side_wrap: list[int] = Field(default_factory=list)
    side_shade: list[float] = Field(default_factory=lambda: [0.80])
    side_width: int | None = None
    side_rows: list[list[str]] = Field(default_factory=list)
    bottom_shade: list[float] = Field(default_factory=lambda: [0.70, 0.85])
    bottom_rows: list[list[str]] = Field(default_factory=list)
    corner: str = "round"
    corner_radius: int = 2
    corner_color: str | None = None
    # per-variation overrides (variant 1 = 1st item): e.g. `_top_b` with flowers and shorter grass
    variants: list[dict[str, Any]] = Field(default_factory=list)

    def for_variant(self, variant: int) -> "EdgeStyle":
        if variant <= 0 or variant > len(self.variants):
            return self
        return EdgeStyle.model_validate({**self.model_dump(exclude={"variants"}), **self.variants[variant - 1]})

    @classmethod
    def coerce(cls, v: "EdgeStyle | dict[str, Any] | str | None") -> "EdgeStyle":
        if isinstance(v, EdgeStyle):
            return v
        if v is None:
            return cls()
        if isinstance(v, str):
            if v not in EDGE_PRESETS:
                raise KeyError(tr("unknown edge style: {v!r}. Available: {EDGE_PRESETS}", v=v, EDGE_PRESETS=sorted(EDGE_PRESETS)))
            return cls.model_validate(EDGE_PRESETS[v])
        d = dict(v)
        base = d.pop("preset", None)
        if base:
            d = {**EDGE_PRESETS[base], **d}
        return cls.model_validate(d)

    def colors(self) -> set[str]:
        out: set[str] = set()
        for rows in (self.top_rows, self.side_rows, self.bottom_rows):
            for r in rows:
                out |= {norm_hex(c) for c in r}
        out |= {norm_hex(c) for c in [*self.top_drip, *self.top_accent]}
        for c in (self.top_lip, self.corner_color):
            if c:
                out.add(norm_hex(c))
        return out


# reference presets (tile/dirt, tile/stone, tile/brick palettes from paletas.json)
EDGE_PRESETS: dict[str, dict[str, Any]] = {
    "grass": {
        "top_rows": [["#9aae63", "#9aae63", "#b6c97a"], ["#86965a", "#9aae63"], ["#86965a", "#66753f"]],
        "top_drip": ["#66753f", "#66753f", "#4d5b2f"], "top_drip_max": 3, "top_lip": "#3a261a",
        "side_wrap": [3, 3, 2, 2, 1, 1, 1], "side_shade": [0.80], "bottom_shade": [0.72, 0.88],
        "corner": "round", "corner_color": "#4d5b2f",
        # _top_b: shorter, smoother grass, with sparse light tufts (no gold: gold is only for souls/rewards)
        "variants": [{"top_rows": [["#9aae63", "#9aae63", "#86965a"], ["#86965a", "#9aae63"], ["#66753f", "#86965a"]],
                      "top_drip_max": 1, "top_accent": ["#b6c97a"], "top_accent_rate": 0.3}],
    },
    "stone": {
        "top_rows": [["#5a5d7a", "#4b4d65", "#4b4d65"], ["#45475c", "#4b4d65"]],
        "top_lip": None, "side_wrap": [2, 1, 1], "side_shade": [0.80], "bottom_shade": [0.72, 0.86],
        "corner": "round", "corner_color": "#272836",
    },
    "brick": {
        "top_rows": [["#b02a44"], ["#7e1a2f"], ["#7e1a2f"], ["#4e0f1d"]],
        "side_wrap": [], "side_shade": [0.80], "bottom_shade": [0.75],
        "corner": "none",
    },
    # ---- 11 px blocks: the same colors, shallower crust/rim (1 px border + 9x9 core; at most
    # 1 px of light edge). The grass has 2 rows + tips of up to 2 px; it goes down 2 px along the exposed sides.
    "grass11": {
        "top_rows": [["#9aae63", "#9aae63", "#b6c97a"], ["#86965a", "#66753f"]],
        "top_drip": ["#66753f", "#4d5b2f"], "top_drip_max": 2, "top_lip": "#3a261a",
        "side_wrap": [2, 2, 1, 1], "side_shade": [0.80], "bottom_shade": [0.72],
        "corner": "round", "corner_color": "#4d5b2f",
        "variants": [{"top_rows": [["#9aae63", "#9aae63", "#86965a"], ["#86965a", "#66753f"]],
                      "top_drip_max": 1, "top_accent": ["#b6c97a"], "top_accent_rate": 0.3}],
    },
    "stone11": {
        # 1 row of light corner (the same mix as the 16 px top: #5a5d7a with #4b4d65)
        "top_rows": [["#5a5d7a", "#4b4d65", "#4b4d65"]],
        "top_lip": None, "side_wrap": [1, 1], "side_shade": [0.80], "bottom_shade": [0.72],
        "corner": "round", "corner_color": "#272836",
    },
    "brick11": {
        "top_rows": [["#b02a44"], ["#7e1a2f"], ["#4e0f1d"]],
        "side_wrap": [], "side_shade": [0.80], "bottom_shade": [0.75],
        "corner": "none",
    },
}


def edge_preset_for_size(name: str, size: int) -> str:
    """Edge preset suited to the tile size: 'grass' on an 11 px base becomes 'grass11' (if it exists)."""
    if size != TILE and not name.endswith(str(size)) and f"{name}{size}" in EDGE_PRESETS:
        return f"{name}{size}"
    return name


# ---------------------------------------------------------------- color utilities

def _hash(x: int, y: int, s: int) -> int:
    """Same hash as art/tools/gen-world.js (32 bits, deterministic)."""
    def imul(a: int, b: int) -> int:
        return ((a & 0xFFFFFFFF) * (b & 0xFFFFFFFF)) & 0xFFFFFFFF

    h = imul(x, 73856093) ^ imul(y, 19349663) ^ imul(s, 83492791)
    h ^= h >> 13
    h = imul(h, 1274126177)
    return ((h ^ (h >> 16)) & 0xFFFFFFFF) & 0x7FFFFFFF


def shade_toward(color: str, palette: Iterable[str], factor: float) -> str:
    """Palette color closest (OKLab) to `darken(color, factor)`, among those strictly darker
    than `color` (factor < 1) or lighter (factor > 1). No candidate: the color itself."""
    c = norm_hex(color)
    rgb = np.array(hex_to_rgb(c), dtype=np.float64)
    target = np.clip(js_round(rgb * factor), 0, 255)
    L0 = rgb_to_oklab(rgb)[0]
    cands = sorted({norm_hex(p) for p in palette})
    if not cands:
        return rgb_to_hex(target.astype(int))
    labs = rgb_to_oklab(np.array([hex_to_rgb(p) for p in cands], dtype=np.float64))
    ok = labs[:, 0] < L0 - 1e-6 if factor < 1 else labs[:, 0] > L0 + 1e-6
    if not ok.any():
        return c
    t = rgb_to_oklab(target)
    d = np.linalg.norm(labs - t, axis=1)
    d[~ok] = np.inf
    return cands[int(np.argmin(d))]


def _pick(colors: Sequence[str], x: int, y: int, seed: int) -> str:
    return colors[_hash(x, y, seed) % len(colors)]


def _drip_profile(n: int, max_drip: int, seed: int) -> list[int]:
    """Length of the tips per column (0..max), periodic: col n-1 and col 0 differ by at most 1 px
    (the tip doesn't "break" at the joint between two tops)."""
    if max_drip <= 0:
        return [0] * n
    prof = [_hash(x, 91, seed) % (max_drip + 1) for x in range(n)]
    # no isolated 2 px tip between neighbors of 0: becomes 1 (drop shape, not needle)
    for x in range(n):
        lft, rgt = prof[(x - 1) % n], prof[(x + 1) % n]
        if prof[x] >= 2 and lft == 0 and rgt == 0:
            prof[x] = 1
    if abs(prof[-1] - prof[0]) > 1:
        prof[-1] = prof[0] + (1 if prof[-1] > prof[0] else -1)
    return prof


# ---------------------------------------------------------------- generating the 16 variants

def tile_size_of(img: Image.Image | np.ndarray) -> int:
    """Tile side (square, ≥ MIN_TILE); ValueError if it isn't a tile."""
    a = to_rgba(img)
    h, w = a.shape[:2]
    if h != w or w < MIN_TILE:
        raise ValueError(tr("the tile must be square with side ≥ {MIN_TILE} px, e.g. {TILE}x{TILE2} or "
                            "{TILE11}x{TILE112} (got {w}x{h})", MIN_TILE=MIN_TILE, TILE=TILE, TILE2=TILE, TILE11=TILE11, TILE112=TILE11, w=w, h=h))
    return w


def _base_rgba(base: Image.Image | np.ndarray) -> np.ndarray:
    arr = to_rgba(base)
    tile_size_of(arr)
    return arr


def _set(arr: np.ndarray, x: int, y: int, color: str) -> None:
    arr[y, x, :3] = hex_to_rgb(color)
    arr[y, x, 3] = 255


def make_variant(base: Image.Image | np.ndarray, mask: int, edge_style: EdgeStyle | dict[str, Any] | str,
                 palette: Iterable[str] | None = None, seed: int = 1, variant: int = 0) -> Image.Image:
    """One variant (mask 0..15) of the base tile. `variant` > 0 changes only the top's details (tips,
    flowers) keeping the surface line — for `_top_b`."""
    st = EdgeStyle.coerce(edge_style).for_variant(variant)
    src = _base_rgba(base)
    arr = src.copy()
    # the rim darkens only to colors the set already uses (the base's + the style's): the number of colors of the
    # variants doesn't exceed base + style. `palette` (locked group list) filters the candidates.
    own = {rgb_to_hex(c) for c in src[src[..., 3] > 0][:, :3]} | st.colors()
    allowed = {norm_hex(c) for c in (palette or [])}
    pal = sorted(own & allowed if allowed and own & allowed else own)
    ex = exposed(mask)
    n = src.shape[0]                     # 16 or 11 (the size comes from the base itself)
    s_detail = seed + 7919 * variant

    def shade(x: int, y: int, f: float) -> None:
        if arr[y, x, 3] == 0:
            return
        c = rgb_to_hex(src[y, x, :3])
        _set(arr, x, y, shade_toward(c, pal, f))

    # 1) base: bottom rim
    if ex["down"]:
        for d in range(max(len(st.bottom_rows), len(st.bottom_shade))):
            y = n - 1 - d
            for x in range(n):
                if st.bottom_rows and d < len(st.bottom_rows):
                    _set(arr, x, y, _pick(st.bottom_rows[d], x, y, seed + 3))
                elif d < len(st.bottom_shade):
                    shade(x, y, st.bottom_shade[d])
    # 2) sides: darkened rim (on all rows; the top overwrites later)
    width = st.side_width if st.side_width is not None else max(len(st.side_shade), len(st.side_rows))
    for side in ("left", "right"):
        if not ex[side]:
            continue
        for d in range(width):
            x = d if side == "left" else n - 1 - d
            for y in range(n):
                if st.side_rows and d < len(st.side_rows):
                    _set(arr, x, y, _pick(st.side_rows[d], x, y, seed + 5))
                elif d < len(st.side_shade):
                    f = st.side_shade[d]
                    if ex["down"] and y >= n - len(st.bottom_shade):   # bottom corner: darkens more
                        f *= st.bottom_shade[min(n - 1 - y, len(st.bottom_shade) - 1)]
                    # the rim starts from the base (not from what the base already darkened) to stay equal along the whole column
                    if arr[y, x, 3]:
                        c = rgb_to_hex(src[y, x, :3])
                        _set(arr, x, y, shade_toward(c, pal, f))
    # 3) top: crust + tips + cut shadow; goes down the exposed sides (side_wrap)
    if ex["up"] and st.top_rows:
        depth = len(st.top_rows)
        drip = _drip_profile(n, st.top_drip_max, s_detail)
        for x in range(n):
            for d in range(depth):
                _set(arr, x, d, _pick(st.top_rows[d], x, d, seed + 11 + d))
            k = drip[x]
            for j in range(k):
                c = st.top_drip[min(j, len(st.top_drip) - 1)] if st.top_drip else st.top_rows[-1][0]
                if j == k - 1 and st.top_drip:
                    c = st.top_drip[-1]
                _set(arr, x, depth + j, c)
            if st.top_lip and depth + k < n:
                # cut shadow only where there is a short tip (gives volume without becoming a straight band)
                if k < st.top_drip_max or st.top_drip_max == 0:
                    if _hash(x, 97, s_detail) % 3 != 0:
                        _set(arr, x, depth + k, st.top_lip)
            if 2 <= x < n - 2 and st.top_accent and st.top_accent_rate > 0 and _hash(x, 0, s_detail + 13) % 1000 < st.top_accent_rate * 1000:
                _set(arr, x, 0, _pick(st.top_accent, x, 0, s_detail + 17))
        for side in ("left", "right"):
            if not ex[side]:
                continue
            for y, w in enumerate(st.side_wrap):
                if y >= n:
                    break
                for d in range(w):
                    x = d if side == "left" else n - 1 - d
                    row = st.top_rows[min(d, depth - 1)]
                    _set(arr, x, y, _pick(row, x, y, seed + 23 + d))
            # descent tip: the tips' final color right below the last row with crust
            yw = len(st.side_wrap)
            if st.side_wrap and st.top_drip and yw < n:
                x = 0 if side == "left" else n - 1
                _set(arr, x, yw, st.top_drip[-1])
    # 4) corners: only where two exposed sides meet
    corners = {(0, 0): ("up", "left"), (n - 1, 0): ("up", "right"),
               (0, n - 1): ("down", "left"), (n - 1, n - 1): ("down", "right")}
    r = max(1, st.corner_radius)
    for (cx, cy), (a, b) in corners.items():
        if not (ex[a] and ex[b]) or st.corner == "none":
            continue
        for dy in range(r):
            for dx in range(r):
                if dx + dy >= r:
                    continue
                x = cx + dx if cx == 0 else cx - dx
                y = cy + dy if cy == 0 else cy - dy
                if st.corner == "cut" and (dx + dy < r - 1 or r == 1):
                    arr[y, x] = 0
                elif st.corner == "round" and dx + dy == 0:
                    # top corner: crust shadow color; bottom corner: the rim, even darker
                    col = (st.corner_color if a == "up" and st.corner_color else
                           shade_toward(rgb_to_hex(arr[y, x, :3]), pal, 0.75))
                    _set(arr, x, y, col)
                elif st.corner == "cut":
                    # pixel of the new edge: surface color (top) or shadow color (bottom)
                    if a == "up" and st.top_rows:
                        _set(arr, x, y, st.top_rows[0][0])
                    else:
                        shade(x, y, min(st.bottom_shade or [0.7]))
    return to_image(arr)


def make_autotile_set(base: Image.Image | np.ndarray, edge_style: EdgeStyle | dict[str, Any] | str,
                      palette: Iterable[str] | None = None, seed: int = 1) -> dict[int, Image.Image]:
    """The 16 variants {mask: image}; 15 is the base itself (exact copy). Deterministic."""
    pal = list(palette or [])
    out: dict[int, Image.Image] = {}
    for m in ALL_MASKS:
        out[m] = to_image(_base_rgba(base)) if m == BASE_MASK else make_variant(base, m, edge_style, pal, seed)
    return out


def minimal_set(base: Image.Image | np.ndarray, edge_style: EdgeStyle | dict[str, Any] | str, material: str,
                palette: Iterable[str] | None = None, seed: int = 1,
                tiles_by_mask: dict[int, Image.Image] | None = None) -> dict[str, Image.Image]:
    """Minimal set with the game's names: {'<mat>_top': img, '<mat>_top_l', '<mat>_top_r', '<mat>_top_b'}.
    The first three are masks 14, 6 and 12 of the full set; `_top_b` is the top's variation b
    (same surface line, different tips/flowers)."""
    pal = list(palette or [])
    full = tiles_by_mask or {}
    out: dict[str, Image.Image] = {}
    for suffix, (mask, var) in MINIMAL_MASKS.items():
        if var == 0 and mask in full:
            out[f"{material}_{suffix}"] = full[mask]
        else:
            out[f"{material}_{suffix}"] = make_variant(base, mask, edge_style, pal, seed, variant=var)
    return out


# ---------------------------------------------------------------- test map

# 12x8 with holes, steps, thin column, floating cross, platform and isolated block: covers the 16 masks
DEFAULT_TEST_GRID: tuple[str, ...] = (
    "#.##.....#..",
    "#..#..#.....",
    "##.#.###.#..",
    "##....#..##.",
    "###.......##",
    "##..####.###",
    "###.####.###",
    "############",
)


def grid_to_bool(grid: Sequence[str] | np.ndarray) -> np.ndarray:
    """Text grid ('#' solid, '.' air) or boolean array -> (rows, columns) array of bool."""
    if isinstance(grid, np.ndarray):
        return grid.astype(bool)
    rows = list(grid)
    if not rows or any(len(r) != len(rows[0]) for r in rows):
        raise ValueError(tr("the grid needs rows of the same length"))
    return np.array([[ch not in ".  " for ch in r] for r in rows], dtype=bool)


def masks_of_grid(grid: Sequence[str] | np.ndarray, outside_solid: bool = False) -> np.ndarray:
    """Mask of each solid cell from its neighbors (−1 = air). Outside the map = air (or solid)."""
    g = grid_to_bool(grid)
    pad = np.pad(g, 1, constant_values=outside_solid)
    up, down = pad[:-2, 1:-1], pad[2:, 1:-1]
    left, right = pad[1:-1, :-2], pad[1:-1, 2:]
    m = up * UP + right * RIGHT + down * DOWN + left * LEFT
    return np.where(g, m, -1).astype(int)


def render_test_map(tiles_by_mask: dict[int, Image.Image | np.ndarray], grid: Sequence[str] | np.ndarray | None = None,
                    outside_solid: bool = False, background: str | None = None) -> Image.Image:
    """Assembles the map (each solid cell gets the variant of its mask). RGBA; `background` paints the air."""
    masks = masks_of_grid(grid if grid is not None else DEFAULT_TEST_GRID, outside_solid)
    rows, cols = masks.shape
    tiles = {int(k): to_rgba(v) for k, v in tiles_by_mask.items()}
    first = tiles.get(BASE_MASK, next(iter(tiles.values()), None))
    T = first.shape[0] if first is not None else TILE      # tile size (16 or 11)
    out = np.zeros((rows * T, cols * T, 4), np.uint8)
    if background:
        out[..., :3] = hex_to_rgb(background)
        out[..., 3] = 255
    for r in range(rows):
        for c in range(cols):
            m = int(masks[r, c])
            if m < 0:
                continue
            if m not in tiles:
                raise KeyError(tr("missing variant for mask {m} ({describe_mask})", m=m, describe_mask=describe_mask(m)))
            t = tiles[m]
            region = out[r * T:(r + 1) * T, c * T:(c + 1) * T]
            op = t[..., 3] > 0
            region[op] = t[op]
    return to_image(out)


# ---------------------------------------------------------------- atlas

_MASK_IN_NAME = re.compile(r"_m(\d{2})(?:_v\d{2})?(?:\.png)?$")


def mask_from_name(name: str) -> int | None:
    m = _MASK_IN_NAME.search(name)
    if m:
        return int(m.group(1))
    for suffix, (mask, var) in MINIMAL_MASKS.items():
        if re.search(rf"_{suffix}(?:_v\d{{2}})?(?:\.png)?$", name):
            return mask
    return None


def atlas(tiles: dict[str, Image.Image | np.ndarray], columns: int = 4,
          masks: dict[str, int] | None = None, padding: int = 0) -> tuple[Image.Image, dict[str, Any]]:
    """Packs the tiles (in dict order) into a grid of `columns` columns.

    Metadata: {tile_size, ppu, columns, rows, width, height, padding, origin: "top-left",
    tiles: [{name, mask, rect: [x, y, w, h]}]}. `mask` comes from `masks` or from the name (`_mNN`, `_top_l`...)."""
    if not tiles:
        raise ValueError(tr("empty atlas"))
    cols = max(1, min(int(columns), len(tiles)))
    rows = (len(tiles) + cols - 1) // cols
    T = tile_size_of(next(iter(tiles.values())))        # all the size of the 1st (16 or 11)
    step = T + padding
    W, H = cols * step - padding, rows * step - padding
    out = np.zeros((H, W, 4), np.uint8)
    meta_tiles = []
    for i, (name, img) in enumerate(tiles.items()):
        a = to_rgba(img)
        if a.shape[:2] != (T, T):
            raise ValueError(tr("{name}: tile is {shape}x{shape2} (expected {T}x{T2})", name=name, shape=a.shape[1], shape2=a.shape[0], T=T, T2=T))
        x, y = (i % cols) * step, (i // cols) * step
        out[y:y + T, x:x + T] = a
        mk = (masks or {}).get(name)
        if mk is None:
            mk = mask_from_name(name)
        meta_tiles.append({"name": name, "mask": mk, "rect": [x, y, T, T]})
    meta = {"format": "asset-forge-atlas/1", "tile_size": T, "ppu": PPU, "columns": cols, "rows": rows,
            "width": W, "height": H, "padding": padding, "origin": "top-left",
            "mask_bits": {"up": UP, "right": RIGHT, "down": DOWN, "left": LEFT}, "tiles": meta_tiles}
    return to_image(out), meta


def write_atlas_json(meta: dict[str, Any], path: str | Path) -> Path:
    p = Path(path)
    p.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return p
