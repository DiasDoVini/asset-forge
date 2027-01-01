"""3d.cut, 3d.flatten and 3d.recolor: take a piece off a model, press a region down, change one range of colors. No AI."""
from __future__ import annotations

from typing import Literal

import numpy as np
from forge_core import Context, OutputFile, Pipeline, PipelineParams
from forge_core.i18n import tr
from forge_2d.recolor import ColorRange, recolor, show_mask
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import geometry as g
from .pipelines import derived_slug, input_file, jsonable, load_input, mark_base, record, up_axis, write_mesh, Y_UP_TO_Z_UP

Vec3 = tuple[float, float, float]


class PlaneCut(BaseModel):
    """Keeps as the piece what is on the side the normal points to."""
    model_config = ConfigDict(title="Plane", extra="forbid")
    point: Vec3 = Field(..., description="a point of the plane, in meters (the preview shows the axes: X, Y up, Z front)")
    normal: Vec3 = Field(..., description="direction of the piece seen from the plane, e.g. [1, 0, 0] = the piece is the +X side")


class BoxCut(BaseModel):
    """The piece is what is inside the box."""
    model_config = ConfigDict(title="Box", extra="forbid")
    center: Vec3
    size: Vec3 = Field(..., description="width, height, depth in meters (X, Y up, Z front)")
    rotation: Vec3 = Field((0.0, 0.0, 0.0), description="degrees around X, Y and Z")


class CutParams(PipelineParams):
    plane: PlaneCut | None = None
    box: BoxCut | None = None
    pivot: Literal["keep", "center", "bottom_center"] | Vec3 = Field("center", description=(
        "origin of the piece: keep (the one of the whole model, so the two still fit together), center, bottom_center, or a point "
        "[x, y, z] of the whole model: a hinge, a socket"))
    rest: Literal["asset", "version", "none"] = Field("asset", description=(
        "what is left: asset = its own new asset (<name>-rest); version = a new version of the input; none = not kept"))
    cap_color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$", description="color of the cut faces (default: the color around the cut)")

    @model_validator(mode="after")
    def _one(self):
        if (self.plane is None) == (self.box is None):
            raise ValueError("give either plane or box")
        return self


class CutPiece(Pipeline):
    id = "3d.cut"
    title = "Cut a piece off"
    description = ("Separates a piece of a model (a magazine, a wheel, a head) with a plane or a box, closes both sides with a flat cap "
                   "and gives the piece its own pivot. Textures stay. The result is the piece; what is left becomes another asset or "
                   "a new version. Works on models that are not closed solids. Sizes in meters; look at the preview for the axes.")
    resources = {"cpu"}
    kind = "mesh"
    Params = CutParams
    requires_input = True

    def default_slug(self, params: CutParams) -> str:
        return derived_slug(params, "piece")

    def run(self, ctx: Context, params: CutParams) -> list[OutputFile]:
        mesh = load_input(ctx)
        if up_axis(input_file(ctx)) == 2:
            mesh.apply_transform(np.linalg.inv(Y_UP_TO_Z_UP))
        if params.plane:
            n = np.asarray(params.plane.normal, dtype=np.float64)
            if not np.linalg.norm(n):
                raise ValueError(tr("the normal of the plane cannot be zero"))
            planes = [(np.asarray(params.plane.point, dtype=np.float64), -n)]
        else:
            if min(params.box.size) <= 0:
                raise ValueError(tr("the size of the box must be positive"))
            planes = g.box_planes(params.box.center, params.box.size, params.box.rotation)
        color = tuple(int(params.cap_color[i:i + 2], 16) for i in (1, 3, 5)) if params.cap_color else None
        ctx.progress(0.2, tr("cutting"))
        piece, rest, report = g.cut(mesh, planes, color)
        if piece is None or rest is None:
            lo, hi = mesh.bounds.round(3).tolist()
            raise ValueError(tr("the cut does not go through the model, which goes from {lo} to {hi}", lo=lo, hi=hi))
        shift = g.move_pivot(piece, params.pivot)
        report["pivot_in_model"] = [round(float(x), 5) for x in -shift]
        opened = report["piece"]["open_edges"] + report["rest"]["open_edges"] - report["open_edges_before"]
        ctx.log(f"piece: {len(piece.faces)} faces; rest: {len(rest.faces)} faces; pivot of the piece at {report['pivot_in_model']} of the model")
        if opened > 0:
            ctx.log(f"warning: {opened} open edges were left around the cut (pieces of the model overlap there)")
        if params.rest != "none":
            ctx.progress(0.7, tr("saving what is left"))
            report["rest"]["asset"] = self._keep(ctx, rest, params)
            ctx.log(f"rest saved as {report['rest']['asset']}")
        record(ctx, None, piece, cut=jsonable(report))
        mark_base(ctx)
        return [write_mesh(ctx, piece, "model", "glb", "primary")]

    @staticmethod
    def _keep(ctx: Context, rest, params: CutParams) -> str:
        import tempfile
        from pathlib import Path

        store = ctx.project.store
        with tempfile.TemporaryDirectory(prefix="forge-cut-") as tmp:
            path = g.save_mesh(rest, Path(tmp) / "model.glb")
            same = params.rest == "version" and ctx.input is not None
            slug = ctx.input.slug if same else store.unique_slug(derived_slug(params, "rest"))
            meta = None if same or ctx.input is None else store.get_meta(ctx.input.slug)
            av = store.import_file(path, slug=slug, name=ctx.input.name if same else slug, parent=ctx.input.ref if ctx.input else None,
                                   tags=list(ctx.input.tags) if same else None,
                                   folder=meta.folder if meta else None, category=meta.category if meta else None)
        return av.ref


