"""License register of a project: where every asset came from, what each license asks for, and the credits file.

The source of an asset is in its metadata (`extra.origin`; the map kits use `extra.kit`). An asset made from another one
inherits its sources: edits (parent), and maps, which point to models and textures, also of other projects. The model
that generated an asset is matched with the Setup catalog, which knows the license of each model.
"""
from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any, Iterable

from ..i18n import tr
from . import licenses

if TYPE_CHECKING:
    from ..assets import AssetVersion
    from ..project import Project

# a word in the model/pipeline recorded in an asset -> item of the Setup catalog
_MODELS = (("qwen-image-2.1-full", "models-qwen-image-full"), ("qwen_image_2.1_turbo", "models-qwen-image"),
           ("qwen_image_2.1_int8", "models-qwen-image-full"), ("qwen-image-2.1", "models-qwen-image"),
           ("qwen-image-edit", "models-edit"), ("qwen_image_edit", "models-edit"), ("z_image", "models-image"), ("z-image", "models-image"),
           ("lucida", "models-lucida"), ("ultrasharp", "models-enhance"), ("trellis", "trellis-weights"),
           ("hunyuan3d-paint", "hunyuan-paint"), ("hunyuan3d-dit-v2-mv", "models-3d-mv"), ("hunyuan", "models-3d"),
           ("wan2.2_i2v", "models-video-14b"), ("wan2.2", "models-video"), ("stable_audio_3_medium", "models-audio-hq"),
           ("stable_audio", "models-audio"), ("acestep", "models-audio"), ("sd_xl", "models-sdxl"), ("sdxl", "models-sdxl"))
_CLOUD = {"meshy": ("Meshy", "https://www.meshy.ai/terms-of-use"), "tripo": ("Tripo", "https://www.tripo3d.ai/terms")}
_RESTRICTED = {"noncommercial", "unknown"}


def source_of(av: "AssetVersion") -> dict[str, Any] | None:
    """The third-party source recorded in this version itself."""
    x = av.extra or {}
    if isinstance(o := x.get("origin"), dict) and o.get("license"):
        return o
    if isinstance(k := x.get("kit"), dict) and k.get("license"):
        if k.get("author") == "Asset Forge":        # built by the tool, nothing to credit
            return None
        return {"provider": "map-kit", "title": str(k.get("id", "")).replace("-", " ").title(), "author": k.get("author", ""),
                "license": licenses.from_text(k["license"]) or "custom", "license_name": k["license"],
                "license_url": k.get("license_url", ""), "url": k.get("source", ""), "item": k.get("model", "")}
    return None


def ai_of(av: "AssetVersion") -> dict[str, Any] | None:
    """The AI model that made this version and its license, when the asset says which one."""
    x = av.extra or {}
    gen = x.get("generation") if isinstance(x.get("generation"), dict) else {}
    if (av.pipeline or "").startswith("3d.cloud_"):
        said = json.dumps(gen).lower() + str((av.params or {}).get("provider", "")).lower()
        name, url = next((v for k, v in _CLOUD.items() if k in said), ("Meshy / Tripo", ""))
        return {"model": name, "license": tr("terms of your plan"), "use": "restricted", "url": url,
                "note": tr("What you may do depends on the plan of your account in the service.")}
    said = " ".join(str(v) for v in (x.get("model"), gen.get("model"), (x.get("texture_ai") or {}).get("method")
                                     if isinstance(x.get("texture_ai"), dict) else "") if v).lower()
    iid = next((i for word, i in _MODELS if word in said), None)
    if iid is None:
        return None
    from ..i18n import localize
    from ..setup_catalog import items

    item = next((i for i in items() if i.id == iid), None)
    if item is None:
        return None
    return {"model": item.title, "license": item.license, "use": item.license_use or "unknown",
            "note": localize({"description": item.license_note})["description"], "url": item.link or ""}


# ---------------------------------------------------------------- following the lineage

