"""HTTP routes of the map editor (forge_map package, imported on demand).

The editor keeps the map document in the browser and asks the server to evaluate it (terrain, materials, scatter,
render, validators) without saving; saving runs the map.build pipeline through the jobs API like any pipeline.
"""
from __future__ import annotations

import asyncio
import base64
import io
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, ValidationError

from .i18n import tr
from .map_shape import map_shape_router


def _map():
    try:
        import forge_map  # noqa: F401
    except ImportError:
        raise HTTPException(503, tr("forge_map package not installed")) from None
    import forge_map.doc as doc

    return doc


class TemplateBody(BaseModel):
    template: str = "moba"
    theme: str = "verdant_fantasy"
    size: float | None = Field(None, ge=16, le=4096)
    seed: int = 1
    lanes: int | None = Field(None, ge=1, le=3)
    options: dict[str, str] = {}
    density: float = Field(1.0, ge=0, le=4)
    resolution: int | None = Field(None, ge=65, le=2049)
    use_palette: bool = True
    kit: str = Field("", max_length=64, description="model kit for the objects and plants (empty = none)")
    length: float | None = Field(None, ge=16, le=4096, description="meters from top to bottom (empty = as `size`)")
    outline: dict[str, Any] | None = Field(None, description="shape of the map (forge_map.outline.Outline)")
    body: dict[str, Any] | None = Field(None, description="what is under it (forge_map.outline.Body)")


# map evaluations run in worker threads that a client abort cannot stop: at most two at a time
_EVAL_SLOTS = asyncio.Semaphore(2)


class EvalBody(BaseModel):
    doc: dict[str, Any]
    map: str | None = Field(None, max_length=200, description="map asset ref whose folder holds the file: textures")
    size: int = Field(1024, ge=128, le=4096, description="side of the rendered image")
    objects: bool = False          # the editor draws objects itself; base render = terrain + scatter
    scatter: bool = True
    labels: bool = False
    zones: bool = False            # circles of the shrinking safe area
    validate_map: bool = True


class FillBody(BaseModel):
    doc: dict[str, Any]
    prompt: str = Field(max_length=4000)
    use_llm: bool = False
    replace: bool = False


class AssetPlanBody(BaseModel):
    doc: dict[str, Any]
    target: Literal["auto", "2d", "3d"] = "auto"
    kinds: list[str] | None = None


class KitBody(BaseModel):
    doc: dict[str, Any]
    kit: str = Field("starter", max_length=64)
    overwrite: bool = False


class SurfaceBody(BaseModel):
    doc: dict[str, Any]
    map: str | None = Field(None, max_length=200, description="map asset ref (slug@v003) whose folder holds the "
                                                              "materials' file: textures")
    splat_size: int = Field(1024, ge=64, le=2048)
    texture_size: int = Field(1024, ge=128, le=2048)


class ResolveBody(BaseModel):
    refs: list[str]


def _parse(doc_mod, data: dict[str, Any]):
    try:
        return doc_mod.parse(data)
    except ValueError as e:  # pydantic's ValidationError included; also an unknown format
        raise HTTPException(422, tr("invalid map document: {error}", error=str(e)[:800])) from None


def _png_data_url(img) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _file_url(path: Path | None, projects_root: Path) -> str | None:
    """/files/<project>/<relative path> for a file inside a project folder."""
    if path is None:
        return None
    try:
        rel = Path(path).resolve().relative_to(projects_root.resolve())
    except ValueError:
        return None
    return "/files/" + rel.as_posix()


_TEX_CACHE: dict[tuple, bytes] = {}
_TEX_CACHE_MAX = 48
_LOD_SLOTS = asyncio.Semaphore(3)  # each one is a process with its own copy of a model


