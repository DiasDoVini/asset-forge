"""Tile layer: a square-cell grid of terrains, auto-tiled with a 16-tile corner set (Wang corners / marching squares,
"dual grid").

Painted cells are the corners of the display tiles: display tile (i, j) spans from the center of cell (i-1, j-1) to the
center of cell (i, j), so the display grid is (rows+1) × (cols+1), offset by half a cell up and left. A display tile's
index for terrain t is the sum of its corners that are t:

    NW = 1, NE = 2, SE = 4, SW = 8        (0 = no tile, 15 = fully covered)

Cells outside the grid repeat the nearest border cell, so a terrain painted up to the border fills it. A tile's
coverage is the bilinear blend of its corners sharpened by a smoothstep; along a tile edge it depends only on the two
corners of that edge, so neighboring tiles always join, a single cell becomes a round blob and a one-cell line a
continuous strip. The same function rasterizes the layer on the build grid (material splat weights), in the render
and in the generated tileset images (Tiled export).
"""
from __future__ import annotations

import numpy as np
from PIL import Image

from .doc import TILE_EMPTY, MapDoc, TileLayer, TileTerrain
from .geometry import Grid, smoothstep

NW, NE, SE, SW = 1, 2, 4, 8
TILE_COUNT = 16
TILESET_COLUMNS = 4
_EDGE = (0.35, 0.65)  # centered on 0.5: an edge between two corners falls on the cell border


def char_grid(layer: TileLayer) -> np.ndarray:
    """(rows, cols) array of one-character strings; short rows are padded with '.'."""
    rows, cols = layer.shape
    out = np.full((rows, cols), TILE_EMPTY, dtype="<U1")
    for r, line in enumerate(layer.grid):
        if line:
            out[r, :len(line)] = list(line)
    return out


def corner_values(cells: np.ndarray) -> np.ndarray:
    """(rows+2, cols+2) corner field of the display tiles: the cell mask padded by repeating its border."""
    return np.pad(np.asarray(cells, bool), 1, mode="edge")


def corner_indices(cells: np.ndarray) -> np.ndarray:
    """(rows+1, cols+1) auto-tile index (0..15) of every display tile for one terrain mask (0 = no tile)."""
    p = corner_values(cells).astype(np.int64)
    return p[:-1, :-1] * NW + p[:-1, 1:] * NE + p[1:, 1:] * SE + p[1:, :-1] * SW


def indices(layer: TileLayer) -> dict[str, np.ndarray]:
    """Display-tile indices per terrain id (see `corner_indices`)."""
    chars = char_grid(layer)
    return {t.id: corner_indices(chars == t.id) for t in layer.terrains}


def tile_alpha(nw, ne, se, sw, u, v) -> np.ndarray:
    """Coverage (0..1) of a tile at local coordinates u (right), v (down) in 0..1, from its four corner values."""
    b = nw * (1 - u) * (1 - v) + ne * u * (1 - v) + se * u * v + sw * (1 - u) * v
    return smoothstep(_EDGE[0], _EDGE[1], b).astype(np.float32)


def tile_mask(index: int, px: int) -> np.ndarray:
    """(px, px) coverage of tile `index` (0..15)."""
    c = (np.arange(px, dtype=np.float32) + 0.5) / px
    u, v = np.meshgrid(c, c)
    bit = lambda b: float(bool(index & b))  # noqa: E731
    return tile_alpha(bit(NW), bit(NE), bit(SE), bit(SW), u, v)


def coverage(layer: TileLayer, tid: str, xs: np.ndarray, ys: np.ndarray, chars: np.ndarray | None = None) -> np.ndarray:
    """(len(ys), len(xs)) coverage of terrain `tid` at the given sample positions (meters). Zero outside the grid."""
    chars = char_grid(layer) if chars is None else chars
    return _coverage(chars == tid, layer.cell, xs, ys)


