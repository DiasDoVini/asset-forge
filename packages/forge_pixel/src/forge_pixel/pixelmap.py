""""Pixel map" format: sprite as text (ASCII map + legend), in the style of art/tools/gen-parts.js.

    {
      "format": "asset-forge-pixelmap/1",
      "width": 8, "height": 12,
      "legend": {"C": "#7e1a2f", "d": "#4f0f1e", "r": "#a8324a"},
      "rows": ["........", "...dCr..", ...],         # top to bottom: exactly `height` rows of `width` chars
      "layers": [{"x0": 3, "y_top": 9, "rows": ["dCr", "dCr"]}],   # optional; y counted from the BOTTOM up
      "outline": {"auto": true, "color": "#0b0a12"},
      "side": null,          # null | "R" | "L" (L = same shape 22% darker, minus the outline)
      "shade_L": 0.78
    }

'.' and ' ' are transparent. Legend color: "#rrggbb" (opaque) or "#rrggbbaa" (declared partial alpha, only for
translucent assets like the acceptance §8 water). `rows` may be empty (or omitted) when the drawing comes only from
`layers`; the layers are applied on top of the rows, in order. The automatic outline paints with `outline.color`
every transparent pixel 4-adjacent to a filled one, inside the canvas (same as `outline()` in gen-parts.js).
"""
from __future__ import annotations

import json
from typing import Any, Literal

import numpy as np
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from forge_core.i18n import tr
from .palette import hex_to_rgb, js_round, rgb_to_hex
from .raster import outline_ring, to_image, to_rgba
from .spec import OUTLINE_COLOR, norm_hex

FORMAT = "asset-forge-pixelmap/1"
TRANSPARENT = {".", " "}
# characters used by from_image (the outline gets 'k', as in gen-parts.js)
CHAR_POOL = ("kabcdefghijlmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
             "!#$%&*+-/:;<=>?@^_~=|()[]{}<>,'\"`")


def norm_color(c: str) -> str:
    """'#ABCDEF' -> '#abcdef'; '#ABCDEF80' -> '#abcdef80' (alpha); '#rrggbbff' becomes '#rrggbb'."""
    s = str(c).strip().lower()
    if len(s.lstrip("#")) == 8:
        rgb, a = norm_hex("#" + s.lstrip("#")[:6]), s.lstrip("#")[6:]
        int(a, 16)
        return rgb if a == "ff" else rgb + a
    return norm_hex(s)


def color_alpha(c: str) -> tuple[str, int]:
    """'#rrggbb[aa]' -> ('#rrggbb', alpha 0..255)."""
    c = norm_color(c)
    return (c[:7], int(c[7:9], 16)) if len(c) == 9 else (c, 255)


class PixelMapError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__(tr("invalid pixel map:\n- ") + "\n- ".join(errors))


