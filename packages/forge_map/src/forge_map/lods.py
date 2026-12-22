"""Levels of detail of the 3D models a map uses, for the live 3D scene and the engine packages.

Made on demand by forge_3d (geometry/lod.py) in a separate process, and cached in the project that owns the model
(`.forge/lods/`): the asset version is never changed. Level 0 is the model itself.
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .assets import ResolvedAsset

VERSION = 1                 # raise it when the generator changes: old files are not reused
MIN_FACES = 800             # smaller models stay as they are
TIMEOUT_S = 300
# share of the original faces, face limit and texture side of each level
LEVELS = ((0.30, 3000, 512), (0.10, 900, 256))
# a level is used while the model takes less than this fraction of the view height (LOD1, LOD2)
SCREEN_HEIGHTS = (0.30, 0.10)
LOD_CULL = 0.004            # engines stop drawing the model below this

_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()
_pool = ThreadPoolExecutor(3, thread_name_prefix="lods")  # each one waits for a process
_queued: set[str] = set()


@dataclass(frozen=True)
class Level:
    faces: int
    texture: int
    path: Path


def glb_faces(path: Path) -> int:
    """Triangle count from the glTF header, without loading the geometry (0 when it cannot be told)."""
    try:
        with open(path, "rb") as f:
            magic, _, _ = struct.unpack("<4sII", f.read(12))
            n, kind = struct.unpack("<II", f.read(8))
            if magic != b"glTF" or kind != 0x4E4F534A:
                return 0
            doc = json.loads(f.read(n))
    except (OSError, ValueError, struct.error):
        return 0
    acc = doc.get("accessors", [])
    total = 0
    for m in doc.get("meshes", []):
        for p in m.get("primitives", []):
            if p.get("mode", 4) != 4:
                continue
            i = p.get("indices", p.get("attributes", {}).get("POSITION"))
            if isinstance(i, int) and i < len(acc):
                total += acc[i].get("count", 0) // 3
    return total


def levels(a: ResolvedAsset, projects_dir: Path) -> list[Level]:
    """The levels a model has beyond itself (their files may not exist yet)."""
    if a.mesh is None or a.mesh.suffix.lower() != ".glb":
        return []
    n = glb_faces(a.mesh)
    if n < MIN_FACES:
        return []
    root = Path(projects_dir) / a.project / ".forge" / "lods"
    out = []
    for i, (ratio, cap, tex) in enumerate(LEVELS, 1):
        faces = min(cap, int(n * ratio))
        out.append(Level(faces, tex, root / f"{a.slug}_v{a.version:03d}_lod{i}_r{VERSION}.glb"))
    return out


def _failed(lv: list[Level]) -> Path:
    return lv[0].path.with_suffix(".failed")


def request(a: ResolvedAsset, projects_dir: Path) -> tuple[int, bool]:
    """(levels ready to serve, still being made). Starts making missing ones in the background and returns at once."""
    lv = levels(a, projects_dir)
    if not lv or _failed(lv).exists():
        return 0, False
    if all(x.path.exists() for x in lv):
        return len(lv), False
    key = str(lv[0].path)
    with _guard:
        if key in _queued:
            return 0, True
        _queued.add(key)

    def run() -> None:
        try:
            ensure(a, projects_dir)
        finally:
            with _guard:
                _queued.discard(key)

    _pool.submit(run)
    return 0, True


def ensure(a: ResolvedAsset, projects_dir: Path) -> list[Path]:
    """Files of every level, made if missing. Empty when the model has none or the reduction failed."""
    lv = levels(a, projects_dir)
    if not lv:
        return []
    key = str(lv[0].path)
    failed = _failed(lv)
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        if all(x.path.exists() for x in lv):
            return [x.path for x in lv]
        if failed.exists():
            return []
        lv[0].path.parent.mkdir(parents=True, exist_ok=True)
        args = [sys.executable, "-m", "forge_3d.geometry.lod", str(a.mesh),
                *(f"{x.path}:{x.faces}:{x.texture}" for x in lv)]
        try:
            r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_S,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
            error = "" if r.returncode == 0 else f"exit code {r.returncode}\n{r.stderr[-2000:]}"
        except (OSError, subprocess.TimeoutExpired) as e:
            error = str(e)
        if error or not all(x.path.exists() for x in lv):
            failed.write_text(error or "no output", encoding="utf-8")
            return []
        return [x.path for x in lv]