def _coverage(cells: np.ndarray, cell: float, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    rows, cols = cells.shape
    out = np.zeros((len(ys), len(xs)), np.float32)
    if rows == 0 or cols == 0 or not cells.any():
        return out
    p = corner_values(cells).astype(np.float32)
    fx = np.asarray(xs, np.float64) / cell + 0.5        # display-tile coordinates
    fy = np.asarray(ys, np.float64) / cell + 0.5
    okx = (fx >= 0.5) & (fx < cols + 0.5)
    oky = (fy >= 0.5) & (fy < rows + 0.5)
    j = np.clip(np.floor(fx).astype(np.int64), 0, cols)
    i = np.clip(np.floor(fy).astype(np.int64), 0, rows)
    u = np.clip(fx - j, 0, 1).astype(np.float32)[None, :]
    v = np.clip(fy - i, 0, 1).astype(np.float32)[:, None]
    I, J = i[:, None], j[None, :]
    a = tile_alpha(p[I, J], p[I, J + 1], p[I + 1, J + 1], p[I + 1, J], u, v)
    inside = oky[:, None] & okx[None, :]
    out[inside] = a[inside]
    return out


def layer_coverage(layer: TileLayer, xs: np.ndarray, ys: np.ndarray) -> dict[str, np.ndarray]:
    """Coverage of every terrain that has cells, as a partition: where two terrains meet their shares add up to the
    coverage of "any tile", so the ground below does not show through the seam."""
    chars = char_grid(layer)
    known = [t.id for t in layer.terrains if (chars == t.id).any()]
    if not known:
        return {}
    raw = {tid: _coverage(chars == tid, layer.cell, xs, ys) for tid in known}
    if len(raw) == 1:
        return raw
    anyc = _coverage(np.isin(chars, known), layer.cell, xs, ys)
    total = np.maximum(sum(raw.values()), 1e-6)
    return {tid: (c / total * anyc).astype(np.float32) for tid, c in raw.items()}


def masks(doc: MapDoc, g: Grid) -> dict[str, np.ndarray]:
    """Coverage of every terrain that has cells, on the build grid (rows × cols of `g`)."""
    layer = doc.tiles
    if layer is None or not layer.terrains or not layer.grid:
        return {}
    xs = np.arange(g.cols, dtype=np.float64) * g.dx
    ys = np.arange(g.rows, dtype=np.float64) * g.dy
    return layer_coverage(layer, xs, ys)


def used_terrains(layer: TileLayer | None) -> list[TileTerrain]:
    """Terrains that have at least one cell, in the layer's order."""
    if layer is None:
        return []
    present = set("".join(layer.grid))
    return [t for t in layer.terrains if t.id in present]


def terrain_color(doc: MapDoc, t: TileTerrain) -> np.ndarray:
    """RGB 0..255 of a terrain: its color, else its material's main color, else a neutral green."""
    from .materials import hex_rgb, preset   # materials imports this module
    if t.color:
        return hex_rgb(t.color)
    m = doc.material(t.material)
    if m is not None:
        return hex_rgb(m.color or preset(m.preset).color)
    return hex_rgb("#7a9a5a")


def tileset_image(texture: Image.Image | None, color: np.ndarray, px: int) -> Image.Image:
    """RGBA tileset of the 16 corner tiles (4 × 4, tile k at column k % 4, row k // 4; tile 0 is empty), `px` pixels
    per tile.

    The texture is fitted to one tile (it is seamless, so neighboring tiles join); without a texture the tiles are
    the flat color."""
    if texture is not None:
        fill = np.asarray(texture.convert("RGB").resize((px, px), Image.LANCZOS), np.float32)
    else:
        fill = np.broadcast_to(np.asarray(color, np.float32)[None, None, :3], (px, px, 3))
    sheet = np.zeros((px * 4, px * 4, 4), np.float32)
    for k in range(TILE_COUNT):
        r, c = divmod(k, TILESET_COLUMNS)
        sheet[r * px:(r + 1) * px, c * px:(c + 1) * px, :3] = fill
        sheet[r * px:(r + 1) * px, c * px:(c + 1) * px, 3] = tile_mask(k, px) * 255
    return Image.fromarray(np.clip(sheet, 0, 255).astype(np.uint8), "RGBA")


def fit_grid(layer: TileLayer, rows: int, cols: int) -> np.ndarray:
    """The char grid cropped or padded with '.' to (rows, cols)."""
    chars = char_grid(layer)
    out = np.full((rows, cols), TILE_EMPTY, dtype="<U1")
    r, c = min(rows, chars.shape[0]), min(cols, chars.shape[1])
    out[:r, :c] = chars[:r, :c]
    return out


__all__ = ["NE", "NW", "SE", "SW", "TILESET_COLUMNS", "TILE_COUNT", "char_grid", "corner_indices", "corner_values",
           "coverage", "fit_grid", "indices", "layer_coverage", "masks", "terrain_color", "tile_alpha", "tile_mask",
           "tileset_image", "used_terrains"]
