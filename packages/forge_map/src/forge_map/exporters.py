"""Map exporters: Godot 4, Unity, Unreal Engine 5, Tiled (2D) and the raw data package."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field

from forge_core.i18n import tr
from forge_core.pipeline import ExportContext, Exporter, ExportParams

from . import doc as docmod
from .assets import AssetResolver
from .build import Built, build
from .render import RenderOptions, render


def _built(ctx: ExportContext) -> Built:
    files = [f for f in ctx.files() if f.name == "map.json"]
    if not files:
        raise ValueError(tr("asset has no map.json"))
    d = docmod.parse(files[0].read_text(encoding="utf-8"))
    return build(d, AssetResolver(ctx.project, ctx.version_dir))


class EngineParams(ExportParams):
    include_scatter: bool = Field(True, description="also place the scatter instances (trees, rocks, lamps...)")
    topdown_size: int = Field(2048, ge=256, le=8192, description="side of the top-down picture in the package")
    include_nav: bool = Field(True, description="navigation: nav.png overlay, a navmesh setup to bake in the engine and "
                                                "colliders/obstacles on blocking objects")
    texture_size: int = Field(2048, ge=256, le=4096, description="maximum side of each material texture (AI or picked "
                                                                 "textures keep their own size up to it; procedural "
                                                                 "ones are made at 1024)")
    include_lods: bool = Field(True, description="lighter copies of the 3D models for the distance: a LODGroup in Unity, "
                                                 "engine-made LODs in Unreal (Godot makes its own on import)")


class GodotExport(Exporter):
    id = "map.godot"
    title = "Godot 4 scene"
    description = ("A .tscn with the terrain mesh, water, assets (glTF), placeholders and lights, plus a Terrain3D "
                   "heightmap and splat maps. Copy the folder into the project.")
    kinds = {"map"}
    Params = EngineParams

    def run(self, ctx: ExportContext, p: EngineParams) -> list[Path]:
        from .engines import godot

        b = _built(ctx)
        return godot.export(b, ctx.out_dir, render(b, RenderOptions(size=p.topdown_size)), p.include_scatter,
                          include_nav=p.include_nav, texture_size=p.texture_size)


class UnityExport(Exporter):
    id = "map.unity"
    title = "Unity terrain"
    description = ("RAW 16-bit heightmap, splat maps and terrain layers, with an editor script (Tools > Asset "
                   "Forge) that builds the Terrain and places assets, placeholders and lights.")
    kinds = {"map"}
    Params = EngineParams

    def run(self, ctx: ExportContext, p: EngineParams) -> list[Path]:
        from .engines import unity

        b = _built(ctx)
        return unity.export(b, ctx.out_dir, render(b, RenderOptions(size=p.topdown_size)), p.include_scatter,
                          include_nav=p.include_nav, texture_size=p.texture_size, include_lods=p.include_lods)


class UnrealParams(EngineParams):
    target: Literal["auto", "desktop", "vr"] = Field("auto", description="what the level is made for: vr uses a lighter "
                                                     "terrain and materials, a painted sky, few lights and player "
                                                     "starts on the floor (auto = by the map's template)")


class UnrealExport(Exporter):
    id = "map.unreal"
    title = "Unreal Engine 5 level"
    description = ("A package with one Python script that builds the finished level in the editor: painted Landscape, "
                   "water, models, spawn points and triggers, light and navigation. On Unreal 5.9 or newer; older "
                   "versions get the terrain as a mesh.")
    kinds = {"map"}
    Params = UnrealParams

    def run(self, ctx: ExportContext, p: UnrealParams) -> list[Path]:
        from .engines import unreal

        b = _built(ctx)
        return unreal.export(b, ctx.out_dir, render(b, RenderOptions(size=p.topdown_size)), p.include_scatter,
                          include_nav=p.include_nav, texture_size=p.texture_size, include_lods=p.include_lods, target=p.target)


class TiledParams(ExportParams):
    pixels_per_meter: float = Field(16.0, ge=1, le=128)
    tile_size: int = Field(32, ge=8, le=256)


class TiledExport(Exporter):
    id = "map.tiled"
    title = "Tiled map (2D)"
    description = "Top-down picture as an image layer plus object layers (objects, scatter, regions, paths) in .tmj."
    kinds = {"map"}
    Params = TiledParams

    def run(self, ctx: ExportContext, p: TiledParams) -> list[Path]:
        from .engines import tiled

        b = _built(ctx)
        W, H = b.doc.size
        size = int(max(W, H) * p.pixels_per_meter)
        return tiled.export(b, ctx.out_dir, render(b, RenderOptions(size=min(8192, max(256, size)))),
                            p.pixels_per_meter, p.tile_size)


class TopdownParams(ExportParams):
    size: int = Field(4096, ge=256, le=8192)
    labels: bool = True
    objects: bool = True


class TopdownExport(Exporter):
    id = "map.topdown"
    title = "Top-down picture"
    description = "High-resolution top-down render, optionally with object names."
    kinds = {"map"}
    Params = TopdownParams

    def run(self, ctx: ExportContext, p: TopdownParams) -> list[Path]:
        b = _built(ctx)
        from .engines.common import safe_name

        out = Path(ctx.out_dir) / f"{safe_name(b.doc.name)}_topdown.png"
        render(b, RenderOptions(size=p.size, labels=p.labels, objects=p.objects)).save(out)
        return [out]


EXPORTERS: list[Exporter] = [GodotExport(), UnityExport(), UnrealExport(), TiledExport(), TopdownExport()]
