"""Project chat: conversation with a model (local or Claude) that controls Asset Forge — queries pipelines, generates and
edits assets through the normal job queue and shows the results in the conversation itself.

Conversations live in `<project>/.forge/chats/<id>.json`; the generated assets go into the project like any other
(with version, folder and category). 18+ projects do not send previews to the model (as in MCP).
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from . import ai_providers as ai
from .ai_providers import Tool, ToolResult
from .files import replace_file
from .i18n import language_name, tr

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")

SYSTEM = """You are the Asset Forge creation assistant inside the project "{name}". You generate and edit game assets (2D, pixel art, 3D, audio, VFX, video) by calling the tools — they run the real pipelines and save each result as a project asset.

Most used pipelines (see all with list_pipelines):
- image/sprite/icon/object from text: 2d.text2d (params: prompt, asset_type; engine "qwen-image-2.1" when there is written text in the image, telling the user that its license does not allow commercial use); already pixelated: 2d.text2pixel
- edit an existing image by instruction: 2d.edit (params: input_asset, instruction)
- pixelate an existing image: 2d.pixelize (params: input_asset, size); remove background: 2d.remove_bg; upscale: 2d.enhance
- animate a sprite: 2d.animate; 3D from an image: 3d.image_to_3d; from text: 3d.text_to_3d
- animatable 3D character (T-pose without weapons/capes, props separate, skeleton and animations from the library): 3d.character (from an image or mesh); only rig a standing mesh: 3d.character_rig; more animations on a rigged character: 3d.retarget
- 3d.cloud_* run on the user's paid Meshy or Tripo account: use them only when the user asks for Meshy or Tripo by name; otherwise use the local pipelines
- ready-made free asset (common objects, materials, skies): library_search and then library_add, BEFORE generating; generate only what is missing or needs the look of this game
- sound effect: audio.sfx; music: audio.music; retro sound: audio.retro; video: video.generate

How to work:
- Before using a pipeline for the first time in the conversation, call pipeline_params to learn the exact parameter names; then run it with run_pipeline. Do not make up pipeline ids or parameters.
- When the request is about an asset that already exists ("make the chest pixel art", "remove the potion's background", "animate the hero"), use a pipeline that takes that asset in params.input_asset (2d.pixelize, 2d.remove_bg, 2d.edit, 2d.animate…) instead of generating another one from scratch.
- Generation prompts in English, describing only the content: the project style is applied automatically.
- To edit or derive an existing asset, pass params.input_asset = "slug" or "slug@v003" (list_assets/view_asset help find it). Edits save a new version of the same asset; for a separate variation pass `asset` with a new slug.
- After generating, look at the result (you receive the preview) and say in 1–2 sentences what came out; offer adjustments.
- Requests with several pieces: generate one at a time and show them all.
- If a job fails, explain the error in plain language and try to fix it (parameter, another pipeline) at most once.
- Short answers, in the language the user writes in (default: {language}).

