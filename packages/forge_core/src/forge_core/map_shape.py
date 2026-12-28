"""HTTP routes for the shape of a map (forge_map.outline) and the optional download of ready outlines."""
from __future__ import annotations

import asyncio
import base64
import binascii
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .i18n import tr

MAX_FILE = 24_000_000              # bytes of a picture or an SVG
_SLOTS = asyncio.Semaphore(2)


class TraceBody(BaseModel):
    """One source: `data` (a file, base64), `asset` or `ready`."""

    data: str | None = Field(None, max_length=MAX_FILE * 4 // 3 + 200, description="base64, or a data URL")
    name: str = Field("", max_length=200)
    asset: str | None = Field(None, max_length=200)
    ready: str | None = Field(None, max_length=80)
    mode: Literal["auto", "alpha", "background", "dark", "light"] = "auto"
    tolerance: float = Field(0.5, ge=0.01, le=0.99)
    detail: float = Field(0.002, ge=0, le=0.1)
    smooth: bool = False
    holes: bool = False
    min_piece: float = Field(0.001, ge=0, le=1)


class ShapeBody(BaseModel):
    doc: dict[str, Any]
    outline: dict[str, Any] | None = Field(None, description="new outline (empty = as it is)")
    body: dict[str, Any] | None = None
    size: tuple[float, float] | None = None
    keep: Literal["place", "stretch"] = "place"
    remove_outside: bool = False


class EdgeBody(BaseModel):
    doc: dict[str, Any]


def map_shape_router(projects) -> APIRouter:
    r = APIRouter()

    def project_or_404(slug: str):
        try:
            return projects.resolve(slug)
        except (KeyError, FileNotFoundError, ValueError):
            raise HTTPException(404, tr("project not found: {slug}", slug=slug)) from None

    async def work(fn: Callable[[], Any]) -> Any:
        async with _SLOTS:
            try:
                return await asyncio.to_thread(fn)
            except ValueError as e:                 # pydantic's ValidationError included
                raise HTTPException(422, str(e)[:800]) from None

    @r.post("/api/projects/{slug}/map/outline/trace")
    async def map_trace(slug: str, body: TraceBody) -> dict[str, Any]:
        """The outline of a picture, an SVG, a 2D asset or a ready outline, with its proportions."""
        from forge_map import ready_outlines, trace
        from forge_map.assets import AssetResolver

        p = project_or_404(slug)

        def run() -> dict[str, Any]:
            how = dict(mode=body.mode, tolerance=body.tolerance, detail=body.detail, smooth=body.smooth, holes=body.holes,
                       min_piece=body.min_piece)
            if body.ready:
                return ready_outlines.load(p.root.parent, body.ready, body.detail).to_dict()
            if body.asset:
                a = AssetResolver(p, None).resolve(body.asset)
                src = (a.image or a.preview) if a else None
                if src is None:
                    raise ValueError(tr("asset without a picture: {ref}", ref=body.asset))
                return trace.from_file(src, **how, source=f"asset:{body.asset}").to_dict()
            try:
                raw = base64.b64decode((body.data or "").rpartition(",")[2], validate=True)
            except (binascii.Error, ValueError):
                raise ValueError(tr("this file is not a picture or an SVG")) from None
            return trace.from_bytes(raw, **how, source=body.name).to_dict()

        return await work(run)

    @r.get("/api/projects/{slug}/map/outline/ready")
    async def map_ready(slug: str) -> dict[str, Any]:
        """Countries and states that can be used as a shape, when their data is installed."""
        from forge_map import ready_outlines as ro

        root = project_or_404(slug).root.parent
        return {"installed": ro.installed(root), "size": sum(f.size for f in ro.FILES), "license": tr(ro.LICENSE),
                "entries": await work(lambda: ro.entries(root))}

    @r.post("/api/projects/{slug}/map/shape")
    async def map_shape(slug: str, body: ShapeBody) -> dict[str, Any]:
        """The document with another shape, body or size (not saved), and what falls outside."""
        from forge_map import doc as docmod
        from forge_map.fit import drop_outside, info, reshape
        from forge_map.outline import Body, Outline

        project_or_404(slug)

        def run() -> dict[str, Any]:
            d = reshape(docmod.parse(body.doc), Outline.model_validate(body.outline) if body.outline else None,
                        Body.model_validate(body.body) if body.body else None, body.size, body.keep)
            found = info(d)
            if body.remove_outside:
                d = drop_outside(d)
            return {"doc": d.model_dump(mode="json"), "info": found}

        return await work(run)

    @r.post("/api/projects/{slug}/map/edge.bin")
    async def map_edge(slug: str, body: EdgeBody) -> Response:
        """Meters from every height sample to the outline of the map, positive inside: little-endian float32, the same
        grid as heights.bin. Empty (204) when the map is a whole rectangle."""
        import numpy as np
        from forge_map import doc as docmod
        from forge_map.geometry import Grid

        project_or_404(slug)

        def run() -> tuple[bytes, int, int] | None:
            g = Grid(docmod.parse(body.doc))
            if g.outside is None:
                return None
            return np.ascontiguousarray(g.edge, dtype="<f4").tobytes(), g.rows, g.cols

        got = await work(run)
        if got is None:
            return Response(status_code=204)
        return Response(got[0], media_type="application/octet-stream",
                        headers={"X-Rows": str(got[1]), "X-Cols": str(got[2]), "Access-Control-Expose-Headers": "X-Rows, X-Cols"})

    return r


# ---------------------------------------------------------------- Setup

def install_outlines(t, projects_dir: Path) -> None:
    """Downloads the Natural Earth files and checks each one against its hash before it is used."""
    import httpx
    from forge_map import ready_outlines as ro

    from .setup_tasks import _download

    out = ro.folder(projects_dir)
    t.total, base = sum(f.size for f in ro.FILES), 0
    with httpx.Client(timeout=60, follow_redirects=True) as c:
        for f in ro.FILES:
            t.out(tr("downloading {name} → {parent}", name=f.name, parent=out.name))
            tmp = out / (f.name + ".new")
            _download(c, f.url, tmp, t, base)
            if not f.check(tmp):
                tmp.unlink()
                raise RuntimeError(tr("{name} is not the expected file: nothing was installed", name=f.name))
            tmp.replace(out / f.name)
            base += f.size
    t.done = t.total


def map_outline_items(item: type) -> list:
    """The download of the ready outlines, for the Setup catalog."""
    try:
        from forge_map import ready_outlines as ro
    except ImportError:
        return []
    from .config import get_settings

    def check() -> tuple[str, str]:
        return ("ok" if ro.installed(get_settings().projects_dir) else "missing"), ro.LICENSE

    return [item("map:outlines", "maps", "Country and state outlines",
                 "Shapes of every country and of the states of the largest ones, to use as the shape of a map (Natural Earth, "
                 "1:50 million).", "map editor, shape of a map", size=sum(f.size for f in ro.FILES), check=check,
                 install=lambda tm, it: tm.run_python(it.id, it.title, lambda t: install_outlines(t, get_settings().projects_dir)),
                 link=ro.SOURCE, install_label="Download", license=ro.LICENSE, license_use="open")]
