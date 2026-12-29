"""The shape of a map as flat parameters, for the pipelines, the server and agents."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from forge_core.i18n import tr

from .outline import MAX_RING_POINTS, Body, Outline, Point, Ring, natural_ratio
from .trace import Traced, from_file

if TYPE_CHECKING:
    from .assets import AssetResolver


class ShapeParams(BaseModel):
    shape: Literal["", "rectangle", "circle", "triangle", "polygon", "ring", "custom"] = Field(
        "", description="shape of the map seen from above; empty = a square (or as it is); custom = `rings`, `outline_asset` "
                        "or `ready_outline`, which already mean custom when given")
    length: float | None = Field(None, ge=4, le=16384, description="meters from top to bottom, when it is not a square; empty = "
                                                                   "in proportion to the shape, `size` being its longest side")
    sides: int = Field(6, ge=3, le=64, description="polygon: number of sides")
    angle: float = Field(0.0, description="triangle, polygon: degrees clockwise")
    hole: float = Field(0.5, ge=0.05, le=0.95, description="ring: size of the hole, as a share of the whole")
    rings: list[list[Point]] = Field(default_factory=list, max_length=400, description=(
        "custom: closed lines as lists of [x, y] in any unit (y grows down); together they are scaled to fill the map. A line "
        "inside another one is a hole; separate lines are separate pieces"))
    smooth: bool = Field(False, description="custom: curves through the points instead of straight sides")
    outline_asset: str | None = Field(None, description="custom: 2D asset (picture or SVG) whose silhouette is the shape")
    ready_outline: str = Field("", max_length=80, description="custom: country or state by code or name (BRA, BR-SP), when the ready "
                                                              "outlines are installed in Setup")
    trace_mode: Literal["auto", "alpha", "background", "dark", "light"] = Field(
        "auto", description="outline_asset: what the silhouette is: what is not transparent, what differs from the background, "
                            "the dark parts or the light parts")
    tolerance: float = Field(0.5, ge=0.01, le=0.99, description="outline_asset: how much a pixel must stand out to belong to it")
    detail: float = Field(0.002, ge=0, le=0.1, description="outline_asset, ready_outline: simplification, as a share of the size "
                                                           "(0 = every point)")
    keep_holes: bool = Field(False, description="outline_asset: openings inside the drawing are holes in the map")
    body: Literal["", "none", "plate", "block", "floating"] = Field("", description=(
        "what is under the ground: plate (thin), block (a square one as thick as wide is a cube, under a circle it is a cylinder), "
        "floating (underside of a floating island), none; empty = none (or as it is)"))
    thickness: float | None = Field(None, gt=0, le=16384, description="body: meters; empty = by size")
    side_material: str = Field("", description="body: material of the walls: a material id of the map or a preset (strata, rock, "
                                               "bricks, dirt...); empty = a cut of the ground, with its layers")
    around: Literal["", "void", "water"] = Field("", description="water = the sea goes on past the edge of the map")
    spill: bool = Field(True, description="body: rivers fall off the edge as waterfalls")


def outline_of(p: ShapeParams, resolver: "AssetResolver | None", projects_dir: Path | None) -> tuple[Outline | None, float]:
    """(outline or None when the parameters name no shape, its width divided by its length)."""
    t: Traced | None = None
    if p.rings:
        rings = [np.asarray(r, np.float64).reshape(-1, 2) for r in p.rings if len(r) >= 3]
        if not rings or max(len(r) for r in rings) > MAX_RING_POINTS:
            raise ValueError(tr("rings: each closed line needs between 3 and {n} points", n=MAX_RING_POINTS))
        every = np.concatenate(rings)
        lo, size = every.min(0), np.ptp(every, axis=0)
        if not np.isfinite(every).all() or min(size) <= 0:
            raise ValueError(tr("rings: the drawing has no area"))
        return (Outline(shape="custom", rings=[Ring(points=[tuple(q) for q in ((r - lo) / size).round(5).tolist()], smooth=p.smooth)
                                               for r in rings]), float(size[0] / size[1]))
    if p.outline_asset:
        a = resolver.resolve(p.outline_asset) if resolver else None
        src = (a.image or a.preview) if a else None
        if src is None:
            raise ValueError(tr("asset without a picture: {ref}", ref=p.outline_asset))
        t = from_file(src, p.trace_mode, p.tolerance, p.detail, p.smooth, p.keep_holes, source=f"asset:{p.outline_asset}")
    elif p.ready_outline:
        from .ready_outlines import load

        if projects_dir is None:
            raise ValueError(tr("no ready outline called {name}", name=p.ready_outline))
        t = load(projects_dir, p.ready_outline, p.detail)
    if t is not None:
        return t.outline, t.ratio
    if p.shape == "custom":
        raise ValueError(tr("a custom shape needs rings, outline_asset or ready_outline"))
    if not p.shape:
        return None, 1.0
    o = Outline(shape=p.shape, sides=p.sides, angle=p.angle, hole=p.hole)
    return o, natural_ratio(o)


def size_for(size: float, length: float | None, ratio: float) -> tuple[float, float]:
    """(width, length) in meters: both as given, or `size` for the longest side and the other one in proportion."""
    if length is not None:
        return size, length
    w, h = (size, size / ratio) if ratio >= 1 else (size * ratio, size)
    return max(4.0, round(w, 1)), max(4.0, round(h, 1))


def body_from(p: ShapeParams, old: Body | None = None) -> Body | None:
    """The body the parameters ask for, over the one the map has. None when they say nothing about it."""
    change: dict[str, Any] = {}
    if p.body:
        change["kind"] = p.body
    if p.thickness is not None:
        change["thickness"] = p.thickness
    if p.side_material:
        change["material"] = p.side_material
    if p.around:
        change["around"] = p.around
    if not p.spill:
        change["spill"] = False
    if not change:
        return None
    return (old or Body(kind="none" if not p.body else p.body)).model_copy(update=change)


SHAPE_FIELDS = tuple(ShapeParams.model_fields)
