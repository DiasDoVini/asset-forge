"""Routes of the paid 3D services (Meshy, Tripo): API keys, balance, animation presets and cost of a request."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError

from . import cloud3d, user_settings
from .i18n import tr
from .pipeline import get_registry


class KeyBody(BaseModel):
    key: str


class EstimateBody(BaseModel):
    pipeline: str
    params: dict[str, Any] = {}


def _provider(name: str) -> str:
    if name not in cloud3d.PROVIDERS:
        raise HTTPException(404)
    return name


def build_router() -> APIRouter:
    r = APIRouter()

    @r.get("/api/cloud3d")
    async def services() -> list[dict[str, Any]]:
        return list(await asyncio.gather(*(asyncio.to_thread(cloud3d.describe, p) for p in cloud3d.PROVIDERS)))

    @r.put("/api/cloud3d/{provider}/key")
    async def set_key(provider: str, body: KeyBody) -> dict[str, Any]:
        key = body.key.strip()
        _provider(provider)
        if not key or not key.isascii() or any(c.isspace() for c in key):
            raise HTTPException(400, tr("this does not look like an API key"))
        try:
            await asyncio.to_thread(cloud3d.client(provider, key).account)
        except cloud3d.CloudError as e:
            raise HTTPException(400, str(e)) from None
        user_settings.update(cloud3d.SECTION, **{f"{provider}_key": key})
        return await asyncio.to_thread(cloud3d.describe, provider)

    @r.delete("/api/cloud3d/{provider}/key")
    async def del_key(provider: str) -> dict[str, Any]:
        user_settings.update(cloud3d.SECTION, **{f"{_provider(provider)}_key": None})
        return await asyncio.to_thread(cloud3d.describe, provider)

    @r.get("/api/cloud3d/meshy/animations")
    async def animations(search: str = "") -> list[dict[str, Any]]:
        try:
            return await asyncio.to_thread(lambda: cloud3d.Meshy().animations(search.strip()[:80]))
        except cloud3d.CloudError as e:
            raise HTTPException(400, str(e)) from None

    @r.post("/api/cloud3d/estimate")
    async def estimate(body: EstimateBody) -> dict[str, Any]:
        """Credits a request would use, from the providers' published prices. Contacts nobody."""
        try:
            pipeline = get_registry().get(body.pipeline)
            credits = pipeline.credits(pipeline.Params.model_validate(body.params)) if hasattr(pipeline, "credits") else None
        except KeyError:
            raise HTTPException(404) from None
        except (ValidationError, ValueError) as e:
            errors = e.errors()[0]["msg"] if isinstance(e, ValidationError) else str(e)
            return {"credits": None, "error": errors.removeprefix("Value error, ")}
        return {"credits": credits, "error": None}

    return r
