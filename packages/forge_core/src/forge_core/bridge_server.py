"""Routes of the connected tools: Unreal projects and sends, Blender, and the loop with Mixamo, AccuRIG and Cascadeur."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from .bridge import BridgeError, blender, inbox, unreal, unreal_find
from .bridge.status import status
from .bridge.unreal_stage import UnrealOptions
from .i18n import localize, tr
from .setup_tasks import Task, TaskManager


class PathBody(BaseModel):
    path: str = ""


class LiveBody(BaseModel):
    path: str
    live: bool


class FoldersBody(BaseModel):
    folders: list[str]


class SendBody(BaseModel):
    refs: list[str] = Field(min_length=1, max_length=500)
    uproject: str
    options: dict[str, Any] = {}
    mode: Literal["auto", "headless", "live"] = "auto"


class RefBody(BaseModel):
    ref: str


class HandOffBody(BaseModel):
    ref: str
    tool: str


class AttachBody(BaseModel):
    file: str
    slug: str | None = None
    options: dict[str, Any] = {}


def build_router(projects, tm: TaskManager | None = None) -> APIRouter:
    r = APIRouter()
    tm = tm or TaskManager()
    results: dict[str, dict[str, Any]] = {}

    async def call(fn, *args, **kw) -> Any:
        try:
            return await asyncio.to_thread(fn, *args, **kw)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from None
        except (BridgeError, ValidationError, ValueError, OSError) as e:
            raise HTTPException(400, str(e)) from None

    async def resolve(pid: str):
        return await call(projects.resolve, pid)

    def view(t: Task) -> dict[str, Any]:
        return {**t.as_dict(with_log=True), "result": results.get(t.id)}

    @r.get("/api/bridge")
    async def overview() -> dict[str, Any]:
        return localize(await call(status))

    @r.get("/api/bridge/unreal/options")
    async def options() -> dict[str, Any]:
        return localize(UnrealOptions.model_json_schema())

    @r.post("/api/bridge/unreal/engines")
    async def add_engine(body: PathBody) -> dict[str, Any]:
        return (await call(unreal_find.add_engine, body.path)).model_dump()

    @r.post("/api/bridge/unreal/projects")
    async def add_project(body: PathBody) -> dict[str, Any]:
        return await call(unreal_find.add_project, body.path)

    @r.delete("/api/bridge/unreal/projects")
    async def remove_project(path: str) -> dict[str, Any]:
        await call(unreal_find.remove_project, path)
        return {"removed": True}

    @r.put("/api/bridge/unreal/live")
    async def live(body: LiveBody) -> dict[str, Any]:
        return await call(unreal_find.set_live, body.path, body.live)

    @r.post("/api/bridge/unreal/open")
    async def open_editor(body: PathBody) -> dict[str, Any]:
        return await call(unreal.open_editor, body.path)

    @r.post("/api/projects/{pid}/bridge/unreal/send")
    async def send(pid: str, body: SendBody) -> dict[str, Any]:
        p = await resolve(pid)
        row = await call(unreal_find.find_registered, body.uproject)         # fail now, not inside the task
        opts = await call(UnrealOptions.model_validate, body.options)
        name = Path(row["path"]).stem
        item = f"unreal:{row['path']}"
        if tm.active(item):
            raise HTTPException(409, tr("another send to this project is still running"))

        def work(t: Task) -> None:
            res = unreal.send(p, body.refs, row["path"], opts, mode=body.mode, log=t.out, cancel=t.cancel.is_set)
            results[t.id] = res
            done = sum(bool(i["ok"]) for i in res["items"])
            t.out(tr("{done} of {total} asset(s) are in {name}", done=done, total=len(res["items"]), name=name))

        return view(tm.run_python(item, tr("Send to {name}", name=name), work))

    @r.get("/api/bridge/tasks/{tid}")
    async def task(tid: str) -> dict[str, Any]:
        t = tm.get(tid)
        if t is None:
            raise HTTPException(404, tr("task not found"))
        return view(t)

    @r.post("/api/bridge/tasks/{tid}/cancel")
    async def cancel(tid: str) -> dict[str, Any]:
        return {"cancelled": tm.cancel(tid)}

    # ---------------------------------------------------------------- Blender

    @r.put("/api/bridge/blender")
    async def set_blender(body: PathBody) -> dict[str, Any] | None:
        return await call(blender.set_path, body.path)

    @r.post("/api/projects/{pid}/bridge/blender/open")
    async def open_blender(pid: str, body: RefBody) -> dict[str, Any]:
        return await call(blender.open_asset, await resolve(pid), body.ref)

    @r.get("/api/projects/{pid}/bridge/blender/returned")
    async def returned(pid: str, slug: str | None = None) -> list[dict[str, Any]]:
        return await call(blender.returned, await resolve(pid), slug.split("@")[0] if slug else None)

    @r.post("/api/projects/{pid}/bridge/blender/bring-back")
    async def bring_back(pid: str, body: RefBody) -> dict[str, Any]:
        av = await call(blender.bring_back, await resolve(pid), body.ref)
        return {"ref": av.ref, "slug": av.slug, "version": av.version}

    # ---------------------------------------------------------------- Mixamo, AccuRIG, Cascadeur

    @r.put("/api/bridge/watched")
    async def watched(body: FoldersBody) -> list[str]:
        return await call(inbox.set_watched, body.folders)

    @r.post("/api/projects/{pid}/bridge/hand-off")
    async def hand_off(pid: str, body: HandOffBody) -> dict[str, Any]:
        return localize(await call(inbox.hand_off, await resolve(pid), body.ref, body.tool))

    @r.get("/api/projects/{pid}/bridge/inbox")
    async def scan(pid: str) -> dict[str, Any]:
        p = await resolve(pid)
        return {"open": await call(inbox.open_handoffs, p.slug), "files": await call(inbox.scan, p.slug)}

    @r.post("/api/projects/{pid}/bridge/inbox/attach")
    async def attach(pid: str, body: AttachBody) -> dict[str, Any]:
        av = await call(inbox.attach, await resolve(pid), body.file, body.slug, body.options)
        return {"ref": av.ref, "slug": av.slug, "version": av.version, "details": av.extra.get("rig_import")}

    @r.post("/api/projects/{pid}/bridge/inbox/dismiss")
    async def dismiss(pid: str, body: AttachBody) -> dict[str, Any]:
        await resolve(pid)
        await call(inbox.dismiss, body.file)
        return {"ok": True}

    return r
