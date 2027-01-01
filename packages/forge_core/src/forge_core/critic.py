"""Automatic critic of advanced generation: Claude reviews each iteration's previews and asks for adjustments.

Credentials: the SDK's (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or the `ant auth login` profile).
Without credentials the engine falls back to manual review (agent via MCP or a person in the UI).
"""
from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image

from .i18n import tr
from .i18n import language_name, tr
from .refine import Action, Refiner, RefineSession, Review, session_dir, summarize_history

if TYPE_CHECKING:
    from .project import Project

MODEL = os.environ.get("FORGE_CRITIC_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("FORGE_CRITIC_EFFORT", "high")
MAX_IMAGES = 10

REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "score": {"type": "number", "description": "0 to 10: how well the result meets the brief and the criteria"},
        "verdict": {"type": "string", "enum": ["accept", "revise", "restart"]},
        "summary": {"type": "string"},
        "issues": {"type": "array", "items": {"type": "string"}},
        "next_action": {
            "type": "object",
            "properties": {
                "pipeline": {"type": "string", "description": "id of an allowed action; empty if verdict=accept"},
                "params_json": {"type": "string", "description": "JSON object with the action's parameters"},
                "note": {"type": "string", "description": "why this action solves the problems"},
            },
            "required": ["pipeline", "params_json", "note"],
            "additionalProperties": False,
        },
    },
    "required": ["score", "verdict", "summary", "issues", "next_action"],
    "additionalProperties": False,
}

SYSTEM = """You are an art director and technical expert in game assets. You run an iterative generation loop: on each iteration you receive the brief, the history, the reference images and previews of the current result (for 3D models, renders from several angles), evaluate it and decide the next action.

How to evaluate:
- Compare the result with the brief, the references and each acceptance criterion. Be specific and visual (what is wrong, where, in which views).
- score from 0 to 10. Accept (verdict="accept") when the result meets the brief in a way that is usable in a game; do not chase perfection the tools cannot reach.
- verdict="revise": adjust from the current result (use "$current" as input). verdict="restart": the current result is a dead end; generate again from the references ("$reference"/"$references") with different parameters or prompt.
- Originality: when the result looks like a known character, creature, logo or product of somebody else's game, film, comic or brand and the brief did not ask for that license, say so in issues, name what it resembles and ask for changes in silhouette, colors and emblem.
- Choose ONE next action from the catalog, the one most likely to fix the most serious problems. Do not repeat an action that already failed the same way; change parameters, seed or strategy.
- params_json must follow the action's schema. Accepted placeholders: "$current", "$best", "$reference", "$references".
- Prompts and instructions inside the params in English (generation models understand them better); summary and issues in {language}, short and actionable."""


class CriticError(RuntimeError):
    pass


def api_available() -> tuple[bool, str]:
    """Quick heuristic (no network) for the UI: is any credential configured?"""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True, tr("environment variable")
    if os.environ.get("ANTHROPIC_PROFILE") or (Path.home() / ".config" / "anthropic").exists():
        return True, tr("`ant auth login` profile")
    return False, tr("no ANTHROPIC_API_KEY nor `ant auth login` profile — use manual mode (Claude Code via MCP or you in the UI)")


def _image_block(path: Path, max_side: int = 1024) -> dict[str, Any]:
    im = Image.open(path)
    im.load()
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (128, 128, 128, 255))  # neutral gray: visible transparency
        bg.alpha_composite(im)
        im = bg
    im = im.convert("RGB")
    if max(im.size) > max_side:
        im.thumbnail((max_side, max_side))
    elif max(im.size) < 256:  # pixel art: upscale without smoothing
        k = max(1, 256 // max(im.size))
        im = im.resize((im.width * k, im.height * k), Image.Resampling.NEAREST)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                        "data": base64.standard_b64encode(buf.getvalue()).decode()}}


