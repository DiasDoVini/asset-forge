"""The manual loop with rigging and animation tools that have no automation route: Mixamo, AccuRIG and Cascadeur.

`hand_off` writes the file the tool accepts and opens the tool and the folder; the person works there; `scan` finds the
file that came back and `attach` puts it on the character. The sites are never automated: Mixamo's terms do not allow it.
Only folders the user chose are looked at, and only files newer than the hand-off.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

from .. import user_settings
from ..assets import slugify
from ..i18n import localize, tr
from . import BridgeError
from .unreal import work_dir

EXTS = {".fbx", ".bvh", ".dae", ".glb", ".blend"}
KEEP_DAYS = 14
SECTION = "bridge"
_lock = threading.RLock()

TOOLS: dict[str, dict[str, Any]] = {
    "mixamo": {
        "title": "Mixamo", "url": "https://www.mixamo.com", "purpose": "auto_rig",
        "description": "Adobe's free site: rigs a humanoid and has thousands of animations",
        "steps": ["Sign in, press Upload Character and choose the FBX from the folder that opened",
                  "Place the markers and wait for the rig",
                  "Choose an animation and download it as FBX Binary, With Skin the first time and Without Skin for the next ones",
                  "Come back here: the downloaded file shows up when it is in a watched folder"]},
    "accurig": {
        "title": "AccuRIG", "url": "https://actorcore.reallusion.com/auto-rig", "purpose": "auto_rig", "apps": ["Reallusion/*AccuRIG*/**/*AccuRIG*.exe"],
        "description": "Reallusion's free auto-rigger for Windows, with fingers",
        "steps": ["Open the FBX from the folder in AccuRIG and rig the body and the hands",
                  "Export as FBX (the Unreal or the default preset) to the return folder",
                  "Come back here and attach the file"]},
    "cascadeur": {
        "title": "Cascadeur", "url": "https://cascadeur.com", "purpose": "animated", "apps": ["Cascadeur/**/cascadeur.exe"],
        "description": "Physics-assisted keyframe animation; exporting FBX needs a paid plan",
        "steps": ["Import the FBX from the folder and create the rig with Quick Rigging",
                  "Animate", "Export the FBX to the return folder", "Come back here and attach the file"]},
}


def _state_file() -> Path:
    return work_dir() / "handoffs.json"


def _load() -> dict[str, Any]:
    try:
        d = json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    limit = time.time() - KEEP_DAYS * 86400
    return {"open": [h for h in d.get("open", []) if h["at"] > limit], "done": d.get("done", [])[-500:]}


def _save(d: dict[str, Any]) -> None:
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    tmp.replace(f)


def app_path(tool: str) -> str | None:
    if os.name != "nt":
        return None
    for base in dict.fromkeys(filter(None, (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")))):
        for pattern in TOOLS[tool].get("apps", []):
            hit = next(iter(sorted(p for p in Path(base).glob(pattern) if not re.search(r"unins|setup|crash", p.name, re.I))), None)
            if hit:
                return hit.as_posix()
    return None


def _steps(tool: str) -> list[str]:
    return [localize({"hint": s})["hint"] for s in TOOLS[tool]["steps"]]


def tools() -> list[dict[str, Any]]:
    return [{"id": k, "title": t["title"], "url": t["url"], "description": t["description"], "steps": _steps(k), "app": app_path(k),
             "needs_app": "apps" in t} for k, t in TOOLS.items()]


def watched() -> list[str]:
    return list(user_settings.get(SECTION, "watch", []) or [])


def set_watched(folders: list[str]) -> list[str]:
    out = []
    for f in folders:
        p = Path(f.strip().strip('"')).expanduser()
        if not p.is_dir():
            raise BridgeError(tr("folder not found: {path}", path=f))
        out.append(p.resolve().as_posix())
    user_settings.update(SECTION, watch=list(dict.fromkeys(out)))
    return watched()


def suggested() -> str | None:
    d = Path.home() / "Downloads"
    return d.as_posix() if d.is_dir() else None


def _show_folder(p: Path) -> None:
    if os.name == "nt":
        os.startfile(str(p))  # noqa: S606 - a folder of ours
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)])


def hand_off(project, ref: str, tool: str, *, launch: bool = True) -> dict[str, Any]:
    if tool not in TOOLS:
        raise BridgeError(tr("unknown tool: {tool}. Available: {tools}", tool=tool, tools=", ".join(TOOLS)))
    from ..export import run_export

    av = project.store.get(ref)
    if av.modality != "3d":
        raise BridgeError(tr("{ref} is not a 3D model", ref=av.ref))
    folder = work_dir() / "handoff" / project.slug / av.slug / tool
    back = folder / "return"
    back.mkdir(parents=True, exist_ok=True)
    files = run_export(project, av.ref, "3d.fbx", {"purpose": TOOLS[tool]["purpose"]}, folder / "export")
    sent = folder / Path(files[0]).name
    shutil.copyfile(files[0], sent)
    row = {"id": f"{project.slug}/{av.slug}/{tool}", "project": project.slug, "ref": av.ref, "slug": av.slug, "tool": tool, "at": time.time(),
           "file": sent.as_posix(), "folder": folder.as_posix(), "return": back.as_posix()}
    with _lock:
        d = _load()
        d["open"] = [h for h in d["open"] if h["id"] != row["id"]] + [row]
        _save(d)
    if launch:
        _show_folder(folder)
        app = app_path(tool)
        if app:
            subprocess.Popen([app], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        else:
            webbrowser.open(TOOLS[tool]["url"])
    return {**row, "title": TOOLS[tool]["title"], "steps": _steps(tool), "app": app_path(tool)}


def open_handoffs(project_slug: str | None = None) -> list[dict[str, Any]]:
    return [h for h in _load()["open"] if project_slug in (None, h["project"])]


def close(handoff: str) -> bool:
    with _lock:
        d = _load()
        n = len(d["open"])
        d["open"] = [h for h in d["open"] if h["id"] != handoff]
        _save(d)
        return len(d["open"]) < n


def _key(p: Path) -> str:
    st = p.stat()
    return f"{p.resolve().as_posix().lower()}|{st.st_size}|{int(st.st_mtime)}"


def _created(st: os.stat_result) -> float:
    return getattr(st, "st_birthtime", st.st_ctime)


def scan(project_slug: str | None = None) -> list[dict[str, Any]]:
    """Files that came back since the hand-offs, newest first. Files still being written are left for the next look."""
    d = _load()
    hands = [h for h in d["open"] if project_slug in (None, h["project"])]
    if not hands:
        return []
    done, rows = set(d["done"]), []
    shared = [Path(f) for f in watched()]
    since = min(h["at"] for h in hands)
    places = [(Path(h["return"]), h["at"], h) for h in hands] + [(f, since, None) for f in shared]
    for folder, after, hand in places:
        try:
            entries = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTS]
        except OSError:
            continue
        for p in entries:
            try:
                st = p.stat()
                # a copied or moved file keeps its old modification time: its creation in this folder counts too
                at = max(st.st_mtime, _created(st))
                if at < after - 2 or time.time() - at < 1.0 or not st.st_size or _key(p) in done:
                    continue
            except OSError:
                continue
            fits = [hand] if hand else sorted((h for h in hands if h["at"] <= at + 2), key=lambda h: -h["at"])
            if fits:
                rows.append({"file": p.resolve().as_posix(), "name": p.name, "size": st.st_size, "at": at, "ref": fits[0]["ref"],
                             "slug": fits[0]["slug"], "project": fits[0]["project"], "tool": fits[0]["tool"]})
    return sorted(rows, key=lambda r: -r["at"])


def attach(project, file: str, slug: str | None = None, options: dict[str, Any] | None = None) -> Any:
    """Imports a file found by `scan` (nothing else is accepted). The character gets a new version; a model that had no
    skeleton becomes a new character asset that keeps the model's look."""
    want = Path(file).resolve().as_posix()
    row = next((r for r in scan(project.slug) if r["file"] == want), None)
    if row is None:
        raise BridgeError(tr("this file is not one that came back from a tool: use Import for other files"))
    slug = (slug or row["slug"]).split("@")[0]
    target = project.store.get(slug)
    opts = dict(options or {})
    if ((target.extra or {}).get("animation") or {}).get("type") == "skeleton":
        av = project.store.import_file(Path(want), slug=slug, parent=target.ref, name=target.name, tags=list(target.tags), options=opts)
    else:
        rigged = slugify(f"{slug}-rig")
        try:                                    # a second animation for a model that already became a character
            known = project.store.get(rigged)
        except FileNotFoundError:
            known = None
        if known is None:
            opts = {"mode": "new", "mesh_from": target.ref, **opts}
        av = project.store.import_file(Path(want), slug=rigged, parent=(known or target).ref, name=(known or target).name, tags=list(target.tags),
                                       folder=project.store.get_meta(slug).folder, options=opts)
    dismiss(want)
    return av


def dismiss(file: str) -> None:
    with _lock:
        d = _load()
        try:
            d["done"].append(_key(Path(file)))
        except OSError:
            return
        _save(d)
