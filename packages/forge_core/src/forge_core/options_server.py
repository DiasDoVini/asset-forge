"""Routes for the Options screen: system information and control of the ComfyUI instances (status, start, stop,
restart, free VRAM, interrupt, queue, logs and "keep alive" by the `forge up` supervisor)."""
from __future__ import annotations

import asyncio
import os
import platform
import sys
import time
from typing import Any, Callable

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .i18n import tr
from .i18n import localize, tr
from . import comfy_supervisor as cs, i18n, user_settings
from .config import get_settings

START_HOLD = 300.0  # seconds during which the supervisor leaves an instance alone while the server is (re)starting it


class ModelBody(BaseModel):
    model: str | None = None


class AutostartBody(BaseModel):
    value: bool


class LanguageBody(BaseModel):
    language: str | None = None


class FoldersBody(BaseModel):
    folders: list[str]


class StopBody(BaseModel):
    force: bool = False   # stop even with the ComfyUI queue running


def _inst(name: str) -> cs.Instance:
    try:
        return cs.get(name)
    except KeyError as e:
        raise HTTPException(404, str(e)) from None


async def _comfy_post(inst: cs.Instance, path: str, body: dict[str, Any] | None = None) -> None:
    if not cs.port_open(inst.port, 0.5):
        raise HTTPException(409, tr("{name} is stopped", name=inst.name))
    try:
        async with httpx.AsyncClient(base_url=inst.url, timeout=15) as c:
            r = await c.post(path, json=body or {})
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise HTTPException(502, f"{inst.name}: {e}") from None


