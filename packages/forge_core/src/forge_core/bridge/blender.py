"""Blender for the forge: find it, run scripts without a window, open an asset for editing and bring it back.

Every headless task is a process of its own that ends by itself; no port is left open. Blender starts with factory
settings and with the scripts stored inside .blend files disabled, so a downloaded file cannot run code.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from .. import user_settings
from ..i18n import tr
from . import BridgeError

SCRIPTS = Path(__file__).parent / "blender_scripts"
SECTION = "blender"
MINIMUM = (4, 2)
READS = {".fbx", ".blend", ".bvh", ".dae", ".usd", ".usda", ".usdc", ".usdz", ".abc", ".glb", ".gltf", ".obj", ".stl", ".ply"}


def _candidates() -> list[tuple[str, str]]:
    found = [(user_settings.get(SECTION, "path") or "", "setting"), (os.environ.get("FORGE_BLENDER", ""), "environment")]
    if os.name == "nt":
        for base in (os.environ.get("PROGRAMFILES", "C:/Program Files"), os.environ.get("LOCALAPPDATA", "")):
            root = Path(base) / "Blender Foundation" if base else None
            if root and root.is_dir():
                dirs = sorted(root.glob("Blender*"), key=lambda p: [int(x) for x in re.findall(r"\d+", p.name)], reverse=True)
                found += [(str(d / "blender.exe"), "installed") for d in dirs]
    else:
        found.append(("/Applications/Blender.app/Contents/MacOS/Blender", "installed"))
    found.append((shutil.which("blender") or "", "path"))
    return [(p, s) for p, s in found if p]


@lru_cache(maxsize=16)
def _version(exe: str, stamp: float) -> tuple[int, ...] | None:
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"Blender (\d+)\.(\d+)(?:\.(\d+))?", r.stdout)
    return tuple(int(x or 0) for x in m.groups()) if m else None


def find() -> dict[str, Any] | None:
    """{path, version, source, supported} of the Blender in use, or None."""
    for path, source in _candidates():
        p = Path(path)
        if p.is_dir():
            p = p / ("blender.exe" if os.name == "nt" else "blender")
        if p.is_file():
            v = _version(str(p), p.stat().st_mtime)
            if v:
                return {"path": p.as_posix(), "version": ".".join(map(str, v)), "source": source, "supported": v[:2] >= MINIMUM}
    return None


def set_path(path: str | None) -> dict[str, Any] | None:
    if path and path.strip():
        p = Path(path.strip().strip('"'))
        exe = p / ("blender.exe" if os.name == "nt" else "blender") if p.is_dir() else p
        if not exe.is_file() or not _version(str(exe), exe.stat().st_mtime):
            raise BridgeError(tr("this is not Blender: {path}", path=path))
        user_settings.update(SECTION, path=exe.as_posix())
    else:
        user_settings.update(SECTION, path=None)
    return find()


def require() -> str:
    b = find()
    if b is None:
        raise BridgeError(tr("Blender was not found. It is free (blender.org); if it is already installed, choose its folder in Options > Connected tools"))
    if not b["supported"]:
        raise BridgeError(tr("Blender {version} is too old: use 4.2 or newer", version=b["version"]))
    return b["path"]


def run_script(script: str | Path, args: dict[str, Any], *, timeout: float = 900) -> dict[str, Any]:
    """Runs a Python script without a window. The script reads {"...": ...} from the file in sys.argv after "--" and may
    write its answer to args["result"]."""
    from .unreal import _new_dir

    exe = require()
    d = _new_dir("blender-runs")
    job, result = d / "job.json", d / "result.json"
    job.write_text(json.dumps({**args, "result": result.as_posix()}), encoding="utf-8")
    cmd = [exe, "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "3", "--python", str(script), "--", str(job)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise BridgeError(tr("Blender took more than {n} minutes and was stopped", n=round(timeout / 60))) from None
    (d / "blender.log").write_text(r.stdout + "\n" + r.stderr, encoding="utf-8")
    if r.returncode != 0:
        errors = [ln for ln in (r.stderr + "\n" + r.stdout).splitlines() if re.match(r"\s*\w*(Error|Exception)\b", ln)]
        raise BridgeError(tr("Blender could not finish: {why}", why=(errors[-1].strip() if errors else tr("exited with code {code}", code=r.returncode))))
    try:
        return json.loads(result.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def convert(src: Path, dst: Path, **options: Any) -> dict[str, Any]:
    """Converts between model formats, with bones and animations. Destinations: .glb, .fbx, and a
    layout.json with one .fbx per different mesh (option ``kit``)."""
    if src.suffix.lower() not in READS:
        raise BridgeError(tr("Blender does not open {ext} files", ext=src.suffix))
    info = run_script(SCRIPTS / "convert.py", {"src": str(src), "dst": str(dst), **options})
    if not dst.exists():
        raise BridgeError(tr("Blender did not write {name}", name=dst.name))
    return info


# ---------------------------------------------------------------- round trip

def _session_dir(project, slug: str) -> Path:
    from .unreal import work_dir

    return work_dir() / "blender" / project.slug / slug


def open_asset(project, ref: str) -> dict[str, Any]:
    """Opens a 3D asset in Blender. A side panel (key N, tab "Asset Forge") sends the edited model back."""
    exe = require()
    av = project.store.get(ref)
    f = av.primary()
    if f is None or Path(f.path).suffix.lower() not in READS:
        raise BridgeError(tr("{ref} is not a 3D model", ref=av.ref))
    d = _session_dir(project, av.slug) / f"v{av.version:03d}"
    (d / "return").mkdir(parents=True, exist_ok=True)
    src = d / f"{av.slug}{Path(f.path).suffix.lower()}"
    shutil.copyfile(project.store.file_path(av, f), src)
    blend = d / f"{av.slug}.blend"
    job = d / "job.json"
    job.write_text(json.dumps({"src": str(src), "blend": str(blend), "out": str(d / "return"), "ref": av.ref, "name": av.name or av.slug}), encoding="utf-8")
    subprocess.Popen([exe, "--disable-autoexec", "--python", str(SCRIPTS / "session.py"), "--", str(job)], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0), close_fds=True)
    return {"ref": av.ref, "folder": d.as_posix(), "blend": blend.as_posix()}


def returned(project, slug: str | None = None) -> list[dict[str, Any]]:
    """Models saved with the panel's button and not yet brought in, newest first."""
    from .unreal import work_dir

    root = work_dir() / "blender" / project.slug
    rows = []
    for p in root.glob(f"{slug or '*'}/v*/return/*.glb"):
        if not p.with_suffix(".done").exists() and p.stat().st_size > 0 and time.time() - p.stat().st_mtime > 0.5:
            version = p.parent.parent.name
            rows.append({"slug": p.parent.parent.parent.name, "parent": f"{p.parent.parent.parent.name}@{version}", "file": p.as_posix(),
                         "at": p.stat().st_mtime, "size": p.stat().st_size})
    return sorted(rows, key=lambda r: -r["at"])


def _has_skeleton(av) -> bool:
    return ((av.extra or {}).get("animation") or {}).get("type") == "skeleton"


def bring_back(project, slug: str) -> Any:
    """The last model sent back from Blender becomes a new version of the asset; older returns are discarded."""
    slug = slug.split("@")[0]
    rows = returned(project, slug)
    if not rows:
        raise BridgeError(tr("nothing came back from Blender yet: in Blender press N, open the Asset Forge tab and use 'Send back'"))
    parent = project.store.get(rows[0]["parent"])
    av = project.store.import_file(Path(rows[0]["file"]), slug=slug, parent=parent.ref, name=parent.name, tags=list(parent.tags), options={"mode": "replace", "keep_mesh": False}
                                   if _has_skeleton(parent) else {})
    for r in rows:
        Path(r["file"]).with_suffix(".done").touch()
    return project.store.update_meta(av.ref, notes=tr("edited in Blender"))