class OutlineCfg(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto: bool = True
    color: str = OUTLINE_COLOR


class Layer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x0: int
    y_top: int = Field(..., description="y of the 1st row, counted from the bottom up (like layer() in gen-parts.js)")
    rows: list[str]


class PixelMap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["asset-forge-pixelmap/1"] = FORMAT
    width: int
    height: int
    legend: dict[str, str]
    rows: list[str] = Field(default_factory=list)
    layers: list[Layer] = Field(default_factory=list)
    outline: OutlineCfg = Field(default_factory=OutlineCfg)
    side: Literal["L", "R"] | None = None
    shade_L: float = 0.78

    def to_dict(self) -> dict[str, Any]:
        d = self.model_dump(mode="json")
        if not d["layers"]:
            d.pop("layers")
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- parse / validation

def validate_map(data: dict[str, Any] | PixelMap) -> list[str]:
    """List of readable errors (empty = ok). Rows and columns are numbered from 0."""
    errs: list[str] = []
    if isinstance(data, PixelMap):
        data = data.model_dump()
    if not isinstance(data, dict):
        return [tr("the pixel map must be a JSON object")]
    fmt = data.get("format", FORMAT)
    if fmt != FORMAT:
        errs.append(tr("format must be {FORMAT!r} (got {fmt!r})", FORMAT=FORMAT, fmt=fmt))
    w, h = data.get("width"), data.get("height")
    if not isinstance(w, int) or not isinstance(h, int) or w < 1 or h < 1:
        errs.append(tr("width/height must be integers ≥ 1 (got {w!r} x {h!r})", w=w, h=h))
        return errs
    if w > 1024 or h > 1024:
        errs.append(tr("canvas too large for a pixel map: {w}x{h} (max. 1024)", w=w, h=h))
    legend = data.get("legend") or {}
    if not isinstance(legend, dict) or not legend:
        errs.append(tr("legend must be a non-empty {char: '#rrggbb'} object"))
        legend = {}
    for k, v in legend.items():
        if len(k) != 1:
            errs.append(tr("legend: key {k!r} must be exactly 1 character", k=k))
        elif k in TRANSPARENT:
            errs.append(tr("legend: {k!r} is reserved for transparent", k=k))
        try:
            norm_color(v)
        except (ValueError, TypeError):
            errs.append(tr("legend: invalid color for {k!r}: {v!r} (use #rrggbb or #rrggbbaa)", k=k, v=v))
    outline = data.get("outline") or {}
    if isinstance(outline, dict) and outline.get("color") is not None:
        try:
            norm_hex(outline["color"])
        except (ValueError, TypeError):
            errs.append(tr("invalid outline.color: {color!r}", color=outline['color']))
    rows = data.get("rows") or []
    layers = data.get("layers") or []
    if not rows and not layers:
        errs.append(tr("the map needs rows (or layers)"))
    if rows:
        if not isinstance(rows, list) or not all(isinstance(r, str) for r in rows):
            errs.append(tr("rows must be a list of strings"))
            rows = []
        elif len(rows) != h:
            errs.append(tr("rows has {count} rows; height = {h}", count=len(rows), h=h))
        for i, r in enumerate(rows):
            if len(r) != w:
                errs.append(tr("row {i}: {count} characters; width = {w}", i=i, count=len(r), w=w))
            for j, ch in enumerate(r):
                if ch not in TRANSPARENT and ch not in legend:
                    errs.append(tr("row {i}, column {j}: character {ch!r} not in the legend", i=i, j=j, ch=ch))
    for n, lay in enumerate(layers):
        if not isinstance(lay, dict) or "rows" not in lay or "x0" not in lay or "y_top" not in lay:
            errs.append(tr("layers[{n}]: needs x0, y_top and rows", n=n))
            continue
        for i, r in enumerate(lay["rows"]):
            for j, ch in enumerate(r):
                if ch not in TRANSPARENT and ch not in legend:
                    errs.append(tr("layers[{n}] row {i}, column {j}: character {ch!r} not in the legend", n=n, i=i, j=j, ch=ch))
    side = data.get("side")
    if side not in (None, "L", "R"):
        errs.append(tr("side must be null, 'L' or 'R' (got {side!r})", side=side))
    return errs


def parse(data: dict[str, Any] | str | PixelMap) -> PixelMap:
    """Validates and returns the PixelMap (accepts a dict, a JSON string or a PixelMap). Raises PixelMapError."""
    if isinstance(data, PixelMap):
        data = data.model_dump()
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as e:
            raise PixelMapError([tr("invalid JSON: {e}", e=e)]) from None
    errs = validate_map(data)
    if errs:
        raise PixelMapError(errs)
    d = dict(data)
    d["legend"] = {k: norm_color(v) for k, v in d["legend"].items()}
    d.setdefault("format", FORMAT)
    if isinstance(d.get("outline"), dict):
        o = dict(d["outline"])
        if "color" in o:
            o["color"] = norm_hex(o["color"])
        d["outline"] = o
    return PixelMap.model_validate(d)


# ---------------------------------------------------------------- render

def char_grid(pm: PixelMap) -> np.ndarray:
    """(H, W) grid of characters; '' = transparent. Layers on top of the rows, clipped to the canvas."""
    g = np.full((pm.height, pm.width), "", dtype="<U1")
    for i, r in enumerate(pm.rows):
        for j, ch in enumerate(r):
            if ch not in TRANSPARENT:
                g[i, j] = ch
    for lay in pm.layers:
        for i, r in enumerate(lay.rows):
            y = lay.y_top - i
            row = pm.height - 1 - y
            for j, ch in enumerate(r):
                x = lay.x0 + j
                if ch in TRANSPARENT or not (0 <= x < pm.width and 0 <= row < pm.height):
                    continue
                g[row, x] = ch
    return g


def render(pm: PixelMap | dict[str, Any], side: Literal["L", "R"] | None = None, outline: bool | None = None) -> Image.Image:
    """Draws the map as RGBA (binary alpha, except "#rrggbbaa" legend colors). side=None uses pm.side;
    outline=None uses pm.outline.auto."""
    pm = parse(pm) if not isinstance(pm, PixelMap) else pm
    g = char_grid(pm)
    arr = np.zeros((pm.height, pm.width, 4), np.uint8)
    for ch, col in pm.legend.items():
        m = g == ch
        if m.any():
            rgb, a = color_alpha(col)
            arr[m, :3] = hex_to_rgb(rgb)
            arr[m, 3] = a
    if pm.outline.auto if outline is None else outline:
        ring = outline_ring(arr[..., 3] > 0)
        arr[ring, :3] = hex_to_rgb(pm.outline.color)
        arr[ring, 3] = 255
    img = to_image(arr)
    if (side or pm.side) == "L":
        img = shade_side(img, pm.shade_L, keep=pm.outline.color)
    return img


def shade_side(img: Image.Image, factor: float = 0.78, keep: str | None = OUTLINE_COLOR) -> Image.Image:
    """Back side (_L): multiplies RGB by `factor` (Math.round, like gen-parts.js), except the `keep` color."""
    arr = to_rgba(img)
    op = arr[..., 3] > 0
    keep_m = np.zeros_like(op)
    if keep:
        r, g, b = hex_to_rgb(keep)
        keep_m = (arr[..., 0] == r) & (arr[..., 1] == g) & (arr[..., 2] == b)
    m = op & ~keep_m
    arr[m, :3] = np.clip(js_round(arr[m, :3].astype(np.float64) * factor), 0, 255).astype(np.uint8)
    return to_image(arr)


# ---------------------------------------------------------------- image -> map

def from_image(img: Image.Image, legend_hint: dict[str, str] | None = None, outline_color: str = OUTLINE_COLOR,
               alpha_threshold: int = 128) -> PixelMap:
    """Converts a PNG into an editable pixel map. Each distinct color gets a character in stable order
    (first appearance, top to bottom and left to right). `legend_hint` ({char: hex})
    reuses the characters of an existing legend. The outline is already in the drawing: outline.auto = False."""
    arr = to_rgba(img)
    h, w = arr.shape[:2]
    op = arr[..., 3] >= alpha_threshold
    by_hex: dict[str, str] = {}
    for ch, col in (legend_hint or {}).items():
        by_hex.setdefault(norm_color(col), ch)
    used = set(by_hex.values())
    oc = norm_hex(outline_color)
    # 'k' stays reserved for the outline (if the given legend doesn't use it)
    if oc not in by_hex and "k" not in used:
        by_hex[oc] = "k"
        used.add("k")
    pool = [c for c in dict.fromkeys(CHAR_POOL) if c not in used and c not in TRANSPARENT]
    rows: list[str] = []
    legend: dict[str, str] = {}
    for y in range(h):
        line = []
        for x in range(w):
            if not op[y, x]:
                line.append(".")
                continue
            hx = rgb_to_hex(arr[y, x, :3])
            if arr[y, x, 3] < 255:                         # partial alpha (water): goes into the legend color
                hx = f"{hx}{int(arr[y, x, 3]):02x}"
            ch = by_hex.get(hx)
            if ch is None:
                if not pool:
                    raise PixelMapError([tr("too many colors for a pixel map ({count}+)", count=len(by_hex) + 1)])
                ch = pool.pop(0)
                by_hex[hx] = ch
            legend[ch] = hx
            line.append(ch)
        rows.append("".join(line))
    if not legend:  # empty image: minimal valid legend
        legend = {"k": oc}
    return PixelMap(width=w, height=h, legend=legend, rows=rows, outline=OutlineCfg(auto=False, color=oc))


# ---------------------------------------------------------------- utilities

def flatten(pm: PixelMap) -> PixelMap:
    """Equivalent map with only `rows` (layers applied)."""
    g = char_grid(pm)
    rows = ["".join(c or "." for c in r) for r in g]
    return pm.model_copy(update={"rows": rows, "layers": []})


def mirror_map(pm: PixelMap, axis: Literal["x", "y"] = "x") -> PixelMap:
    """Mirrors horizontally (x) or vertically (y). Layers are flattened first."""
    f = flatten(pm)
    rows = [r[::-1] for r in f.rows] if axis == "x" else list(reversed(f.rows))
    return f.model_copy(update={"rows": rows})


def mirror_image(img: Image.Image, axis: Literal["x", "y"] = "x") -> Image.Image:
    return img.transpose(Image.Transpose.FLIP_LEFT_RIGHT if axis == "x" else Image.Transpose.FLIP_TOP_BOTTOM)