Project style: {style}
{system_prompt}"""


def _dir(project) -> Path:
    d = project.root / ".forge" / "chats"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(project, cid: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{8,32}", cid):
        raise KeyError(cid)
    return _dir(project) / f"{cid}.json"


def list_chats(project) -> list[dict[str, Any]]:
    out = []
    for f in sorted(_dir(project).glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({k: c.get(k) for k in ("id", "title", "created", "updated", "provider", "model")}
                   | {"messages": len(c.get("messages", [])), "assets": sum(1 for m in c.get("messages", []) if (m.get("data") or {}).get("asset"))})
    return out


def load(project, cid: str) -> dict[str, Any]:
    p = _path(project, cid)
    if not p.exists():
        raise KeyError(cid)
    return json.loads(p.read_text(encoding="utf-8"))


def save(project, chat: dict[str, Any]) -> None:
    chat["updated"] = time.time()
    p = _path(project, chat["id"])
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(chat, ensure_ascii=False), encoding="utf-8")
    replace_file(tmp, p)


def create(project, provider: str | None = None, model: str | None = None) -> dict[str, Any]:
    cfg = ai.settings("chat")
    chat = {"id": uuid.uuid4().hex[:12], "title": "", "created": time.time(),
            "provider": provider or cfg["provider"], "model": model if model is not None else cfg["model"],
            "effort": cfg["effort"], "messages": []}
    save(project, chat)
    return chat


def delete(project, cid: str) -> None:
    _path(project, cid).unlink(missing_ok=True)


# ---------------------------------------------------------------- tools

def _file_url(project, av, path: str) -> str:
    return f"/files/{project.slug}/assets/{av.slug}/v{av.version:03d}/{path}"


def _asset_card(project, av) -> dict[str, Any]:
    pv = av.preview() or av.primary()
    prim = av.primary()
    return {"ref": av.ref, "slug": av.slug, "version": av.version, "name": av.name or av.slug, "kind": av.kind,
            "modality": av.modality, "project": project.slug,
            "preview": _file_url(project, av, pv.path) if pv else None, "preview_mime": pv.mime if pv else None,
            "primary": _file_url(project, av, prim.path) if prim else None, "primary_mime": prim.mime if prim else None,
            "folder": project.store.get_meta(av.slug).folder}


def _image_for_model(project, av) -> list[str]:
    from .content import is_nsfw

    if is_nsfw(project):
        return []
    for f in [av.preview(), av.primary()]:
        if f and f.path.lower().endswith(IMAGE_EXT):
            return [str(project.store.file_path(av, f))]
    return []


def _summary(project, av) -> str:
    d = {"ref": av.ref, "name": av.name, "kind": av.kind, "modality": av.modality, "pipeline": av.pipeline,
         "prompt": av.prompt, "files": [f.path for f in av.files], "folder": project.store.get_meta(av.slug).folder}
    for k in ("frames", "size", "duration", "model"):
        if (av.extra or {}).get(k) is not None:
            d[k] = av.extra[k]
    return json.dumps(d, ensure_ascii=False)


def tools_for(project, submit_and_wait: Callable[[dict[str, Any]], dict[str, Any]]) -> list[Tool]:
    from .pipeline import get_registry

    reg = get_registry()

    def project_info(_: dict[str, Any]) -> ToolResult:
        s = project.summary()
        st = s.get("style") or {}
        info = {"name": s.get("name"), "style_prompt": st.get("prompt"), "palette": st.get("palette"),
                "system_prompt": (st.get("system_prompt") or "")[:1500], "folders": s.get("folders"),
                "categories": [c.get("id") for c in s.get("categories") or []], "souls": st.get("souls"),
                "nsfw": s.get("nsfw")}
        return ToolResult(json.dumps(info, ensure_ascii=False))

    def list_pipelines(a: dict[str, Any]) -> ToolResult:
        mod = (a.get("modality") or "").strip()
        rows = []
        for p in reg.pipelines.values():
            if mod and p.modality != mod:
                continue
            rows.append({"id": p.id, "title": p.title, "modality": p.modality, "requires_input": p.requires_input,
                         "accepts_input": p.accepts_input, "description": (p.description or "")[:220]})
        return ToolResult(json.dumps(rows, ensure_ascii=False))

    def pipeline_params(a: dict[str, Any]) -> ToolResult:
        p = reg.get(a["pipeline"])
        schema = p.Params.model_json_schema()
        props = {}
        for k, v in (schema.get("properties") or {}).items():
            props[k] = {kk: v[kk] for kk in ("type", "description", "default", "enum", "minimum", "maximum", "anyOf") if kk in v}
        return ToolResult(json.dumps({"pipeline": p.id, "required": schema.get("required", []), "params": props}, ensure_ascii=False)[:12000])

    def run_pipeline(a: dict[str, Any]) -> ToolResult:
        params = dict(a.get("params") or {})
        for k in ("input_asset", "prompt", "instruction"):     # smaller models sometimes put them outside params
            if k in a and k not in params:
                params[k] = a[k]
        pipe = reg.get(a["pipeline"])
        allowed = set((pipe.Params.model_json_schema().get("properties") or {}).keys())
        unknown = sorted(set(params) - allowed)
        if unknown:
            return ToolResult(f"parameters that {pipe.id} does not accept: {', '.join(unknown)}. Accepted: {', '.join(sorted(allowed))}. Call "
                              "pipeline_params for details.", is_error=True)
        req = {"project": project.slug, "pipeline": pipe.id, "params": params,
               "asset": a.get("asset") or a.get("output_asset") or None, "name": a.get("name") or None,
               "folder": a.get("folder") or None}
        try:
            job = submit_and_wait(req)
        except Exception as e:  # noqa: BLE001 - validation/policy: goes back to the model to fix
            return ToolResult(f"{type(e).__name__}: {e}. Parameters accepted by {pipe.id}: {', '.join(sorted(allowed))}.", is_error=True)
        if job.get("status") != "done":
            return ToolResult(tr("job {id} finished with {status}: {error}", id=job.get('id'), status=job.get('status'), error=job.get('error')), is_error=True,
                              data={"job": job.get("id")})
        av = project.store.get(job["result"])
        return ToolResult(_summary(project, av), images=_image_for_model(project, av),
                          data={"asset": _asset_card(project, av), "job": job.get("id")})

    def list_assets(a: dict[str, Any]) -> ToolResult:
        rows = project.store.search(q=a.get("query") or "", kind=a.get("kind") or None, folder=a.get("folder") or None,
                                    recursive=True)[: int(a.get("limit") or 20)]
        out = [{"slug": r["slug"], "version": r["version"], "name": r.get("name"), "kind": r.get("kind"),
                "modality": r.get("modality"), "folder": r.get("folder"), "prompt": (r.get("prompt") or "")[:120]} for r in rows]
        return ToolResult(json.dumps(out, ensure_ascii=False))

    def view_asset(a: dict[str, Any]) -> ToolResult:
        av = project.store.get(a["ref"])
        return ToolResult(_summary(project, av), images=_image_for_model(project, av), data={"asset": _asset_card(project, av)})

    def library_search(a: dict[str, Any]) -> ToolResult:
        from .library import service

        r = service.search(a.get("query") or "", a.get("type") or "", a.get("style") or "", collection=a.get("collection") or "", limit=10)
        out: dict[str, Any] = {"items": [{"id": i["id"], "type": i["type"], "title": i["title"], "style": i["style"], "author": i["author"],
                                          "license": i["license"]["name"], "tags": i["tags"][:6]} for i in r["items"]],
                               "total": r["total"], "errors": r["errors"]}
        if not a.get("query") and not a.get("collection"):
            out["collections"] = [{"id": c["id"], "title": c["title"], "style": c["style"]} for c in service.sources()["collections"]]
        return ToolResult(json.dumps(out, ensure_ascii=False))

    def library_add(a: dict[str, Any]) -> ToolResult:
        return run_pipeline({"pipeline": "library.add", "name": a.get("name"), "folder": a.get("folder"),
                             "params": {"item": a["item"], "variant": a.get("variant") or None, "folder": a.get("folder") or ""}})

    def license_report(_: dict[str, Any]) -> ToolResult:
        from .library import register

        r = register.report(project)
        rows = [{"ref": x["ref"], "flags": x["flags"], "sources": [f"{s['title']} / {s['author']} / {s['license_name']}" for s in x["sources"]],
                 "ai": [m["model"] for m in x["ai"]]} for x in r["assets"]]
        return ToolResult(json.dumps({"warnings": r["warnings"], "counts": r["counts"], "assets": rows}, ensure_ascii=False)[:12000])

    def engine_status(_: dict[str, Any]) -> ToolResult:
        from .bridge.status import status

        return ToolResult(json.dumps(status(), ensure_ascii=False))

    def send_to_engine(a: dict[str, Any]) -> ToolResult:
        from .bridge.status import send_to_engine as send

        return ToolResult(json.dumps(send(project, a["refs"], a["engine_project"], a.get("options")), ensure_ascii=False))

    def open_in_blender(a: dict[str, Any]) -> ToolResult:
        from .bridge import blender

        return ToolResult(json.dumps(blender.open_asset(project, a["ref"]), ensure_ascii=False))

    obj = lambda props, req=(): {"type": "object", "properties": props, "required": list(req)}  # noqa: E731
    return [
        Tool("project_info", "Project style, palette, folders and categories.", obj({}), project_info),
        Tool("list_pipelines", "Lists the pipelines (id, title, modality, whether they need an input asset).",
             obj({"modality": {"type": "string", "description": "2d, 3d, audio, vfx, video or pixel (empty = all)"}}), list_pipelines),
        Tool("pipeline_params", "Parameters of a pipeline (types, defaults, options).",
             obj({"pipeline": {"type": "string"}}, ["pipeline"]), pipeline_params),
        Tool("run_pipeline", "Runs a pipeline (generates or edits) and waits for the result; returns the created "
                             "asset with the preview. params.input_asset = 'slug' or 'slug@v002' to edit/derive from "
                             "an asset.",
             obj({"pipeline": {"type": "string"}, "params": {"type": "object", "description": "pipeline parameters"},
                  "asset": {"type": "string", "description": "slug of the output asset (optional)"},
                  "name": {"type": "string", "description": "readable name (optional)"},
                  "folder": {"type": "string", "description": "folder (optional, e.g. Characters/Hero)"}}, ["pipeline", "params"]), run_pipeline),
        Tool("list_assets", "Searches the project's assets by text/type/folder.",
             obj({"query": {"type": "string"}, "kind": {"type": "string"}, "folder": {"type": "string"},
                  "limit": {"type": "integer"}}), list_assets),
        Tool("view_asset", "Details and preview of an asset ('slug' or 'slug@v003').", obj({"ref": {"type": "string"}}, ["ref"]), view_asset),
        Tool("library_search", "Searches free, ready-made assets (CC0): 3D models, PBR materials, HDRI skies and packs. Look here before "
                               "generating a common object. An empty search returns the collections that match visually.",
             obj({"query": {"type": "string", "description": "1-3 words in English"},
                  "type": {"type": "string", "description": "model, material, hdri or pack (empty = all)"},
                  "style": {"type": "string", "description": "lowpoly or realistic (empty = all)"},
                  "collection": {"type": "string"}}), library_search),
        Tool("library_add", "Downloads an item of library_search and saves it as an asset of the project, with source and license recorded.",
             obj({"item": {"type": "string", "description": "id from library_search"},
                  "variant": {"type": "string", "description": "resolution, e.g. 2k (optional)"},
                  "name": {"type": "string"}, "folder": {"type": "string"}}, ["item"]), library_add),
        Tool("license_report", "Sources, licenses and warnings of the project's assets (what needs credit, what forbids commercial use).",
             obj({}), license_report),
        Tool("engine_status", "Connected tools: Unreal versions and the Unreal projects that may receive assets, Blender, Mixamo...", obj({}), engine_status),
        Tool("send_to_engine", "Imports assets into an Unreal project (a few minutes). Ask the user which project first: there is no default. "
                               "options: collision, nanite, character (none, third_person, vr, both)...",
             obj({"refs": {"type": "array", "items": {"type": "string"}}, "engine_project": {"type": "string", "description": "name from engine_status"},
                  "options": {"type": "object"}}, ["refs", "engine_project"]), send_to_engine),
        Tool("open_in_blender", "Opens a 3D asset in the user's Blender for editing.", obj({"ref": {"type": "string"}}, ["ref"]), open_in_blender),
    ]


# ---------------------------------------------------------------- execution

class ChatRunner:
    """One round per conversation at a time, in a thread; notifies the UI over the WebSocket on every message."""

    def __init__(self, submit_and_wait_factory: Callable[[threading.Event], Callable[[dict[str, Any]], dict[str, Any]]],
                 notify: Callable[[dict[str, Any]], None]):
        self.factory = submit_and_wait_factory
        self.notify = notify
        self.running: dict[str, threading.Event] = {}
        self.errors: dict[str, str] = {}
        self._lock = threading.Lock()

    def status(self, cid: str) -> dict[str, Any]:
        return {"running": cid in self.running, "error": self.errors.get(cid)}

    def cancel(self, cid: str) -> bool:
        ev = self.running.get(cid)
        if ev:
            ev.set()
        return bool(ev)

    def send(self, project, cid: str, text: str, *, provider: str | None = None, model: str | None = None,
             effort: str | None = None, images: list[str] | None = None) -> None:
        with self._lock:
            if cid in self.running:
                raise RuntimeError(tr("this conversation is still answering"))
            cancel = threading.Event()
            self.running[cid] = cancel
        self.errors.pop(cid, None)
        chat = load(project, cid)
        if provider:
            chat["provider"] = provider
        if model is not None:
            chat["model"] = model
        if effort:
            chat["effort"] = effort
        if chat["title"] in ("", "Nova conversa"):   # untitled (older chats stored the Portuguese title)
            chat["title"] = (text.strip().splitlines() or [tr("Conversation")])[0][:60]
        chat["messages"].append({"role": "user", "text": text, "images": images or [], "at": time.time()})
        save(project, chat)
        self.notify({"type": "chat", "project": project.slug, "chat": cid})
        threading.Thread(target=self._run, args=(project, cid, chat, cancel), name=f"chat-{cid}", daemon=True).start()

    def _run(self, project, cid: str, chat: dict[str, Any], cancel: threading.Event) -> None:
        try:
            cfg = {"provider": chat["provider"], "model": chat.get("model") or "", "effort": chat.get("effort") or "medium"}
            s = project.summary()
            st = s.get("style") or {}
            system = SYSTEM.format(language=language_name(), name=s.get("name") or project.slug, style=(st.get("prompt") or "(no global style)")[:600],
                                   system_prompt=("Project guidelines: " + st["system_prompt"][:2000]) if st.get("system_prompt") else "")
            history = [m for m in chat["messages"] if m.get("role") in ("user", "assistant", "tool")]
            tools = tools_for(project, self.factory(cancel))

            def on_message(m: dict[str, Any]) -> None:
                m = {**m, "at": time.time()}
                chat["messages"].append(m)
                if m.get("model"):
                    chat["model_used"] = m["model"]
                save(project, chat)
                self.notify({"type": "chat", "project": project.slug, "chat": cid})

            # history is the same list the agent extends; on_message saves the timestamped copy
            ai.run_agent(cfg, system, [dict(m) for m in history], tools, on_message=on_message, cancel=cancel.is_set)
        except Exception as e:  # noqa: BLE001 - the error shows up in the conversation
            self.errors[cid] = f"{type(e).__name__}: {e}"
            chat["messages"].append({"role": "error", "text": str(e), "at": time.time()})
            save(project, chat)
        finally:
            self.running.pop(cid, None)
            self.notify({"type": "chat", "project": project.slug, "chat": cid})
