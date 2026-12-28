"""Routes of the asset library: search, previews, recognition of downloaded packs and the license register."""
from __future__ import annotations

import asyncio
import zipfile
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .i18n import localize, tr
from .library import licenses, net, packs, register, service
from .project import Project, ProjectRegistry


# only our own texts: the title of an asset is a name, not something to translate
NOTES = frozenset({"note"})
CATALOG = frozenset({"title", "description", "why", "note", "name"})


class InspectBody(BaseModel):
    path: str


class SourceBody(BaseModel):
    title: str = ""
    author: str = ""
    license: str
    license_name: str = ""
    url: str = ""


async def _ask(fn: Callable[..., Any], *args: Any) -> Any:
    """Runs in a thread; what the sources get wrong becomes a message, not a 500."""
    try:
        return await asyncio.to_thread(fn, *args)
    except (KeyError, FileNotFoundError) as e:
        raise HTTPException(404, str(e.args[0]) if isinstance(e, KeyError) and e.args else str(e)) from None
    except net.LibraryError as e:
        raise HTTPException(502, str(e)) from None
    except zipfile.BadZipFile:
        raise HTTPException(400, tr("this is not a valid zip file")) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


def build_router(projects: ProjectRegistry) -> APIRouter:
    r = APIRouter()

    def project_or_404(slug: str) -> Project:
        try:
            return projects.resolve(slug)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from None

    @r.get("/api/library/sources")
    async def sources() -> dict[str, Any]:
        """Sources, collections and licenses. Contacts nobody."""
        return localize(service.sources(), CATALOG)

    @r.get("/api/library/search")
    async def search(q: str = "", type: str = "", style: str = "", source: str = "", use: str = "", collection: str = "",
                     group: str = "", offset: int = 0, limit: int = 30) -> dict[str, Any]:
        return localize(await _ask(service.search, q, type, style, source, use, collection, group, max(0, offset), limit), NOTES)

    @r.get("/api/library/items/{item_id:path}")
    async def details(item_id: str) -> dict[str, Any]:
        return localize(await _ask(service.details, item_id), NOTES)

    @r.get("/api/library/thumb/{item_id:path}")
    async def thumb(item_id: str) -> FileResponse:
        path = await _ask(service.thumb, item_id)
        return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=604800"})

    @r.get("/api/library/preview/{item_id:path}")
    async def preview(item_id: str) -> FileResponse:
        """GLB to look at before adding. Downloads the lightest version, so the UI only asks for it on a click."""
        path = await _ask(service.preview, item_id)
        return FileResponse(path, media_type="model/gltf-binary", headers={"Cache-Control": "private, max-age=86400"})

    @r.get("/api/library/cache")
    async def cache() -> dict[str, Any]:
        return await asyncio.to_thread(net.cache_info)

    @r.delete("/api/library/cache")
    async def clear() -> dict[str, Any]:
        return {"freed": await asyncio.to_thread(net.clear_cache)}

    @r.post("/api/projects/{slug}/library/inspect")
    async def inspect(slug: str, body: InspectBody) -> dict[str, Any]:
        """What a pack sent through /uploads has, whose it is and under which license."""
        uploads = (project_or_404(slug).forge_dir / "uploads").resolve()
        path = Path(body.path).resolve()
        if not path.is_relative_to(uploads) or not path.is_file():
            raise HTTPException(404, tr("file not found: {file}", file=path.name))
        guess, found = await _ask(packs.look, path)
        return {"file": path.name, "path": str(path), **guess.as_dict(), "groups": found.groups()}

    @r.get("/api/projects/{slug}/licenses")
    async def report(slug: str) -> dict[str, Any]:
        return localize(await _ask(register.report, project_or_404(slug)), NOTES)

    @r.get("/api/projects/{slug}/licenses/credits")
    async def credits(slug: str, format: str = "md") -> Response:
        md = format != "txt"
        text = await _ask(register.project_credits, project_or_404(slug), md)
        name, mime = ("THIRD_PARTY.md", "text/markdown") if md else ("CREDITS.txt", "text/plain")
        return Response(text, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @r.put("/api/projects/{slug}/licenses/{ref}")
    async def record(slug: str, ref: str, body: SourceBody) -> dict[str, Any]:
        av = await _ask(register.set_source, project_or_404(slug), ref, body.title, body.author, body.license, body.url, body.license_name)
        return {"ref": av.ref, "license": licenses.get(body.license).describe()}

    return r