def build_router(started: str, boot_id: str, active_jobs: Callable[[], list[str]], pipelines: Callable[[], int],
                 errors: Callable[[], dict]) -> APIRouter:
    r = APIRouter()
    settings = get_settings()

    @r.get("/api/system")
    async def system(request: Request) -> dict[str, Any]:
        sup = cs.supervisor_info()
        return {
            "boot_id": boot_id, "started": started, "supervised": os.environ.get("FORGE_SUPERVISED") == "1",
            "comfy_supervisor": sup, "host": settings.host, "port": request.url.port or settings.port, "comfy_url": settings.comfy_url,
            "paths": {"projects": str(settings.projects_dir), "souls": str(settings.souls_dir), "root": str(cs.ROOT),
                      "logs": str(cs.ROOT / ".logs"), "web": str(settings.web_dist) if settings.web_dist else None},
            "env": {k: v for k, v in os.environ.items() if k.startswith("FORGE_")},
            "python": sys.version.split()[0], "platform": platform.platform(),
            "pipelines": pipelines(), "modality_errors": errors(), "active_jobs": active_jobs(),
        }

    @r.get("/api/comfy/instances")
    async def instances() -> list[dict[str, Any]]:
        return localize(list(await asyncio.gather(*(asyncio.to_thread(cs.details, i) for i in cs.INSTANCES))))

    @r.get("/api/comfy/instances/{name}")
    async def instance(name: str) -> dict[str, Any]:
        return localize(await asyncio.to_thread(cs.details, _inst(name)))

    @r.post("/api/comfy/instances/{name}/start")
    async def start(name: str) -> dict[str, Any]:
        inst = _inst(name)
        if not inst.installed:
            raise HTTPException(400, tr("{title} is not installed. {install_hint}", title=inst.title, install_hint=inst.install_hint))
        cs.update_control(name, autostart=True, hold_until=time.time() + START_HOLD)
        if cs.port_open(inst.port, 0.5):
            return {"started": False, "detail": tr("already running")}
        await asyncio.to_thread(cs.start, inst, True)
        return {"started": True}

    @r.post("/api/comfy/instances/{name}/stop")
    async def stop(name: str, body: StopBody | None = None) -> dict[str, Any]:
        inst = _inst(name)
        body = body or StopBody()
        d = await asyncio.to_thread(cs.details, inst)
        if not body.force and d.get("queue", {}).get("running"):
            raise HTTPException(409, tr("{name} is generating right now ({running} queued); use force", name=inst.name, running=d['queue']['running']))
        cs.update_control(name, autostart=False, hold_until=0)   # the supervisor does not start it again
        ok = await asyncio.to_thread(cs.stop, inst)
        if not ok:
            raise HTTPException(500, tr("could not stop {name} (port {port} still open)", name=inst.name, port=inst.port))
        return {"stopped": True}

    @r.post("/api/comfy/instances/{name}/restart")
    async def restart(name: str, body: StopBody | None = None) -> dict[str, Any]:
        inst = _inst(name)
        body = body or StopBody()
        if not inst.installed:
            raise HTTPException(400, tr("{title} is not installed. {install_hint}", title=inst.title, install_hint=inst.install_hint))
        d = await asyncio.to_thread(cs.details, inst)
        if not body.force and d.get("queue", {}).get("running"):
            raise HTTPException(409, tr("{name} is generating right now ({running} queued); use force", name=inst.name, running=d['queue']['running']))
        cs.update_control(name, autostart=True, hold_until=time.time() + START_HOLD)
        if not await asyncio.to_thread(cs.stop, inst):
            raise HTTPException(500, tr("could not stop {name} (port {port} still open)", name=inst.name, port=inst.port))
        await asyncio.to_thread(cs.start, inst, True)
        return {"restarted": True}

    @r.put("/api/comfy/instances/{name}/autostart")
    async def set_autostart(name: str, body: AutostartBody) -> dict[str, Any]:
        _inst(name)
        return cs.update_control(name, autostart=body.value)

    @r.post("/api/comfy/instances/{name}/free")
    async def free(name: str) -> dict[str, Any]:
        await _comfy_post(_inst(name), "/free", {"unload_models": True, "free_memory": True})
        return {"freed": True}

    @r.post("/api/comfy/instances/{name}/interrupt")
    async def interrupt(name: str) -> dict[str, Any]:
        inst = _inst(name)
        await _comfy_post(inst, "/interrupt")
        await _comfy_post(inst, "/queue", {"clear": True})
        return {"interrupted": True}

    @r.get("/api/comfy/instances/{name}/log")
    async def log(name: str, lines: int = 200) -> dict[str, Any]:
        inst = _inst(name)
        return {"path": str(cs._log_path(inst)), "text": await asyncio.to_thread(cs.log_tail, inst, max(1, min(lines, 5000)))}

    # ---- language -----------------------------------------------------------
    def _language() -> dict[str, Any]:
        return {"language": i18n.language(), "saved": i18n.normalize(user_settings.get("ui", "language")),
                "languages": i18n.LANGUAGES, "env": os.environ.get("FORGE_LANG")}

    @r.get("/api/language")
    async def get_language() -> dict[str, Any]:
        return _language()

    @r.put("/api/language")
    async def set_language(body: LanguageBody) -> dict[str, Any]:
        """Language of the UI and of server messages (None = follow the operating system)."""
        try:
            i18n.set_language(body.language)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return _language()

    # ---- local LLM (Ollama): outside ComfyUI ------------------------------
    from . import local_llm

    def _others() -> list[dict[str, Any]]:
        """Other models outside ComfyUI: the vision one (18+ check and Soul analysis) and Claude (API)."""
        from . import critic, safety

        try:
            vision, vdetail = safety._vision_model(), ""
        except safety.VisionGuardError as e:
            vision, vdetail = None, str(e)
        ok, how = critic.api_available()
        return [
            {"id": "vision", "title": tr("Local vision (Ollama)"), "backend": "Ollama", "model": vision, "available": bool(vision),
             "env": "FORGE_VISION_MODEL", "detail": vdetail or (tr("set by FORGE_VISION_MODEL") if os.environ.get("FORGE_VISION_MODEL")
                                                                  else tr("first Ollama model with vision")),
             "used_by": tr("mandatory visual check of 18+ projects; style description and captions of Creator Souls")},
            {"id": "claude", "title": tr("Claude (Anthropic API)"), "backend": "API", "model": critic.MODEL, "available": ok,
             "env": "ANTHROPIC_API_KEY, FORGE_CRITIC_MODEL, FORGE_CRITIC_EFFORT", "detail": how,
             "used_by": tr("advanced generation critic, AI-written shaders and particles, 3d.animate planner")},
        ]

    @r.get("/api/llm")
    async def llm() -> dict[str, Any]:
        d = await asyncio.to_thread(local_llm.details)
        d["others"] = await asyncio.to_thread(_others)
        return localize(d)

    @r.put("/api/llm/model")
    async def llm_choose(body: ModelBody) -> dict[str, Any]:
        """Pins the model used by the prompt assistant (None = automatic)."""
        from . import user_settings

        user_settings.update("local_llm", model=body.model or None)
        return await asyncio.to_thread(local_llm.details)

    @r.post("/api/llm/unload")
    async def llm_unload(body: ModelBody) -> dict[str, Any]:
        if not body.model:
            raise HTTPException(400, tr("specify the model"))
        try:
            await asyncio.to_thread(local_llm.unload, body.model)
        except local_llm.LocalLLMError as e:
            raise HTTPException(502, str(e)) from None
        return {"unloaded": body.model}

    @r.delete("/api/llm/models/{name:path}")
    async def llm_delete(name: str) -> dict[str, Any]:
        try:
            await asyncio.to_thread(local_llm.delete, name)
        except local_llm.LocalLLMError as e:
            raise HTTPException(502, str(e)) from None
        return {"deleted": name}

    # ---- animation library (3D): folders with clip GLBs (Universal Animation Library...) -------------
    def _animlib():
        try:
            from forge_3d import animlib
        except ImportError:
            raise HTTPException(404, tr("3D modality not installed")) from None
        return animlib

    def _library_state() -> dict[str, Any]:
        from . import user_settings

        lib = _animlib()
        files = lib.index()
        return {"folders": user_settings.get("3d", "animation_libraries") or [],
                "searched": [{"path": str(f), "exists": f.is_dir()} for f in lib.folders()],
                "files": [f.describe() for f in files],
                "sets": lib.SETS}

    @r.get("/api/3d/animation-library")
    async def animation_library() -> dict[str, Any]:
        return await asyncio.to_thread(_library_state)

    @r.put("/api/3d/animation-library")
    async def animation_library_folders(body: FoldersBody) -> dict[str, Any]:
        from pathlib import Path

        from . import user_settings

        folders = [f.strip().strip('"') for f in body.folders if f.strip()]
        missing = [f for f in folders if not Path(f).is_dir()]
        if missing:
            raise HTTPException(400, tr("folder not found: {missing}", missing=', '.join(missing)))
        user_settings.update("3d", animation_libraries=folders or None)
        return await asyncio.to_thread(_library_state)

    return r