class MeshRecolorParams(PipelineParams):
    range: ColorRange
    region: BoxCut | None = Field(None, description="only inside this box of the model, when the same color must stay elsewhere")
    preview_only: bool = Field(False, description="do not change anything: the result is a picture with the affected area in pink")


class MeshRecolor(Pipeline):
    id = "3d.recolor"
    title = "Change a color of the texture"
    description = ("Turns one range of colors of a model's texture into another color or into gray, keeping light and shadow: team "
                   "colors, a skin patch of the wrong tone, a colored plastic made neutral. Try preview_only first. No AI.")
    resources = {"cpu"}
    kind = "mesh"
    Params = MeshRecolorParams
    requires_input = True
    same_asset = True

    def default_slug(self, params: MeshRecolorParams) -> str:
        return derived_slug(params, "recolor")

    def run(self, ctx: Context, params: MeshRecolorParams) -> list[OutputFile]:
        from .geometry.render import contact_sheet, render_view
        from .geometry.texture import rasterize_uv, texel_points
        from .tex_pipelines import _load, _save

        meshes, state = _load(ctx)
        out, changed, shown = {}, 0.0, []
        for name, mesh in meshes.items():
            maps = g.pbr.maps_of(mesh)
            if maps is None:
                raise ValueError(tr("this model has no texture: give it one first (3d.unwrap keeps its current colors)"))
            image = np.asarray(maps.base.convert("RGBA"))
            only = None
            texels = rasterize_uv(mesh, maps.base.size)
            if params.region:
                rows, cols, pts, _ = texel_points(mesh, texels)
                inside = np.ones(len(pts), bool)
                for o, n in g.box_planes(params.region.center, params.region.size, params.region.rotation):
                    inside &= (pts - o) @ n <= 0
                only = np.zeros(image.shape[:2], np.float32)
                only[rows[inside], cols[inside]] = 1
                from scipy import ndimage

                only = ndimage.grey_dilation(only, size=5) * ~texels.mask + only * texels.mask      # the gutter follows its island
            new, mask = recolor(image, params.range, only)
            changed = max(changed, float(mask[texels.mask].mean()) if texels.mask.any() else 0.0)
            if params.preview_only:
                new = show_mask(image, mask)
                maps = g.pbr.PBRMaps(Image.fromarray(new))
            maps.base = Image.fromarray(new)
            out[name] = g.pbr.with_maps(mesh, maps)
            shown.append(out[name])
        ctx.log(f"{100 * changed:.1f}% of the surface is in the range")
        if changed < 0.0005:
            raise ValueError(tr("no part of the texture has that color: widen the range (hue, tolerance, minimum saturation)"))
        ctx.meta.setdefault("extra", {})["recolor"] = {"changed_pct": round(100 * changed, 2), "preview_only": params.preview_only}
        if params.preview_only:
            path = ctx.version_dir / "preview.png"
            contact_sheet([(n, render_view(m, yaw, 8, 448)) for m in shown[:1] for n, yaw in
                             (("front", 0), ("left side", 90), ("back", 180), ("right side", -90))], columns=2).save(path)
            ctx.meta["kind"] = "image"
            return [OutputFile(path, "primary", "image/png")]
        return _save(ctx, out, state, [])


