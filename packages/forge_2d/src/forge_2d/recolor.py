"""Changing one range of colors of a picture (or of a model's texture) without touching light, shadow or the rest."""
from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field


class ColorRange(BaseModel):
    """Which colors change, and into what."""
    model_config = ConfigDict(title="Colors", extra="forbid")
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$", description="a color of the area to change; its hue is the middle of the range")
    hue: float | None = Field(None, ge=0, le=360, description="instead of color: hue in degrees (0 red, 30 orange, 60 yellow, 120 green, 180 cyan, 240 blue, 300 pink)")
    tolerance: float = Field(20.0, ge=1, le=180, description="how far from that hue, in degrees to each side")
    min_saturation: float = Field(0.25, ge=0, le=1, description="leave alone what is grayer than this (skin, metal, dirt)")
    brightness: tuple[float, float] = Field((0.0, 1.0), description="only colors between these brightness values, 0 to 1")
    softness: float = Field(0.25, ge=0, le=1, description="how gradually the edge of the range fades")
    to: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$", description="new color; empty = gray of the same brightness")
    strength: float = Field(1.0, ge=0, le=1)


def _rgb(color: str) -> np.ndarray:
    return np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32) / 255


def hue_sat_val(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    hi, lo = rgb.max(-1), rgb.min(-1)
    c = hi - lo
    safe = np.where(c > 1e-6, c, 1)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    h = np.where(hi == r, ((g - b) / safe) % 6, np.where(hi == g, (b - r) / safe + 2, (r - g) / safe + 4)) * 60
    return np.where(c > 1e-6, h, 0), np.where(hi > 1e-6, c / np.maximum(hi, 1e-6), 0), hi


def _ramp(x: np.ndarray, width: float) -> np.ndarray:
    """0 below zero, 1 from `width` on."""
    if width <= 0:
        return (x >= 0).astype(np.float32)
    t = np.clip(x / width, 0, 1)
    return t * t * (3 - 2 * t)


def mask_of(rgb: np.ndarray, r: ColorRange) -> np.ndarray:
    """0..1 per pixel: how much it belongs to the range."""
    if r.hue is None and r.color is None:
        raise ValueError("give color or hue")
    center = r.hue if r.hue is not None else float(hue_sat_val(_rgb(r.color)[None])[0][0])
    h, s, v = hue_sat_val(rgb)
    away = np.abs((h - center + 180) % 360 - 180)
    lo, hi = r.brightness
    m = _ramp(r.tolerance - away, r.tolerance * r.softness) * _ramp(s - r.min_saturation, 0.3 * r.softness)
    return (m * (v >= lo) * (v <= hi)).astype(np.float32)


def recolor(image: np.ndarray, r: ColorRange, only: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """(new image, mask) for an RGB(A) uint8 array; ``only`` (0..1) limits where it acts."""
    rgb = image[..., :3].astype(np.float32) / 255
    m = mask_of(rgb, r)
    if only is not None:
        m = m * only
    luma = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    if r.to is None:
        new = np.repeat(luma[..., None], 3, -1)
    else:
        target = _rgb(r.to)
        _, sat, val = hue_sat_val(rgb)
        picked = m > 0.5
        # shading relative to the typical brightness of the area, so the new color lands where the old one was
        usual = float(np.median(val[picked])) if picked.any() else 1.0
        new = target[None, None] * (val / max(usual, 1e-3))[..., None]
        over = np.clip(new - 1, 0, None).max(-1, keepdims=True)
        new = np.clip(new + over * 0.6, 0, 1)                      # highlights go to white instead of clipping flat
        shine = np.clip(1 - sat / max(float(np.median(sat[picked])) if picked.any() else 1.0, 1e-3), 0, 1)[..., None]
        new = new * (1 - 0.6 * shine) + np.maximum(new, val[..., None]) * 0.6 * shine
    w = (m * r.strength)[..., None]
    out = image.copy()
    out[..., :3] = np.round(np.clip(rgb * (1 - w) + new * w, 0, 1) * 255).astype(np.uint8)
    return out, m


def show_mask(image: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """The picture in gray with the affected area in pink."""
    gray = (image[..., :3] @ np.array([0.2126, 0.7152, 0.0722]))[..., None] * 0.75 + 40
    pink = np.array([255.0, 40.0, 170.0])
    out = image.copy()
    out[..., :3] = np.clip(gray * (1 - mask[..., None]) + pink * mask[..., None] * (0.5 + gray / 510), 0, 255).astype(np.uint8)
    return out
