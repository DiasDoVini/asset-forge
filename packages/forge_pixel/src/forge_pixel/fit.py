"""Fits ANY image (background-less AI render, sketch, photo of paper) to the spec: exact canvas,
content in the safe area anchored to the pivot, binary alpha, locked palette, no islands and 1 px outline.

Deterministic: the same input generates the same PNG (no randomness, no dithering).

Anchor rules (spec.anchor, vertical; spec.anchor_x, horizontal), with y from the bottom:
    bottom  the base of the box (outline included) sits on the pivot line     (head, torso: neck/hips on the pivot)
    top     the top of the box sits on the pivot line                         (limbs, hand, cape: hanging from the pivot)
    center  the box is centered on the pivot                                  (pelvis, icon, back item)
    floor   the base of the box sits on the base of the safe area             (boot: sole at y=1)
    none    centered in the safe area
    anchor_x: center (center on the pivot) | right (content's right edge at the pivot column) | left
Then the box is pushed inside the safe area (which is the hard rule).
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image

from forge_core.i18n import tr
from .palette import hex_to_rgb, quantize_array, reduce_colors, rgb_to_oklab, rgb_to_hex
from .raster import bbox, border_pixels, components, outline_ring, to_image, to_rgba
from .spec import AssetSpec, PaletteSet


def _round(x: float) -> int:
    return int(math.floor(x + 0.5))


def key_background(arr: np.ndarray, tolerance: float = 24.0) -> np.ndarray:
    """Image without alpha: removes the solid-color background (the color of the 4 corners, if they are equal),
    only the part connected to the edges (doesn't punch holes in the drawing)."""
    rgb = arr[..., :3].astype(np.int32)
    corners = np.array([rgb[0, 0], rgb[0, -1], rgb[-1, 0], rgb[-1, -1]])
    if np.abs(corners - corners[0]).max() > tolerance:
        return arr
    close = np.sqrt(((rgb - corners[0]) ** 2).sum(-1)) <= tolerance
    h, w = close.shape
    bg = np.zeros_like(close)
    for comp in components(close, 4):
        ys, xs = comp[:, 0], comp[:, 1]
        if ys.min() == 0 or xs.min() == 0 or ys.max() == h - 1 or xs.max() == w - 1:
            bg[ys, xs] = True
    out = arr.copy()
    out[bg, 3] = 0
    return out


def _resize(arr: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """Reduction by area (BOX, alpha premultiplied by Pillow) or enlargement by nearest neighbor."""
    w, h = size
    src_h, src_w = arr.shape[:2]
    if (w, h) == (src_w, src_h):
        return arr.copy()
    img = to_image(arr)
    method = Image.Resampling.BOX if (w < src_w or h < src_h) else Image.Resampling.NEAREST
    return to_rgba(img.resize((w, h), method))


def _limit_colors(arr: np.ndarray, max_colors: int, colors: list[str] | None) -> np.ndarray:
    """Keeps the N most used colors (tie: hex) and requantizes the rest to them."""
    op = arr[..., 3] == 255
    if not op.any():
        return arr
    uniq, cnt = np.unique(arr[op, :3], axis=0, return_counts=True)
    if len(uniq) <= max_colors:
        return arr
    order = sorted(range(len(uniq)), key=lambda i: (-int(cnt[i]), rgb_to_hex(uniq[i])))
    keep = [rgb_to_hex(uniq[i]) for i in order[:max_colors]]
    return quantize_array(arr, keep)


def _peel_dark_border(arr: np.ndarray, outline_color: str, threshold: float = 0.12) -> np.ndarray:
    """Removes the dark outline the source image already had (so it doesn't double with the new outline).
    Only acts if most of the silhouette's edge is dark."""
    op = arr[..., 3] == 255
    border = border_pixels(op, edges=True)
    if border.sum() == 0:
        return arr
    lab = rgb_to_oklab(arr[..., :3])
    ref = rgb_to_oklab(np.array(hex_to_rgb(outline_color)))
    dark = np.linalg.norm(lab - ref, axis=-1) < threshold
    if (dark & border).sum() < 0.5 * border.sum():
        return arr
    out = arr.copy()
    peel = dark & border
    if peel.sum() >= op.sum():  # doesn't erase the whole drawing
        return arr
    out[peel, 3] = 0
    out[peel, :3] = 0
    return out


def remove_islands(arr: np.ndarray, min_island: int, connectivity: int = 8, keep_colors: set[str] | None = None) -> np.ndarray:
    """Erases opaque groups smaller than `min_island` (except those made only of `keep_colors`)."""
    if min_island <= 1:
        return arr
    out = arr.copy()
    for comp in components(arr[..., 3] > 0, connectivity):
        if len(comp) >= min_island:
            continue
        cols = {rgb_to_hex(arr[y, x, :3]) for y, x in comp}
        if keep_colors and cols <= keep_colors:
            continue
        out[comp[:, 0], comp[:, 1]] = 0
    return out


def _palette_colors(spec: AssetSpec, palette: PaletteSet | None, group: str | None) -> list[str] | None:
    if palette is None or palette.fallback:
        return None
    cols = palette.allowed(group if group is not None else spec.palette_group)
    if spec.outline in ("required", "none") and len(cols) > 1:
        cols = cols - {spec.outline_color}   # the outline color stays exclusive to the outline
    return sorted(cols)


def _quantize(arr: np.ndarray, spec: AssetSpec, palette: PaletteSet | None, group: str | None) -> np.ndarray:
    colors = _palette_colors(spec, palette, group)
    reserve = 1 if spec.outline == "required" else 0
    limit = spec.max_colors - reserve if spec.max_colors else None
    if colors is not None:
        arr = quantize_array(arr, colors)
    else:
        arr = reduce_colors(arr, limit or 16)
    if limit and limit > 0:
        arr = _limit_colors(arr, limit, colors)
    return arr


def _box_origin(spec: AssetSpec, bw: int, bh: int, cw: int, margin: int) -> tuple[int, int]:
    """Bottom left corner (x, y, origin at the bottom) of the content+outline box."""
    sx, sy, sw, sh = spec.safe_rect()
    px, py = spec.pivot_xy()
    if spec.anchor == "bottom":
        by = _round(py)
    elif spec.anchor == "top":
        by = _round(py) - bh + 1 if py < spec.height else spec.height - bh
    elif spec.anchor == "floor":
        by = sy
    elif spec.anchor == "center":
        by = _round(py - bh / 2)
    else:
        by = sy + (sh - bh) // 2
    if spec.anchor == "none":
        bx = sx + (sw - bw) // 2
    elif spec.anchor_x == "right":
        bx = _round(px) - cw - margin + 1
    elif spec.anchor_x == "left":
        bx = _round(px) - margin
    else:
        bx = _round(px - bw / 2)
    # the safe area rules
    bx = min(max(bx, sx), sx + sw - bw)
    by = min(max(by, sy), sy + sh - bh)
    return bx, by


def fit_to_spec(img: Image.Image | np.ndarray, spec: AssetSpec, palette: PaletteSet | None = None, *,
                palette_group: str | None = None, upscale: bool = False, alpha_threshold: int = 128,
                key_bg: bool = True) -> Image.Image:
    """Returns an RGBA with EXACTLY spec.canvas, ready for the validators. See the module docstring."""
    arr = to_rgba(img)
    if key_bg and not spec.opaque and (arr[..., 3] == 255).all():
        arr = key_background(arr)
    mask = arr[..., 3] >= alpha_threshold
    b = bbox(mask)
    if b is None:
        raise ValueError(tr("the image has no opaque pixels"))
    W, H = spec.canvas

    if spec.opaque:  # solid tile: fills the whole canvas (center crop in the canvas proportion)
        x0, y0, x1, y1 = b
        cw, ch = x1 - x0, y1 - y0
        target = W / H
        if cw / ch > target:
            nw = max(1, _round(ch * target))
            x0 += (cw - nw) // 2
            x1 = x0 + nw
        else:
            nh = max(1, _round(cw / target))
            y0 += (ch - nh) // 2
            y1 = y0 + nh
        crop = arr[y0:y1, x0:x1].copy()
        crop[..., 3] = 255
        out = _resize(crop, (W, H))
        out[..., 3] = 255
        out = _quantize(out, spec, palette, palette_group)
        out[..., 3] = 255
        return to_image(out)

    crop = arr[b[1]:b[3], b[0]:b[2]].copy()
    crop[..., 3] = np.where(crop[..., 3] >= alpha_threshold, 255, 0)
    ch, cw = crop.shape[:2]
    m = 1 if spec.outline == "required" else 0
    sx, sy, sw, sh = spec.safe_rect()
    avail_w, avail_h = sw - 2 * m, sh - 2 * m
    if spec.coverage:
        avail_w = min(avail_w, spec.coverage[1] - 2 * m)
        avail_h = min(avail_h, spec.coverage[1] - 2 * m)
    if avail_w < 1 or avail_h < 1:
        raise ValueError(tr("safe area too small for spec {name}", name=spec.name))
    scale = min(avail_w / cw, avail_h / ch)
    if scale >= 1:
        need_cov = spec.coverage and max(cw, ch) + 2 * m < spec.coverage[0]
        scale = float(math.floor(scale)) if (upscale or need_cov) else 1.0
    nw = min(avail_w, max(1, _round(cw * scale)))
    nh = min(avail_h, max(1, _round(ch * scale)))
    small = _resize(crop, (nw, nh))
    small[..., 3] = np.where(small[..., 3] >= alpha_threshold, 255, 0)
    small[small[..., 3] == 0, :3] = 0
    if not (small[..., 3] > 0).any():  # everything vanished in the reduction: use nearest neighbor
        small = to_rgba(to_image(crop).resize((nw, nh), Image.Resampling.NEAREST))
        small[..., 3] = np.where(small[..., 3] >= alpha_threshold, 255, 0)
    small = _quantize(small, spec, palette, palette_group)
    if m:
        small = _peel_dark_border(small, spec.outline_color)
    small = remove_islands(small, spec.min_island, spec.island_connectivity, set(spec.sparkle_colors))
    b2 = bbox(small[..., 3] > 0)
    if b2 is None:
        raise ValueError(tr("nothing was left after reducing/cleaning the image (try another input or a larger spec)"))
    small = small[b2[1]:b2[3], b2[0]:b2[2]]
    ch, cw = small.shape[:2]
    bw, bh = cw + 2 * m, ch + 2 * m
    bx, by = _box_origin(spec, bw, bh, cw, m)
    out = np.zeros((H, W, 4), np.uint8)
    top = H - (by + bh) + m                      # image row of the content's top
    left = bx + m
    out[top:top + ch, left:left + cw] = small
    if m:
        ring = outline_ring(out[..., 3] > 0)
        out[ring, :3] = hex_to_rgb(spec.outline_color)
        out[ring, 3] = 255
    return to_image(out)
