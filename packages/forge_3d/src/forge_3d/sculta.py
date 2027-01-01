"""Sculta: a small modeling engine for AI agents (Rust, MIT, https://github.com/wrong-nebula/sculta).

It turns a short script into closed solids with materials, checks them and draws a preview. No Blender, no GPU, and the
program is a single file, so it is an optional download (Setup > Tools): one fixed version, taken from the project's
GitHub release and checked against the hash below before it is ever run.

Looked for in FORGE_SCULTA, settings.json "3d.sculta_path" and ``<data folder>/tools/sculta/<version>``.
Scripts come from language models, so they run with ``--no-fs`` (no reading of files) and a time limit. A script that uses
models of the project gets copies of them in its own temporary folder and can read nothing outside it.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import re
import subprocess
import tarfile
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from forge_core.i18n import tr

VERSION = "0.6.0"
HOME = "https://github.com/wrong-nebula/sculta"
LICENSE = "MIT"
TOPICS = ("patterns", "deform", "curves", "uv", "remesh", "scene", "stdlib", "limits")
Unit = str


@dataclass(frozen=True)
class Release:
    file: str
    size: int
    sha256: str

    @property
    def url(self) -> str:
        return f"{HOME}/releases/download/v{VERSION}/{self.file}"


RELEASES = {
    ("windows", "x86_64"): Release("sculta-windows-x86_64.zip", 7278409, "0467e5962d864999de5ab58f8b05f6f985e385308d80cd35a3e6652e7548efba"),
    ("linux", "x86_64"): Release("sculta-linux-x86_64-musl.tar.gz", 6942217, "60230f20dfc6f1474a45084d6529aa972d3f99ad74d78e13446e5ce0f9fa7345"),
    ("linux", "aarch64"): Release("sculta-linux-aarch64-musl.tar.gz", 5985746, "2edbd316c7a6b708b5ac2cd50cb06b39f0a119665d3c587fabc2d779fdab9ecf"),
    ("darwin", "x86_64"): Release("sculta-macos-x86_64.tar.gz", 6514431, "d705177a11afb075b68c1b2735539dc9437a351119fc536683bd3f4341aebc1a"),
    ("darwin", "aarch64"): Release("sculta-macos-aarch64.tar.gz", 5764703, "11931dc683487fd4a494975b23c4d63b44dd5b50ab285766d333528525a4b148"),
}


class ScultaError(RuntimeError):
    """The script did not produce a valid model; the message is the engine's own explanation."""


class ScultaMissing(ScultaError):
    """The program is not installed."""


def release() -> Release | None:
    machine = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}.get(platform.machine().lower())
    return RELEASES.get((platform.system().lower(), machine or ""))


def program_name() -> str:
    return "sculta.exe" if os.name == "nt" else "sculta"


def managed_path() -> Path:
    from forge_core.config import get_settings

    return get_settings().projects_dir.parent / "tools" / "sculta" / VERSION / program_name()


def find() -> Path | None:
    from forge_core import user_settings

    for chosen in (os.environ.get("FORGE_SCULTA"), user_settings.get("3d", "sculta_path")):
        if chosen:
            p = Path(chosen)
            p = p / program_name() if p.is_dir() else p
            return p if p.is_file() else None
    p = managed_path()
    return p if p.is_file() else None


def require() -> Path:
    p = find()
    if p is None:
        raise ScultaMissing(tr("The Sculta modeling engine is not installed: install it in Setup > Tools and accounts (about 7 MB)"))
    return p


# ---------------------------------------------------------------- installation

def unpack(archive: Path, rel: Release, dest: Path) -> None:
    """Checks the archive against the known hash and writes only the program to ``dest``."""
    data = archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != rel.sha256:
        raise RuntimeError(tr("{name} is not the expected file: nothing was installed", name=rel.file))
    program: bytes | None = None
    if rel.file.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            name = next((n for n in z.namelist() if n.rsplit("/", 1)[-1] in ("sculta", "sculta.exe")), None)
            program = z.read(name) if name else None
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            member = next((m for m in t.getmembers() if m.isfile() and m.name.rsplit("/", 1)[-1] == "sculta"), None)
            program = t.extractfile(member).read() if member else None  # type: ignore[union-attr]
    if not program:
        raise RuntimeError(tr("{name} is not the expected file: nothing was installed", name=rel.file))
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".new")
    tmp.write_bytes(program)
    tmp.chmod(0o755)
    tmp.replace(dest)


def install(task) -> None:
    """Setup task: downloads the release of this system and installs it in the data folder."""
    import httpx

    from forge_core.setup_tasks import _download

    rel = release()
    if rel is None:
        raise RuntimeError(tr("Sculta has no ready program for this system"))
    dest = managed_path()
    task.total = rel.size
    task.out(tr("downloading {name} → {parent}", name=rel.file, parent=dest.parent))
    with tempfile.TemporaryDirectory(prefix="forge-sculta-") as tmp:
        archive = Path(tmp) / rel.file
        with httpx.Client(timeout=60, follow_redirects=True) as c:
            _download(c, rel.url, archive, task, 0)
        unpack(archive, rel, dest)
    task.done = task.total


# ---------------------------------------------------------------- running