def _resolve_image(project: "Project", ref: str) -> Path | None:
    p = Path(ref)
    if p.suffix and p.exists():
        return p
    try:
        av = project.store.get(ref)
    except (FileNotFoundError, ValueError):
        return None
    files = project.store.files_of(av, "preview") or project.store.files_of(av, "primary")
    return next((f for f in files if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif")), None)


def _catalog(refiner: Refiner) -> str:
    out = []
    for a in refiner.describe()["actions"]:
        if not a["available"]:
            continue
        props = (a["params_schema"] or {}).get("properties", {})
        brief_props = {k: {kk: v.get(kk) for kk in ("type", "description", "enum", "default") if v.get(kk) is not None}
                       for k, v in props.items()}
        out.append(json.dumps({"pipeline": a["pipeline"], "when_to_use": a["when"], "hints": a["hints"],
                               "params": brief_props}, ensure_ascii=False))
    return "\n".join(out)


def build_messages(project: "Project", s: RefineSession, refiner: Refiner) -> list[dict[str, Any]]:
    it = s.iterations[-1]
    criteria = [*refiner.default_criteria, *s.brief.criteria]
    head = (
        f"BRIEF: {s.brief.prompt}\nACCEPTANCE CRITERIA:\n" + "\n".join(f"- {c}" for c in criteria) + f"\nTARGET SCORE: {s.brief.target_score} | ITERATION {it.n} of at most "
                                                                               f"{s.brief.max_iterations}\nREFINER OPTIONS: {json.dumps(s.brief.params, ensure_ascii=False)}\n\nDOMAIN NOTES "
                                                                               f"({refiner.title or refiner.id}):\n{refiner.critic_guidance()}\n\nALLOWED ACTIONS (one per "
                                                                               f"iteration):\n{_catalog(refiner)}\n\nHISTORY:\n{summarize_history(s)}\n\nCURRENT ITERATION: action {it.action.pipeline} with {json.dumps(it.resolved_params, ensure_ascii=False, default=str)}"
        + (f"\nITERATION ERROR: {it.error}" if it.error else "")
    )
    content: list[dict[str, Any]] = [{"type": "text", "text": head}]
    budget = MAX_IMAGES
    for i, ref in enumerate(s.brief.references[:3]):
        path = _resolve_image(project, ref)
        if path and budget > 0:
            content += [{"type": "text", "text": f"Reference {i + 1} ({ref}):"}, _image_block(path, 768)]
            budget -= 1
    base = session_dir(project, s.id)
    for pv in it.previews[:budget]:
        content += [{"type": "text", "text": f"Result preview — {pv.label or pv.path}:"}, _image_block(base / pv.path)]
    content.append({"type": "text", "text": "Evaluate the current iteration and decide the next action (JSON in the requested format)."})
    return [{"role": "user", "content": content}]


def _call(client: Any, messages: list[dict[str, Any]]) -> Any:
    import anthropic

    kwargs: dict[str, Any] = dict(
        model=MODEL, max_tokens=16000, system=SYSTEM.replace("{language}", language_name()), messages=messages,
        thinking={"type": "adaptive"},
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": REVIEW_SCHEMA}},
    )
    try:
        # server-side fallback: if the model refuses, another model answers in the same call
        return client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
    except anthropic.BadRequestError as e:
        if "fallback" not in str(e).lower():
            raise
        return client.messages.create(**kwargs)


def review_iteration(project: "Project", s: RefineSession, refiner: Refiner) -> Review:
    import anthropic

    from .content import is_nsfw

    if is_nsfw(project):  # 18+ images do not go to the API: manual review in the UI
        raise CriticError(tr("18+ project: the automatic critic (Claude API) is disabled; review manually in the UI"))

    from .pipeline import get_registry
    from .runner import validate_params

    try:
        client = anthropic.Anthropic(max_retries=3, timeout=600)
    except Exception as e:  # no resolvable credential
        raise CriticError(tr("Claude API unavailable: {e}", e=e)) from e
    messages = build_messages(project, s, refiner)
    allowed = {a.pipeline for a in refiner.actions()}
    for attempt in range(3):
        try:
            resp = _call(client, messages)
        except anthropic.AuthenticationError as e:
            raise CriticError(tr("invalid Claude API credential")) from e
        except anthropic.PermissionDeniedError as e:
            raise CriticError(tr("credential without permission for the Claude API")) from e
        except anthropic.APIConnectionError as e:
            raise CriticError(tr("no connection to the Claude API: {e}", e=e)) from e
        except anthropic.APIStatusError as e:
            raise CriticError(tr("the Claude API answered {status_code}: {message}", status_code=e.status_code, message=e.message)) from e
        if resp.stop_reason == "refusal":
            raise CriticError(tr("the model refused to evaluate this iteration"))
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            data = json.loads(text)
            na = data["next_action"]
            action = None
            if data["verdict"] != "accept":
                if na["pipeline"] not in allowed:
                    raise ValueError(f"pipeline {na['pipeline']!r} is not among the allowed actions {sorted(allowed)}")
                params = json.loads(na["params_json"] or "{}")
                if not isinstance(params, dict):
                    raise ValueError("params_json must be a JSON object")
                probe = {k: ("x@v001" if isinstance(v, str) and v.startswith("$") else v) for k, v in params.items()}
                validate_params(get_registry().get(na["pipeline"]), probe)
                action = Action(pipeline=na["pipeline"], params=params, note=na["note"])
            return Review(score=float(data["score"]), verdict=data["verdict"], summary=data["summary"],
                          issues=list(data["issues"]), next_action=action, reviewer=f"claude-api:{resp.model}")
        except Exception as e:  # noqa: BLE001 - returns the error to the model and tries again
            if attempt == 2:
                raise CriticError(tr("invalid critic response: {e}", e=e)) from e
            messages = [*messages, {"role": "assistant", "content": resp.content},
                        {"role": "user", "content": f"The next action is invalid: {e}. Fix it and answer the JSON again."}]
    raise CriticError(tr("critic did not produce a valid review"))