OUT = {"front": (0, 0, 1), "back": (0, 0, -1), "left": (1, 0, 0), "right": (-1, 0, 0), "up": (0, 1, 0), "down": (0, -1, 0)}


class FlattenParams(PipelineParams):
    center: Vec3 = Field(..., description="center of a box around what has to go, in meters (the preview shows the axes: X, Y up, Z front)")
    size: Vec3 = Field(..., description="width, height, depth of the box; leave a little of the good surface outside on every side")
    out: Literal["front", "back", "left", "right", "up", "down"] = Field("back", description=(
        "the side it sticks out to; left = the model's own left (+X)"))
    inset: float = Field(0.0, ge=0, description="press this much deeper than the surface around, in meters")
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$", description="paint the flattened area in this color (default: like the surface around it)")


class Flatten(Pipeline):
    id = "3d.flatten"
    title = "Flatten a region"
    description = ("Removes something that sticks out of a model and should not be there (a backpack the generator invented, a lump, a pouch): "
                   "it is pressed down to the surface around it and painted like it. Everything else stays identical. No AI. To make a part again "
                   "instead, use 3d.refine_region.")
    resources = {"cpu"}
    kind = "mesh"
    Params = FlattenParams
    requires_input = True
    same_asset = True

    def default_slug(self, params: FlattenParams) -> str:
        return derived_slug(params, "flat")

    def run(self, ctx: Context, params: FlattenParams) -> list[OutputFile]:
        from .geometry.flatten import flatten, repaint

        if min(params.size) <= 0:
            raise ValueError(tr("the size of the box must be positive"))
        mesh = load_input(ctx)
        if up_axis(input_file(ctx)) == 2:
            mesh.apply_transform(np.linalg.inv(Y_UP_TO_Z_UP))
        try:
            mesh, pressed, info = flatten(mesh, params.center, params.size, OUT[params.out], params.inset)
        except ValueError as e:
            lo, hi = mesh.bounds.round(3).tolist()
            raise ValueError(tr("the box does not hold a part of the model with surface around it; the model goes from {lo} to {hi}", lo=lo, hi=hi)) from e
        if not info["vertices"]:
            raise ValueError(tr("nothing in the box sticks out to that side"))
        ctx.progress(0.5, tr("painting"))
        mesh = repaint(mesh, pressed, tuple(int(params.color[i:i + 2], 16) for i in (1, 3, 5)) if params.color else None)
        ctx.log(tr("pressed down {count} vertices, up to {depth} cm", count=info["vertices"], depth=round(100 * info["depth"], 1)))
        if info["goes_on"]:
            ctx.log(tr("warning: what was pressed down goes on outside the box, and a piece of it may have been left: enlarge the box"))
        record(ctx, None, mesh, flatten=jsonable(info))
        mark_base(ctx)
        return [write_mesh(ctx, mesh, "model", "glb", "primary")]


PIECE_PIPELINES: list[Pipeline] = [CutPiece(), MeshRecolor(), Flatten()]