def _call(args: list[str], *, stdin: str = "", cwd: Path | None = None, timeout: float = 120,
          cancel: threading.Event | None = None) -> tuple[int, str, str]:
    proc = subprocess.Popen([*command(), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd=cwd, text=True, encoding="utf-8", errors="replace",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    end = time.monotonic() + timeout
    text: str | None = stdin
    while True:
        try:
            out, err = proc.communicate(text, timeout=0.5)
            return proc.returncode, out, err
        except subprocess.TimeoutExpired:
            text = None   # already being sent; communicate() goes on from where it was
            stopped = cancel is not None and cancel.is_set()
            if stopped or time.monotonic() > end:
                proc.kill()
                proc.communicate()
                if stopped:
                    from forge_core.pipeline import Cancelled

                    raise Cancelled() from None
                raise ScultaError(tr("the script took more than {n} seconds and was stopped: make it simpler", n=round(timeout))) from None


def command() -> list[str]:
    return [str(require())]


@lru_cache(maxsize=32)
def _spec(program: str, stamp: float, topic: str) -> str:
    code, out, err = _call(["spec", *(["--topic", topic] if topic else [])], timeout=20)
    if code != 0 or not out.strip():
        raise ScultaError(err.strip() or f"sculta spec: exit code {code}")
    return out.strip()


def spec(topic: str = "") -> str:
    """The language on one page, as the installed program describes it, or one of TOPICS."""
    if topic and topic not in TOPICS:
        raise ValueError(tr("unknown topic: {topic}. Available: {names}", topic=topic, names=", ".join(TOPICS)))
    p = require()
    return _spec(str(p), p.stat().st_mtime, topic)


def build(script: str, out_dir: Path, *, unit: Unit = "m", pivot: str = "base", smooth: float = 35, size: int = 1024,
          timeout: float = 120, cancel: threading.Event | None = None, models: bool = False) -> dict[str, Any]:
    """Runs a script and writes ``model.glb`` (every named part, Y-up) and ``preview.png`` (four views) to ``out_dir``.

    ``models``: the script loads files that were put in ``out_dir``; only that folder can be read.
    Returns the engine's report: ``parts`` (measures and checks of each one), ``text``, ``warnings``, ``lint`` and ``copies``
    ({piece: how many times it appears in the model})."""
    args = ["eval", "--json", "--strict", "--critique", "--profile", "visual", *(["--fs-root", "."] if models else ["--no-fs"]), "--scene", "--unit", unit,
            "--pivot", pivot, "--smooth", str(smooth), "--out", "model.glb", "--render", "preview.png", "--view", "quad",
            "--size", str(size), "-"]
    code, out, err = _call(args, stdin=script, cwd=out_dir, timeout=timeout, cancel=cancel)
    line = next((x for x in reversed(out.splitlines()) if x.startswith("{")), "")
    try:
        report = json.loads(line)
    except ValueError:
        report = {}
    if code != 0 or not report.get("ok"):
        raise ScultaError(with_hint(str(report.get("error") or report.get("text") or err.strip() or f"exit code {code}"), script))
    if not (out_dir / "model.glb").is_file():
        raise ScultaError(tr("the script did not create any part"))
    report["copies"] = copies(out_dir / "model.glb")
    return report


def copies(glb: Path) -> dict[str, int]:
    """How many times each mesh of the file is placed, for the ones placed more than once."""
    data = glb.read_bytes()
    doc = json.loads(data[20:20 + int.from_bytes(data[12:16], "little")])
    count: dict[int, int] = {}
    for n in doc.get("nodes", []):
        if "mesh" in n:
            count[n["mesh"]] = count.get(n["mesh"], 0) + 1
    return {doc["meshes"][m].get("name") or f"mesh {m}": n for m, n in count.items() if n > 1}


GUIDE = """Using it in Asset Forge (these notes come from Asset Forge, the rest is the engine's own text):
- at=(x,y,z) is the CENTER of a solid; z0=Z puts its BASE at that height. To stand something on the ground use z0=0.
- Operations go after a piece with "|":  body = box(1,1,1,z0=0) | mat("steel",color=(0.6,0.6,0.65),metallic=1). A mat(...) or
  move(...) alone on a line does nothing by itself and fails with "expected mesh". A line may continue after a final "|".
- asset("slug") or asset("slug@v002") brings a 3D model of the project into the script, in the size it has, Z up:
  _crate = asset("wooden-crate")   then   crates = inst(_crate, at=[(0,0,0),(2,0,0)], rot=[(0,0,0),(0,0,30)]). Copies made with inst()
  share one mesh, also in the exported file (export 3d.unreal_kit keeps them as instances). Only 3d.script knows asset().
- Long script? Save it to a file and pass code_file with its path instead of code. Several models: run_batch.
- If you run the sculta program yourself: --camera and --aa cannot be used together.
"""


def with_hint(error: str, script: str) -> str:
    """The engine's message, the line it talks about and, for frequent mistakes, how to fix it."""
    m = re.match(r"line (\d+):", error)
    lines = script.splitlines()
    line = lines[int(m.group(1)) - 1].strip() if m and 0 < int(m.group(1)) <= len(lines) else ""
    call = re.match(r"(?:\w+\s*=\s*)?([a-z_]+)\(", line)
    hint = ""
    if "expected mesh" in error and call:
        hint = tr("{op}(...) changes a piece: write it after the piece with |, for example: body = box(1,1,1) | {op}(...)", op=call.group(1))
    elif "expected op name after '|'" in error:
        hint = tr("after | comes an operation, on the same line or on the next one")
    elif "filesystem" in error or "import path" in error or "--no-fs" in error:
        hint = tr('files cannot be read here: to use a model of the project write asset("name")')
    return "\n".join(x for x in (error, line and f"> {line}", hint) if x)
