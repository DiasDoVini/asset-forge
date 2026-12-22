"""Choice of the ComfyUI instance for a job: the configured one (FORGE_COMFY_URL, :8188) if it can serve, otherwise
another running Asset Forge instance that can.

"Serve" = respond, have the requested nodes and see the requested files. Without a file list, seeing some model
(diffusion_models/checkpoints) is enough: this rules out a freshly installed ComfyUI with an empty models folder (e.g. the
Comfy Desktop pointing to its default folder), which used to receive the job and fail validation.
"""
from __future__ import annotations

from typing import Any

from .i18n import tr
from .comfy import ComfyError


def _sees_models(c: Any) -> bool:
    return bool(c.models("diffusion_models") or c.models("checkpoints"))


def use_instance(ctx: Any, *, nodes: tuple[str, ...] = (), files: dict[str, str] | None = None,
                 what: str = tr("this pipeline")) -> None:
    """Swaps `ctx.comfy` for an instance that can serve (keeping the safety filter of 18+ projects)."""
    from . import comfy_supervisor as cs
    from .comfy import ComfyClient

    base = ctx.comfy
    cands = [base] + [ComfyClient(i.url, cancel_event=base.cancel_event) for i in cs.INSTANCES if i.url != base.url]
    seen: list[str] = []
    for c in cands:
        if not c.ping():
            continue
        try:
            has_nodes = all(c.object_info(n) for n in nodes)
        except ComfyError:
            has_nodes = False
        if not has_nodes:
            seen.append(tr("{url} (missing nodes {nodes}: old ComfyUI)", url=c.url, nodes=', '.join(nodes)))
            continue
        if files:
            missing = [f"{folder}/{name}" for folder, name in files.items() if name not in c.models(folder)]
            if missing:
                seen.append(tr("{url} (missing {missing})", url=c.url, missing=', '.join(missing)))
                continue
        elif not _sees_models(c):
            seen.append(tr("{url} (sees no models: models folder empty or wrong)", url=c.url))
            continue
        if c is not base:
            c.graph_filter = base.graph_filter      # keeps the 18+ projects policy
            c.meta = dict(getattr(base, "meta", {}) or {})
            ctx._comfy = c
            ctx.log(tr("{what}: using the ComfyUI at {url}", what=what, url=c.url) + (f" ({seen[0]})" if seen else ""))
        return
    raise ComfyError(tr("no running ComfyUI can run {what}. ", what=what)
                     + (tr("Seen: {seen}. ", seen='; '.join(seen)) if seen else tr("No instance responded: start one in Options > ComfyUI. "))
                     + tr("See Setup (models and each ComfyUI's models folder)."))