def build_router(projects) -> APIRouter:
    r = APIRouter()
    r.include_router(map_shape_router(projects))

    def project_or_404(slug: str):
        try:
            return projects.resolve(slug)
        except (KeyError, FileNotFoundError, ValueError):
            raise HTTPException(404, tr("project not found: {slug}", slug=slug)) from None

    @r.get("/api/map/catalog")
    async def map_catalog() -> dict[str, Any]:
        _map()
        from forge_map import fill, kinds, materials, outline, templates, themes

        # titles and descriptions are data of forge_map; their translations live in its locales/pt-BR.json
        def loc(d: Any) -> Any:
            if isinstance(d, list):
                return [loc(x) for x in d]
            if not isinstance(d, dict):
                return d
            return {k: tr(v) if k in ("title", "description") and isinstance(v, str) and v else loc(v) for k, v in d.items()}

        return {**loc(outline.described()), "templates": [loc(t.describe()) for t in templates.TEMPLATES.values()],
                "themes": [loc(t.describe()) for t in themes.THEMES.values()],
                "kinds": [loc(k.to_dict()) for k in kinds.KINDS.values()],
                "materials": [{"id": p.id, "title": tr(p.title), "color": p.color, "color2": p.color2}
                              for p in materials.PRESETS.values()],
                "fill_presets": [{"id": p.id, "title": tr(p.title), "keywords": list(p.keywords[:4])}
                                 for p in fill.PRESETS.values()]}

    @r.get("/api/map/material/{preset}.png")
    async def material_swatch(preset: str, color: str | None = None, color2: str | None = None,
                              size: int = 128) -> Response:
        doc_mod = _map()
        from forge_map import materials

        if preset not in materials.PRESETS:
            raise HTTPException(404, tr("unknown material preset: {preset}", preset=preset))
        m = doc_mod.Material(id="swatch", preset=preset, color=color, color2=color2)
        img = await asyncio.to_thread(materials.procedural_texture, m, max(32, min(512, size)), 0)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "max-age=3600"})

    @r.post("/api/projects/{slug}/map/template")
    async def map_template(slug: str, body: TemplateBody) -> dict[str, Any]:
        """A new map document from a template (not saved)."""
        _map()
        from forge_map.kit import apply as apply_kit
        from forge_map.outline import Body, Outline
        from forge_map.pipelines import tint_to_palette
        from forge_map.templates import TEMPLATES, TemplateParams, generate

        p = project_or_404(slug)
        if body.template not in TEMPLATES:
            raise HTTPException(404, tr("unknown map template: {template}", template=body.template))
        t = TEMPLATES[body.template]

        def make():
            shape = {"outline": Outline.model_validate(body.outline) if body.outline else None,
                     "body": Body.model_validate(body.body) if body.body else None, "length": body.length}
            d = generate(body.template, TemplateParams(**shape, size=body.size or t.default_size, seed=body.seed,
                                                       theme=body.theme, lanes=body.lanes,
                                                       resolution=body.resolution, density=body.density,
                                                       options=body.options))
            style = p.style_for("map")
            if body.use_palette and style.get("palette"):
                tint_to_palette(d, style["palette"])
            return apply_kit(d, body.kit, p.root.parent)[0] if body.kit else d

        try:
            d = await asyncio.to_thread(make)
        except ValueError as e:  # a layout that does not fit the shape; unknown kit, or one that is not installed
            raise HTTPException(422, str(e)) from None
        return {"doc": d.model_dump(mode="json")}

    @r.get("/api/projects/{slug}/map/kits")
    async def map_kits(slug: str) -> list[dict[str, Any]]:
        """Model kits, with their license and whether they are installed."""
        _map()
        from forge_map.kit import describe

        from .i18n import localize

        p = project_or_404(slug)
        return localize(await asyncio.to_thread(describe, p.root.parent))

    @r.post("/api/projects/{slug}/map/kit")
    async def map_use_kit(slug: str, body: KitBody) -> dict[str, Any]:
        """The document with the models of a kit on what has no asset (not saved)."""
        doc_mod = _map()
        from forge_map.kit import apply as apply_kit

        p = project_or_404(slug)
        d = _parse(doc_mod, body.doc)
        try:
            d, n = await asyncio.to_thread(apply_kit, d, body.kit, p.root.parent, body.overwrite)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        return {"doc": d.model_dump(mode="json"), "count": n}

    @r.post("/api/projects/{slug}/map/evaluate")
    async def map_evaluate(slug: str, body: EvalBody) -> dict[str, Any]:
        """Evaluates a document without saving: base render, scatter and validation."""
        doc_mod = _map()
        from forge_map.build import build
        from forge_map.render import RenderOptions, render
        from forge_map.validate import validate

        p = project_or_404(slug)
        d = _parse(doc_mod, body.doc)

        def run() -> dict[str, Any]:
            b = build(d, _map_resolver(p, body.map), with_scatter=body.scatter)
            img = render(b, RenderOptions(size=body.size, objects=body.objects, scatter=body.scatter,
                                          labels=body.labels, zones=body.zones))
            out: dict[str, Any] = {"image": _png_data_url(img), "width": img.width, "height": img.height,
                                   "scatter": [i.to_dict() for i in b.instances],
                                   "height_range_m": round(float(b.height_m.max()), 3)}
            if body.validate_map:
                out["report"] = validate(b).to_dict()
            return out

        async with _EVAL_SLOTS:
            return await asyncio.to_thread(run)

    @r.post("/api/projects/{slug}/map/heights.png")
    async def map_heights(slug: str, body: EvalBody) -> Response:
        """16-bit grayscale heights of a document (the 3D preview of the editor)."""
        doc_mod = _map()
        from forge_map.build import build
        from forge_map.engines.common import height16, png16

        project_or_404(slug)
        d = _parse(doc_mod, body.doc)

        def run() -> bytes:
            b = build(d, None, with_scatter=False)
            rows, cols = b.grid.shape
            h16, _ = height16(b, rows, cols)
            buf = io.BytesIO()
            png16(h16).save(buf, "PNG")
            return buf.getvalue()

        async with _EVAL_SLOTS:
            return Response(await asyncio.to_thread(run), media_type="image/png")

    @r.post("/api/projects/{slug}/map/heights.bin")
    async def map_heights_bin(slug: str, body: EvalBody) -> Response:
        """Heights in meters as little-endian float32, row-major (row 0 = map top, corners on the map corners), with
        X-Rows / X-Cols headers: full precision for the 3D view (a 16-bit PNG is decoded to 8 bits by browsers)."""
        doc_mod = _map()
        import numpy as np
        from forge_map.terrain import evaluate, water_mask

        project_or_404(slug)
        d = _parse(doc_mod, body.doc)

        def run() -> tuple[bytes, int, int, str]:
            hm, g = evaluate(d)
            meters = hm * d.terrain.height_scale
            water = ""
            # the sea only: rivers and lakes have surfaces of their own (/map/water)
            if d.terrain.water_level is not None and float(water_mask(d, hm, g).max()) >= 0.5:
                water = f"{d.terrain.water_level * d.terrain.height_scale:.3f}"
            m = np.ascontiguousarray(meters, dtype="<f4")
            return m.tobytes(), g.rows, g.cols, water

        async with _EVAL_SLOTS:
            data, rows, cols, water = await asyncio.to_thread(run)
        return Response(data, media_type="application/octet-stream",
                        headers={"X-Rows": str(rows), "X-Cols": str(cols), "X-Water": water,
                                 "Access-Control-Expose-Headers": "X-Rows, X-Cols, X-Water"})

    @r.post("/api/projects/{slug}/map/water")
    async def map_water(slug: str, body: EvalBody) -> dict[str, Any]:
        """Rivers, waterfalls and lakes: meshes (glTF frame, base64 arrays; v grows along the flow), the textures they
        use, a coarse grid of water levels (NaN = dry) and what each river came to."""
        from urllib.parse import urlencode

        doc_mod = _map()
        import numpy as np
        from forge_map import water as wat
        from forge_map.build import build

        project_or_404(slug)
        d = _parse(doc_mod, body.doc)

        def b64(a, dtype: str) -> str:
            return base64.b64encode(np.ascontiguousarray(a, dtype=dtype).tobytes()).decode("ascii")

        def texture(m) -> dict[str, Any]:
            q = {"preset": m.preset, "size": 512, "seed": d.seed, "id": m.id,
                 **{k: getattr(m, k) for k in ("color", "color2", "texture") if getattr(m, k)}}
            if body.map:
                q["map"] = body.map
            base = f"/api/projects/{slug}/map/material.png?"
            return {"albedo_url": base + urlencode(q), "normal_url": base + urlencode({**q, "normal": 1}),
                    "tiling": m.tiling, "roughness": m.roughness, "glow": m.preset == "lava"}

        def run() -> dict[str, Any]:
            b_ = build(d, None, with_scatter=False)
            g, w = b_.grid, b_.grid.water
            found = b_.water_bodies()
            looks = wat.looks(d)
            used = {p.material for b in found for p in b.parts}
            k = max(1, (max(g.shape) - 1) // 256)
            return {
                "bodies": [{"id": b.id, "kind": b.kind, "opacity": b.opacity, "flow": b.flow, "parts": [
                    {"material": p.material, "role": p.role, "position": b64(p.vertices, "<f4"),
                     "normal": b64(p.normals, "<f4"), "uv": b64(p.uv, "<f4"), "index": b64(p.faces, "<u4")}
                    for p in b.parts]} for b in found],
                "materials": {i: texture(looks[i]) for i in used},
                "level": {"rows": len(range(0, g.rows, k)), "cols": len(range(0, g.cols, k)), "step": k,
                          "data": b64(w.surface[::k, ::k], "<f4")} if found else None,
                "rivers": [{"id": i, "reversed": r.reversed, "missing": r.missing, "length": round(float(r.s[-1]), 1),
                            "depth": round(float(r.depth.max()), 2),
                            "falls": [{"x": round(f.x, 2), "y": round(f.y, 2), "height": round(f.height, 2)}
                                      for f in (r.fall(j) for j in r.falls)]} for i, r in w.rivers.items()],
                "lakes": [{"id": i, "missing": k_.missing, "level": round(k_.level, 2)} for i, k_ in w.lakes.items()]}

        async with _EVAL_SLOTS:
            return await asyncio.to_thread(run)

    @r.post("/api/projects/{slug}/map/volumes")
    async def map_volumes(slug: str, body: EvalBody) -> dict[str, Any]:
        """Meshes of the floating islands, bridges and tunnels (glTF frame, base64 arrays), the island tops as height
        grids, the tunnel floors as lines, and the terrain cells left out at the tunnel mouths."""
        doc_mod = _map()
        import numpy as np
        from forge_map.build import build
        from forge_map.mesh import mesh_grid

        project_or_404(slug)
        d = _parse(doc_mod, body.doc)

        def b64(a, dtype: str) -> str:
            return base64.b64encode(np.ascontiguousarray(a, dtype=dtype).tobytes()).decode("ascii")

        def run() -> dict[str, Any]:
            b_ = build(d, None, with_scatter=False)
            g, v = b_.grid, b_.volumes
            cells = np.argwhere(g.holes) if g.holes is not None else np.zeros((0, 2))
            return {
                "volumes": [{"id": m.id, "kind": m.kind, "layer": m.layer, "parts": [
                    {"material": p.material, "role": p.role, "color": p.color, "position": b64(p.vertices, "<f4"),
                     "normal": b64(p.normals, "<f4"), "uv": b64(p.uv, "<f4"), "index": b64(p.faces, "<u4")}
                    for p in m.parts]} for m in b_.volume_meshes(mesh_grid(b_, 513))],     # the grid of the 3D view
                "islands": [{"id": i, "x0": s.x0, "y0": s.y0, "cell": s.cell, "rows": s.top.shape[0],
                             "cols": s.top.shape[1], "altitude": round(s.altitude, 3), "top": b64(s.top, "<f4"),
                             "edge": b64(s.edge, "<f4"), "bottom": round(float(s.bottom.min()), 3)}
                            for i, s in v.islands.items()],
                "bridges": [{"id": i, "width": b.bridge.width, "line": np.round(b.line, 3).tolist()}
                            for i, b in v.bridges.items()],
                "tunnels": [{"id": i, "width": t.tunnel.width, "height": t.tunnel.height, "roof": t.roof,
                             "line": np.round(t.at(t.s), 3).tolist(), "s": np.round(t.s, 3).tolist()}
                            for i, t in v.tunnels.items()],
                "holes": cells.astype(int).tolist()}

        async with _EVAL_SLOTS:
            return await asyncio.to_thread(run)

    def _map_resolver(p, map_ref: str | None):
        from forge_map.assets import AssetResolver

        vdir = None
        if map_ref:
            try:
                av = p.store.get(map_ref)
                vdir = p.store.version_dir(av.slug, av.version)
            except (FileNotFoundError, KeyError, ValueError):
                vdir = None
        return AssetResolver(p, vdir)

    @r.post("/api/projects/{slug}/map/surface")
    async def map_surface(slug: str, body: SurfaceBody) -> dict[str, Any]:
        """Splat maps (RGBA, 4 materials each) and per-material texture URLs of a document, for the 3D view."""
        from urllib.parse import urlencode

        doc_mod = _map()
        from forge_map import materials as mat
        from forge_map import surface
        from forge_map.earth_cut import CUT
        from forge_map.geometry import Grid
        from forge_map.terrain import evaluate

        p = project_or_404(slug)
        d = _parse(doc_mod, body.doc)

        def run() -> dict[str, Any]:
            hm, g = evaluate(d, Grid(d))
            w = mat.weights(d, hm, g)
            # raw RGBA bytes, not PNG: browsers premultiply a PNG's alpha when decoding it, and the 4th weight channel
            # would lose every material under a low alpha
            pages = surface.splat_images(w, body.splat_size)
            sw, sh = pages[0].size
            splat = ["data:application/octet-stream;base64," + base64.b64encode(im.convert("RGBA").tobytes()).decode()
                     for im in pages]
            # the cut through the ground on the walls of the map is not painted on the terrain: it has no splat channel
            sides = [d.material(CUT)] if d.body is not None and d.body.kind != "none" else []
            mats = surface.describe(d)
            walls = [{"id": m.id, "roughness": m.roughness} for m in sides]
            for m, info in zip([*d.materials, *sides], [*mats, *walls]):
                q = {"preset": m.preset, "size": body.texture_size, "seed": d.seed, "id": m.id}
                for k in ("color", "color2", "texture"):
                    if getattr(m, k):
                        q[k] = getattr(m, k)
                if body.map:
                    q["map"] = body.map
                base = f"/api/projects/{slug}/map/material.png?"
                info["albedo_url"] = base + urlencode(q)
                info["normal_url"] = base + urlencode({**q, "normal": 1})
            return {"splat": splat, "splat_width": sw, "splat_height": sh, "materials": mats, "walls": walls}

        async with _EVAL_SLOTS:
            return await asyncio.to_thread(run)

    @r.get("/api/projects/{slug}/map/material.png")
    async def map_material_texture(slug: str, preset: str = "grass", id: str = "m", color: str | None = None,
                                   color2: str | None = None, texture: str | None = None, map: str | None = None,
                                   normal: bool = False, size: int = 1024, seed: int = 0) -> Response:
        """A material's seamless albedo (or normal map, OpenGL): its texture asset/file, else the procedural preset."""
        doc_mod = _map()
        from forge_map import surface

        p = project_or_404(slug)
        try:
            m = doc_mod.Material(id=id[:64] or "m", preset=preset, color=color, color2=color2, texture=texture)
        except ValueError as e:
            raise HTTPException(422, str(e)[:400]) from None
        size = max(128, min(2048, size))
        key = (slug, preset, id, color, color2, texture, map, normal, size, seed)

        def run() -> bytes:
            if key in _TEX_CACHE:
                return _TEX_CACHE[key]
            mm = surface.material_maps(m, _map_resolver(p, map).file, max_side=size, procedural_size=size, seed=seed)
            buf = io.BytesIO()
            (mm.normal if normal else mm.albedo).save(buf, "PNG")
            data = buf.getvalue()
            if len(_TEX_CACHE) >= _TEX_CACHE_MAX:
                _TEX_CACHE.pop(next(iter(_TEX_CACHE)))
            _TEX_CACHE[key] = data
            return data

        async with _EVAL_SLOTS:
            data = await asyncio.to_thread(run)
        return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=600"})

    @r.post("/api/projects/{slug}/map/fill-plan")
    async def map_fill_plan(slug: str, body: FillBody) -> dict[str, Any]:
        """Parses a fill prompt and returns the plan and the document with it applied (not saved)."""
        doc_mod = _map()
        from forge_map import fill

        project_or_404(slug)
        d = _parse(doc_mod, body.doc)

        def run() -> dict[str, Any]:
            fp = fill.plan(body.prompt, d, body.use_llm)
            return {"plan": fp.to_dict(), "doc": fill.apply(d, fp, body.replace).model_dump(mode="json")}

        async with _EVAL_SLOTS:
            return await asyncio.to_thread(run)

    @r.post("/api/projects/{slug}/map/asset-plan")
    async def map_asset_plan(slug: str, body: AssetPlanBody) -> dict[str, Any]:
        """Generation jobs for the object kinds that still have no asset, in the project style (and Souls)."""
        doc_mod = _map()
        from forge_map import asset_plan

        p = project_or_404(slug)
        d = _parse(doc_mod, body.doc)
        souls = bool(getattr(p.config, "souls", None))
        return {"souls": souls, "needed": dict(asset_plan.needed(d)),
                "jobs": asset_plan.plan(d, souls=souls, target=body.target, kinds=body.kinds)}

    @r.post("/api/projects/{slug}/map/kit-plan")
    async def map_kit_plan(slug: str, body: AssetPlanBody) -> dict[str, Any]:
        """Every kind that still needs its own 3D model, in two steps (picture, then model), with what already exists."""
        doc_mod = _map()
        from forge_map import asset_plan
        from forge_map.assets import AssetResolver

        p = project_or_404(slug)
        d = _parse(doc_mod, body.doc)
        root = p.root.parent

        def run() -> list[dict[str, Any]]:
            res = AssetResolver(p)
            items = asset_plan.batch(d, souls=bool(getattr(p.config, "souls", None)), kinds=body.kinds)
            for it in items:
                it["title"] = tr(it["title"])
                pic, mesh = res.resolve(it["concept"]["asset"]), res.resolve(it["asset"])
                it["concept_ref"] = pic.ref if pic else None
                it["concept_url"] = _file_url(pic.image or pic.preview, root) if pic else None
                it["model_ref"] = it["asset"] if mesh and mesh.is_3d else None
                it["model_url"] = _file_url(mesh.preview, root) if mesh and mesh.is_3d else None
            return items

        return {"items": await asyncio.to_thread(run)}

    @r.post("/api/projects/{slug}/map/resolve")
    async def map_resolve(slug: str, body: ResolveBody) -> dict[str, Any]:
        """Information about asset references (this or other projects: 'other-project:slug@v003')."""
        _map()
        from forge_map.assets import AssetResolver

        p = project_or_404(slug)
        from urllib.parse import urlencode

        from forge_map import lods

        res = AssetResolver(p)
        root = p.root.parent
        out: dict[str, Any] = {}

        def lod_info(a) -> dict[str, Any]:
            n, pending = lods.request(a, root)
            pinned = f"{a.project}:{a.slug}@v{a.version:03d}"  # a fixed version: the browser can keep the file
            return {"lods_pending": pending,
                    "lod_urls": [f"/api/projects/{slug}/map/lod.glb?" + urlencode({"ref": pinned, "level": i, "r": lods.VERSION})
                                 for i in range(1, n + 1)]}

        for ref in body.refs[:500]:
            a = res.resolve(ref)
            if a is None:
                out[ref] = None
                continue
            out[ref] = {"project": a.project, "slug": a.slug, "version": a.version, "modality": a.modality,
                        "kind": a.kind, "name": a.name, "is_3d": a.is_3d,
                        "preview_url": _file_url(a.preview or a.image, root),
                        "top_url": _file_url(a.top, root), "top_radius": a.top_radius,
                        "image_url": _file_url(a.image, root), "mesh_url": _file_url(a.mesh, root),
                        **lod_info(a)}
        return out

    @r.get("/api/projects/{slug}/map/lod.glb")
    async def map_lod(slug: str, ref: str, level: int = 1) -> FileResponse:
        """A lighter copy of a 3D model for the distance (see lod_urls in /map/resolve); the model itself when it could
        not be reduced."""
        _map()
        from forge_map import lods
        from forge_map.assets import AssetResolver

        p = project_or_404(slug)
        a = AssetResolver(p).resolve(ref)
        if a is None or a.mesh is None:
            raise HTTPException(404, tr("asset not found: {asset}", asset=ref))
        async with _LOD_SLOTS:
            files = await asyncio.to_thread(lods.ensure, a, p.root.parent)
        if files and 1 <= level <= len(files):
            return FileResponse(files[level - 1], media_type="model/gltf-binary",
                                headers={"Cache-Control": "max-age=31536000, immutable"})
        return FileResponse(a.mesh, media_type="model/gltf-binary", headers={"Cache-Control": "no-cache"})

    return r
