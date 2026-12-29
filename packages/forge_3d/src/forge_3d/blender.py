"""Headless Blender: find the installed program, run a script of this package in it, get its result or a readable error.

Self-contained (standard library + forge_core settings), so anything that needs Blender can use it:

    from forge_3d import blender
    if blender.available():
        out = blender.run("skin", {"input": "a.npz", "output": "b.npz"})   # blender_scripts/skin.py

Blender is optional. It is looked for in FORGE_BLENDER, settings.json "3d.blender_path", the PATH and the usual
installation folders; the newest version wins. Scripts are plain files that start with ``from _runtime import main``
and hand ``main`` a function ``(args: dict) -> dict``; arguments and result travel as JSON files, never on the
command line. User preferences, add-ons and startup files are not loaded (``--factory-startup``).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from forge_core.i18n import tr

SCRIPTS = Path(__file__).parent / "blender_scripts"
MIN_VERSION = (4, 2)
_versions: dict[tuple[str, float], tuple[int, ...] | None] = {}


class BlenderError(RuntimeError):
    """A script failed (the message has the Python error raised inside Blender)."""


class BlenderMissing(BlenderError):
    """No usable Blender on this machine."""


@dataclass(frozen=True)
class Blender:
    path: Path
    version: tuple[int, ...]

    @property
    def label(self) -> str:
        return "Blender " + ".".join(map(str, self.version))


def _candidates() -> list[Path]:
    """Explicit choices first; then the installed versions."""
    out: list[Path] = []
    if os.environ.get("FORGE_BLENDER"):
        out.append(Path(os.environ["FORGE_BLENDER"]))
    try:
        from forge_core import user_settings

        if chosen := user_settings.get("3d", "blender_path"):
            out.append(Path(chosen))
    except Exception:
        pass
    return [_executable(p) for p in out]


def _installed() -> list[Path]:
    out: list[Path] = []
    if found := shutil.which("blender"):
        out.append(Path(found))
    if os.name == "nt":
        for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
            if base := os.environ.get(var):
                out += Path(base).glob("Blender Foundation/Blender*/blender.exe")
                out += Path(base).glob("Programs/Blender*/blender.exe")
    else:
        out += [Path("/Applications/Blender.app/Contents/MacOS/Blender"), Path("/usr/bin/blender"),
                Path("/snap/bin/blender"), *Path("/opt").glob("blender*/blender")]
    return out


def _executable(path: Path) -> Path:
    """Accept the installation folder as well as the program."""
    if path.is_dir():
        return next((p for p in (path / "blender.exe", path / "blender", path / "Contents/MacOS/Blender") if p.exists()), path)
    return path


def _version(path: Path) -> tuple[int, ...] | None:
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError:
        return None
    if key not in _versions:
        try:
            r = subprocess.run([str(path), "--version"], capture_output=True, text=True, timeout=60, errors="replace",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            m = re.search(r"Blender (\d+)\.(\d+)(?:\.(\d+))?", r.stdout)
            _versions[key] = tuple(int(x) for x in m.groups() if x) if m else None
        except (OSError, subprocess.SubprocessError):
            _versions[key] = None
    return _versions[key]


def find() -> Blender | None:
    for path in _candidates():
        if v := _version(path):
            return Blender(path, v) if v >= MIN_VERSION else None
    found = [Blender(p, v) for p in dict.fromkeys(_installed()) if (v := _version(p)) and v >= MIN_VERSION]
    return max(found, key=lambda b: b.version) if found else None


def available() -> bool:
    return find() is not None


def require() -> Blender:
    b = find()
    if b is None:
        raise BlenderMissing(tr("Blender {version} or newer was not found. Install it from blender.org, or point to it with "
                                "the FORGE_BLENDER environment variable", version=".".join(map(str, MIN_VERSION))))
    return b


def run(script: str | Path, args: dict[str, Any] | None = None, *, timeout: float = 1800,
        on_log: Callable[[str], None] | None = None, on_progress: Callable[[float], None] | None = None,
        cancel: threading.Event | None = None, threads: int = 0) -> dict[str, Any]:
    """Run ``blender_scripts/<script>.py`` (or a script path) and return the dict its function returned."""
    b = require()
    path = Path(script)
    if not path.suffix:
        path = SCRIPTS / f"{script}.py"
    if not path.exists():
        raise BlenderError(f"script not found: {path}")
    with tempfile.TemporaryDirectory(prefix="forge-blender-", ignore_cleanup_errors=True) as tmp:
        job, out = Path(tmp) / "args.json", Path(tmp) / "result.json"
        job.write_text(json.dumps(args or {}, default=str), encoding="utf-8")
        cmd = [str(b.path), "--background", "--factory-startup", "--python-exit-code", "3",
               *(["--threads", str(threads)] if threads else []), "--python", str(path), "--", str(job), str(out)]
        env = {**os.environ, "PYTHONPATH": "", "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lines: list[str] = []

        def pump() -> None:
            for line in proc.stdout:  # type: ignore[union-attr]
                line = line.rstrip()
                lines.append(line)
                if line.startswith("FORGE_PROGRESS ") and on_progress:
                    try:
                        on_progress(float(line.split()[1]))
                    except ValueError:
                        pass
                elif line.startswith("FORGE_LOG ") and on_log:
                    on_log(line[10:])

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        deadline = time.monotonic() + timeout
        try:
            while proc.poll() is None:
                if cancel is not None and cancel.is_set():
                    raise BlenderError(tr("cancelled"))
                if time.monotonic() > deadline:
                    raise BlenderError(tr("Blender did not finish within {n} s ({script})", n=round(timeout), script=path.stem))
                time.sleep(0.1)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            reader.join(5)
        result = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        if result is None or "error" in result:
            detail = (result or {}).get("error") or "\n".join(lines[-15:]) or f"exit code {proc.returncode}"
            raise BlenderError(tr("Blender failed in {script}: {detail}", script=path.stem, detail=detail))
        return result["result"]
