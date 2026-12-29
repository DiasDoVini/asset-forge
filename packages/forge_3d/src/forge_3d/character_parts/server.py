"""Routes of the character builds: their state for the UI, and verdicts. Making things is a job of 3d.character_parts."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from forge_core.i18n import tr
from pydantic import BaseModel, Field

from . import flow


class Verdict(BaseModel):
    approve: list[str] = Field(default_factory=list)
    redo: list[str] = Field(default_factory=list)


def build_router(projects) -> APIRouter:
    r = APIRouter()

    def proj(slug: str):
        try:
            return projects.resolve(slug)
        except FileNotFoundError:
            raise HTTPException(404, tr("project not found: {slug}", slug=slug))

    def view(p, b: flow.Build) -> dict[str, Any]:
        v = flow.view(b)
        for s in v["steps"]:
            path = flow.folder(p) / s["preview"] if s["preview"] else None
            s["preview_url"] = f"/files/{p.slug}/.forge/characters/{s['preview']}?t={int(path.stat().st_mtime)}" if path and path.exists() else None
        return v

    def one(p, name: str) -> flow.Build:
        try:
            return flow.load(p, name)
        except KeyError:
            raise HTTPException(404, tr("character build not found: {name}", name=name))

    @r.get("/api/projects/{slug}/characters")
    async def builds(slug: str) -> list[dict[str, Any]]:
        p = proj(slug)
        return [view(p, b) for b in flow.listed(p)]

    @r.get("/api/projects/{slug}/characters/{name}")
    async def build(slug: str, name: str) -> dict[str, Any]:
        p = proj(slug)
        return view(p, one(p, name))

    @r.post("/api/projects/{slug}/characters/{name}/review")
    async def verdict(slug: str, name: str, body: Verdict) -> dict[str, Any]:
        p = proj(slug)
        b = one(p, name)
        try:
            flow.review(b, body.approve, body.redo)
        except ValueError as e:
            raise HTTPException(422, str(e))
        flow.save(p, b)
        return view(p, b)

    return r