def _map_refs(project: "Project", av: "AssetVersion") -> Iterable[str]:
    f = next((f for f in av.files if f.path == "map.json"), None)
    if f is None:
        return
    try:
        stack: list[Any] = [json.loads(project.store.file_path(av, f).read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        return
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("asset", "texture") and isinstance(v, str) and v and not v.startswith("file:"):
                    yield v
                elif isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(x, list):
            stack.extend(x)


def _open(project: "Project", name: str) -> "Project | None":
    from ..project import Project

    if not re.fullmatch(r"[a-z0-9][a-z0-9\-]*", name):
        return None
    try:
        return Project.load(project.root.parent / name)
    except (OSError, ValueError):
        return None


class Lineage:
    """Sources of assets, following parents and maps, with what was already read."""

    def __init__(self) -> None:
        self.projects: dict[str, Any] = {}
        self.known: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {}

    def of(self, project: "Project", av: "AssetVersion") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """(third-party sources, AI models)."""
        self.projects.setdefault(project.slug, project)
        key = f"{project.slug}:{av.ref}"
        if key in self.known:
            return self.known[key]
        self.known[key] = ([], [])          # a loop in the references ends here
        own, ai = source_of(av), ai_of(av)
        sources, models = [own] if own else [], [ai] if ai else []
        if own is None or own.get("provider") != "manual":
            refs = [r for r in (av.parent, (av.extra or {}).get("base"), *((av.extra or {}).get("uses") or [])) if isinstance(r, str)]
            for ref in dict.fromkeys([*refs, *_map_refs(project, av)]):
                other, slug = (ref.split(":", 1) if ":" in ref else (project.slug, ref))
                if other not in self.projects:
                    self.projects[other] = _open(project, other)
                p = self.projects[other]
                try:
                    found = self.of(p, p.store.get(slug)) if p else ([], [])
                except (OSError, ValueError):       # deleted, or not a reference
                    continue
                sources += found[0]
                models += found[1]
        out = _unique(sources, ("title", "author", "license", "url")), _unique(models, ("model",))
        self.known[key] = out
        return out


def _unique(rows: list[dict[str, Any]], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    out: dict[tuple, dict[str, Any]] = {}
    for r in rows:
        out.setdefault(tuple(r.get(k) for k in keys), r)
    return list(out.values())


# ---------------------------------------------------------------- the report

def report(project: "Project") -> dict[str, Any]:
    line, rows = Lineage(), []
    for av in project.store.latest():
        sources, ai = line.of(project, av)
        imported = av.pipeline == "core.import" and not sources and not av.parent and not (av.extra or {}).get("kit")
        uses = [licenses.get(s["license"]).use for s in sources] + [a["use"] for a in ai]
        flags = []
        if "noncommercial" in uses:
            flags.append("noncommercial")
        if "unknown" in uses or imported:
            flags.append("unknown")
        if any(licenses.get(s["license"]).attribution for s in sources):
            flags.append("credit")
        if "restricted" in uses:
            flags.append("restricted")
        if not (sources or ai or flags):
            continue
        pv = av.preview()
        rows.append({"ref": av.ref, "slug": av.slug, "version": av.version, "name": av.name or av.slug, "modality": av.modality, "kind": av.kind,
                     "folder": project.store.get_meta(av.slug).folder, "own": source_of(av) is not None,
                     "preview_url": f"/files/{project.slug}/assets/{av.slug}/v{av.version:03d}/{pv.path}" if pv else None,
                     "sources": [{**s, "use": licenses.get(s["license"]).use, "note": licenses.get(s["license"]).note} for s in sources],
                     "ai": ai, "flags": flags})
    count = {f: sum(f in r["flags"] for r in rows) for f in ("noncommercial", "unknown", "credit", "restricted")}
    return {"project": project.slug, "assets": rows, "counts": {**count, "third_party": sum(bool(r["sources"]) for r in rows),
                                                              "ai": sum(bool(r["ai"]) for r in rows), "total": len(rows)},
            "warnings": _warnings(count)}


def _warnings(c: dict[str, int]) -> list[str]:
    out = []
    if c["noncommercial"]:
        out.append(tr("{n} asset(s) have a license that forbids commercial use: replace them before selling the game", n=c["noncommercial"]))
    if c["unknown"]:
        out.append(tr("{n} asset(s) have no license recorded: say where they came from", n=c["unknown"]))
    if c["credit"]:
        out.append(tr("{n} asset(s) ask for credit to the author: ship the credits file with the game", n=c["credit"]))
    if c["restricted"]:
        out.append(tr("{n} asset(s) have conditions: read the notes", n=c["restricted"]))
    return out


def set_source(project: "Project", ref: str, title: str, author: str, license_id: str, url: str = "", license_name: str = "") -> "AssetVersion":
    """Records by hand where an asset came from (files imported without it)."""
    from .ingest import origin

    if license_id not in licenses.LICENSES or license_id == "unknown":
        raise ValueError(tr("choose a license"))
    if url and not re.match(r"https?://", url):
        raise ValueError(tr("the address must start with http:// or https://"))
    av = project.store.get(ref)
    was = (av.extra or {}).get("origin") or {}
    if was and was.get("provider") != "manual":
        raise ValueError(tr("this asset came from the library and already has its source"))
    av.extra = {**av.extra, "origin": origin("manual", title.strip() or av.name, author.strip(), license_id, url.strip(),
                                             license_name=license_name.strip())}
    return project.store.write_meta(av)


# ---------------------------------------------------------------- the file that goes with the game

def _line(s: dict[str, Any]) -> str:
    by = f" by {s['author']}" if s.get("author") else ""
    lic = s.get("license_name") or licenses.get(s["license"]).name
    return f"\"{s.get('title') or 'Untitled'}\"{by}, licensed under {lic}"


def credits(sources: list[dict[str, Any]], ai: list[dict[str, Any]], title: str, markdown: bool = True) -> str:
    """CREDITS / THIRD_PARTY text (in English, as the licenses are). Assets that need credit come first."""
    sources = [s for s in _unique(sources, ("title", "author", "license", "url")) if s["license"] != "own"]
    groups = (("Attribution required", [s for s in sources if licenses.get(s["license"]).attribution]),
              ("Other third-party assets", [s for s in sources if not licenses.get(s["license"]).attribution]))
    out = [("# " if markdown else "") + f"Third-party assets: {title}", ""]
    for head, rows in groups:
        if not rows:
            continue
        out += [f"## {head}" if markdown else f"{head}\n{'-' * len(head)}", ""]
        for s in sorted(rows, key=lambda s: (str(s.get("author", "")).lower(), str(s.get("title", "")).lower())):
            links = [x for x in (s.get("url"), s.get("license_url")) if x]
            out.append(f"- {_line(s)}" + (f" ({', '.join(links)})" if links else ""))
        out.append("")
    if ai:
        out += ["## Generated with AI" if markdown else "Generated with AI\n-----------------", ""]
        out += [f"- {a['model']}: {a['license']}" for a in sorted(ai, key=lambda a: a["model"])] + [""]
    if len(out) == 2:
        out += ["No third-party assets recorded.", ""]
    return "\n".join(out)


def project_credits(project: "Project", markdown: bool = True) -> str:
    rows = report(project)["assets"]
    return credits([s for r in rows for s in r["sources"]], _unique([a for r in rows for a in r["ai"]], ("model",)),
                   project.config.name, markdown)


def asset_credits(project: "Project", av: "AssetVersion") -> str:
    """Credits of one asset (with all it uses); "" when it has no third-party source."""
    sources, ai = Lineage().of(project, av)
    return credits(sources, ai, av.name or av.slug) if sources else ""


def add_to_export(project: "Project", av: "AssetVersion", files: list, out_dir) -> list:
    """THIRD_PARTY.md inside an export that is a package (a zip or several files). A single file stays single."""
    import zipfile
    from pathlib import Path

    zips = [Path(f) for f in files if Path(f).suffix.lower() == ".zip"]
    if len(files) == 1 and not zips:
        return files
    try:
        text = asset_credits(project, av)
        if not text:
            return files
        if len(files) == 1:
            with zipfile.ZipFile(zips[0], "a", zipfile.ZIP_DEFLATED) as z:
                if "THIRD_PARTY.md" not in z.namelist():
                    z.writestr("THIRD_PARTY.md", text)
            return files
        dest = Path(out_dir) / "THIRD_PARTY.md"
        dest.write_text(text, encoding="utf-8")
        return [*files, dest]
    except (OSError, ValueError, zipfile.BadZipFile):       # the export itself is fine
        return files
