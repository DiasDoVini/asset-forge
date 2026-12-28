"""Plans the assets a map still needs (objects and scatter without an asset) as generation jobs in the project's
style, and points the map at them afterwards (`link`).

Defaults come from what gave the most consistent results in character-concept work with these pipelines:

- Prompt order: medium/style first, then the subject, its parts with concrete materials and colors, the camera, and
  last the light and background. With a project style, the style is written at the start of the prompt and the
  prompt is sent raw (`raw_prompt`): the automatic style suffix tended to dilute the look.
- Counts are explicit ("a single ..., exactly one object"): image models add extra copies of repeated elements.
- One master image per kind. Variants (the second team's tower, inhibitor, core...) are edits of the master
  (`2d.edit` with input_asset = master) that change one thing and keep the rest identical, instead of new
  generations: this keeps shape, materials and style consistent between teams.
- With a Creator Soul attached the look comes from the Soul (`2d.soul`), without raw prompts.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Literal

from .assets import is_stand_in
from .doc import MapDoc
from .kinds import kind
from .themes import theme as get_theme

Target = Literal["auto", "2d", "3d"]

ASSET_TYPE_2D = {"camp": "creature", "buff_camp": "creature", "objective": "creature", "river_spirit": "creature"}
ASSET_TYPE_3D = {"camp": "creature", "buff_camp": "creature", "objective": "creature", "river_spirit": "creature",
                 "tower": "building", "inhibitor": "building", "core": "building", "shop": "building",
                 "building": "building", "ruin": "building", "spawn": "building", "portal": "building"}
# kinds that belong to a team: one master + an edit per other team
TEAM_KINDS = {"tower", "inhibitor", "core", "spawn", "shop"}

CAMERA_2D = "Seen from directly above (top-down orthographic game map view), centered, whole object in frame"
CAMERA_3D = "Front three-quarter view, whole object in frame, neutral pose"
LIGHT_2D = "Soft even lighting, isolated on a plain background"
LIGHT_3D = "Neutral studio lighting, isolated on a plain light gray background"
KEEP = "Keep the design, shape, materials, proportions, camera and art style identical."


def needed(doc: MapDoc) -> Counter:
    c: Counter = Counter()
    for o in doc.objects:
        if is_stand_in(o.asset):
            c[o.kind] += 1
    for s in doc.scatter:
        for it in s.items:
            if is_stand_in(it.asset):
                c[it.kind] += 1
    return c


def slug_for(doc: MapDoc, k: str, team: str | None = None) -> str:
    base = "".join(ch if ch.isalnum() else "-" for ch in (doc.theme_preset or doc.name).lower()).strip("-")
    return f"{base}-{k}{'-' + team if team else ''}".replace("_", "-")[:48]


def compose(subject: str, camera: str, light: str, style: str | None = None, accent: str | None = None) -> str:
    """Style → subject (exactly one) → accent colors → camera → light/background."""
    parts = []
    if style:
        parts.append(style.strip().rstrip("."))
    parts.append(f"A single {subject.strip().rstrip('.')}, exactly one object")
    if accent:
        parts.append(accent)
    parts += [camera, light]
    return ". ".join(parts) + "."


def plan(doc: MapDoc, *, souls: bool = False, target: Target = "auto", kinds: list[str] | None = None,
         folder: str | None = None, style_prompt: str | None = None) -> list[dict[str, Any]]:
    """Jobs in run order: {id, kind, team, title, count, target, pipeline, asset, folder, category, params,
    depends_on}. A job with depends_on takes the asset of that job as input_asset (run it after)."""
    th = get_theme(doc.theme_preset)
    style = None if souls else (style_prompt or doc.meta.get("style_prompt") or th.prompt or None)
    teams = list(doc.teams)
    out: list[dict[str, Any]] = []
    for k, count in needed(doc).most_common():
        if kinds and k not in kinds:
            continue
        kd = kind(k)
        subject = th.asset_prompts.get(k) or kd.title.lower()
        tgt = target if target != "auto" else ("2d" if kd.category in ("vegetation", "decor", "rock", "light")
                                               else "3d")
        team_kind = k in TEAM_KINDS and len(teams) >= 2 and any(o.kind == k and o.team for o in doc.objects)
        first = teams[0] if team_kind else None
        accent = (f"{first.name} team accents in {first.color} on banners, glass and trims" if first else None)
        common = {"kind": k, "title": kd.title, "count": count, "target": tgt,
                  "folder": folder or f"Maps/{doc.name}", "category": "environment"}
        master_id = f"{k}:{first.id}" if first else k
        if tgt == "2d":
            params: dict[str, Any] = {"asset_type": ASSET_TYPE_2D.get(k, "object"), "transparent": True}
            if souls:
                params["prompt"] = compose(subject, CAMERA_2D, LIGHT_2D, None, accent)
                pipeline = "2d.soul"
            else:
                params["prompt"] = compose(subject, CAMERA_2D, LIGHT_2D, style, accent)
                params["raw_prompt"] = bool(style)
                pipeline = "2d.text2d"
        else:
            params = {"prompt": compose(subject, CAMERA_3D, LIGHT_3D, style, accent),
                      "asset_type": ASSET_TYPE_3D.get(k, "object")}
            pipeline = "3d.text_to_3d"
        out.append({**common, "id": master_id, "team": first.id if first else None, "pipeline": pipeline,
                    "asset": slug_for(doc, k, first.id if first else None), "params": params, "depends_on": None})
        if not first:
            continue
        for t in teams[1:]:
            if tgt == "2d":
                instruction = (f"Change only the team accent color: banners, glass and trims become {t.color} "
                               f"instead of {first.color}. {KEEP}")
                job = {"pipeline": "2d.edit", "params": {"instruction": instruction, "transparent": True},
                       "depends_on": master_id}
            else:
                job = {"pipeline": "3d.text_to_3d", "depends_on": None,
                       "params": {"prompt": compose(subject, CAMERA_3D, LIGHT_3D, style,
                                                    f"{t.name} team accents in {t.color} on banners, glass and trims"),
                                  "asset_type": ASSET_TYPE_3D.get(k, "object")}}
            out.append({**common, "id": f"{k}:{t.id}", "team": t.id, "asset": slug_for(doc, k, t.id), **job})
    return out


def model_height(k: str) -> float | None:
    """Height of the 3D model of a kind, in meters. None for flat things (a spawn platform), whose generated model has
    its own proportions: the map fits those by their radius."""
    kd = kind(k)
    return kd.height if kd.height >= kd.radius * 0.5 else None


def batch(doc: MapDoc, *, souls: bool = False, kinds: list[str] | None = None, folder: str | None = None,
          style_prompt: str | None = None) -> list[dict[str, Any]]:
    """The whole set of models in two steps, so the slow one only runs on pictures someone approved: `concept` makes a
    picture of each kind (the other teams' are edits of the first one, which keeps the shape) and `model` turns that
    picture into 3D. Items: {id, kind, team, title, count, asset, depends_on, concept: job, model: job}; a job is
    {pipeline, asset, folder, category, params}. `concept` with depends_on takes that item's concept as input_asset;
    `model` takes its own item's concept."""
    out = []
    masters: dict[str, str] = {}
    teams = {t.id: t for t in doc.teams}
    for j in plan(doc, souls=souls, target="3d", kinds=kinds, folder=folder, style_prompt=style_prompt):
        k, team = j["kind"], j["team"]
        params: dict[str, Any] = {"prompt": j["params"]["prompt"], "asset_type": ASSET_TYPE_2D.get(k, "object"),
                                  "transparent": True}
        concept: dict[str, Any] = {"pipeline": "2d.soul" if souls else "2d.text2d", "params": params}
        if not souls:
            style = style_prompt or doc.meta.get("style_prompt") or get_theme(doc.theme_preset).prompt
            params.update(raw_prompt=bool(style), pixelize=False)
        master = masters.setdefault(k, j["id"])
        depends = master if master != j["id"] else None
        if depends:
            first = teams[masters[k].split(":", 1)[1]]
            concept = {"pipeline": "2d.edit", "params": {"transparent": True, "instruction": (
                f"Change only the team accent color: banners, glass and trims become {teams[team].color} instead of "
                f"{first.color}. {KEEP}")}}
        where = {"folder": j["folder"], "category": j["category"]}
        model = {"pipeline": "3d.image_to_3d", "asset": j["asset"], **where,
                 "params": {"height": h} if (h := model_height(k)) else {}}
        out.append({"id": j["id"], "kind": k, "team": team, "title": j["title"], "count": j["count"], "asset": j["asset"],
                    "depends_on": depends, "concept": {**concept, "asset": f"{j['asset']}-concept", **where}, "model": model})
    return out


def link(doc: MapDoc, mapping: dict[str, str], overwrite: bool = False) -> tuple[MapDoc, int]:
    """Sets `asset` on objects and scatter items. Keys: "kind" (every team) or "kind:team" (that team's objects
    only; wins over "kind"). Base models of a kit are replaced as if there were none. Returns (doc, changes)."""
    d = doc.model_copy(deep=True)
    n = 0
    for o in d.objects:
        ref = (mapping.get(f"{o.kind}:{o.team}") if o.team else None) or mapping.get(o.kind)
        if ref and (overwrite or is_stand_in(o.asset)):
            o.asset = ref
            n += 1
    for s in d.scatter:
        for it in s.items:
            if it.kind in mapping and (overwrite or is_stand_in(it.asset)):
                it.asset = mapping[it.kind]
                n += 1
    return d, n
