"""One view of every connected tool, and the calls shared by the server, the CLI, MCP and the chat."""
from __future__ import annotations

from typing import Any

from . import blender, inbox, unreal, unreal_find


def status() -> dict[str, Any]:
    return {"unreal": {"engines": [e.model_dump() for e in unreal_find.engines()], "projects": unreal_find.projects()},
            "blender": blender.find(), "tools": inbox.tools(), "watched": inbox.watched(), "suggested_folder": inbox.suggested()}


def brief(result: dict[str, Any]) -> dict[str, Any]:
    """What an agent needs to know about a finished send."""
    return {"project": result["name"], "engine": result.get("engine"), "mode": result["mode"], "ok": result["ok"],
            "items": [{"ref": i["ref"], "ok": i["ok"], "error": i.get("error"), "facts": i.get("facts"), "warnings": i.get("warnings"),
                       "main": [a["path"] for a in i.get("assets", []) if a["role"] not in ("texture", "material", "shared")]} for i in result["items"]]}


def send_to_engine(project, refs: list[str], engine_project: str, options: dict[str, Any] | None = None, **kw) -> dict[str, Any]:
    return brief(unreal.send(project, refs, engine_project, options or {}, **kw))
