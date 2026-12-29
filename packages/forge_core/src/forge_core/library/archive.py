"""Zip files from outside: nothing is written outside the folder, nothing executable comes out, sizes are limited."""
from __future__ import annotations

import stat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable

from ..i18n import tr

MAX_TOTAL = 6 << 30
MAX_ONE = 2 << 30
MAX_FILES = 40_000
MODELS = {".glb", ".gltf", ".obj"}
IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".tga", ".bmp"}
SOUNDS = {".wav", ".ogg", ".mp3", ".flac"}
SKIES = {".hdr", ".exr"}
WANTED = MODELS | IMAGES | SOUNDS | SKIES | {".bin", ".mtl", ".txt", ".md", ".pdf"}
_RESERVED = {"con", "prn", "aux", "nul", *(f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10))}


def safe_name(name: str) -> PurePosixPath | None:
    """The path of a member when it is safe to write, else None."""
    if not name or "\\" in name or ":" in name or "\0" in name:
        return None
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or any(ord(c) < 32 for c in name):
        return None
    if any(x.split(".")[0].lower() in _RESERVED or x.endswith((" ", ".")) or set(x) & set('<>"|?*') for x in p.parts):
        return None
    return p


def members(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The files of the zip that interest a game project and are safe to write."""
    infos = z.infolist()
    if len(infos) > MAX_FILES:
        raise ValueError(tr("the zip has too many files"))
    out, total, seen = [], 0, set()
    for i in infos:
        p = safe_name(i.filename)
        if i.is_dir() or p is None or p.parts[0] == "__MACOSX" or p.name.startswith("._"):
            continue
        if stat.S_ISLNK(i.external_attr >> 16) or p.suffix.lower() not in WANTED or i.flag_bits & 1:
            continue
        low = str(p).lower()
        if low in seen:                                     # two names that are one file on Windows
            continue
        seen.add(low)
        total += i.file_size
        if i.file_size > MAX_ONE or total > MAX_TOTAL:
            raise ValueError(tr("the zip is larger than expected when unpacked"))
        out.append(i)
    return out


def extract(archive: Path, dest: Path, only: set[str] | None = None, on: Callable[[float], None] | None = None,
            cancelled: Callable[[], bool] = lambda: False) -> list[Path]:
    """Unpacks the useful files (`only`: just these names) and returns their paths."""
    dest = dest.resolve()
    out = []
    with zipfile.ZipFile(archive) as z:
        todo = [i for i in members(z) if only is None or i.filename in only]
        for n, i in enumerate(todo):
            if cancelled():
                raise InterruptedError
            target = (dest / i.filename).resolve()
            if not target.is_relative_to(dest):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            left = i.file_size
            with z.open(i) as src, target.open("wb") as f:  # the size in the header is not trusted
                while chunk := src.read(1 << 20):
                    left -= len(chunk)
                    if left < 0:
                        raise ValueError(tr("the zip is larger than expected when unpacked"))
                    f.write(chunk)
            out.append(target)
            if on:
                on((n + 1) / len(todo))
    return out
