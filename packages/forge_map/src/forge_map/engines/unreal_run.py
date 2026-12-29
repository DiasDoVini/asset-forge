"""Builds an exported Unreal package in a project without opening the editor by hand.

    engines()                          installed engines, newest first
    import_package(folder, uproject)   runs the package's import_map.py headless; returns its report

An engine is found through FORGE_UNREAL_EDITOR (the engine's folder or its UnrealEditor-Cmd) or the same
list as the Unreal bridge (Options > Connected tools, the Epic launcher, the registry).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from forge_core.bridge import unreal_find
from forge_core.i18n import tr

ENV = "FORGE_UNREAL_EDITOR"


def _command(root: Path) -> Path | None:
    """UnrealEditor-Cmd of an engine folder (…/UE_5.9 or …/UE_5.9/Engine), or the file itself."""
    if root.is_file():
        return root
    for engine in (root / "Engine", root):
        for rel in ("Binaries/Win64/UnrealEditor-Cmd.exe", "Binaries/Linux/UnrealEditor-Cmd", "Binaries/Mac/UnrealEditor-Cmd",
                    "Binaries/Linux/UnrealEditor", "Binaries/Mac/UnrealEditor"):
            if (engine / rel).is_file():
                return engine / rel
    return None


def _version(cmd: Path) -> tuple[int, int]:
    for up in cmd.parents:
        f = up / "Build" / "Build.version"
        if f.is_file():
            v = json.loads(f.read_text(encoding="utf-8-sig"))
            return int(v["MajorVersion"]), int(v["MinorVersion"])
    return 0, 0


def engines() -> list[dict[str, Any]]:
    """[{version: (5, 9), cmd: path}]: the one of the environment variable first, then the installed ones, newest first."""
    out: list[dict[str, Any]] = []
    chosen = os.environ.get(ENV)
    if chosen and (cmd := _command(Path(chosen))):
        out.append({"version": _version(cmd), "cmd": str(cmd)})
    for e in unreal_find.engines():
        major, minor = (int(n) for n in e.version.split("."))
        if major >= 5 and Path(e.cmd) not in {Path(o["cmd"]) for o in out}:
            out.append({"version": (major, minor), "cmd": str(Path(e.cmd))})
    return out


def engine_for(project: Path) -> Path | None:
    """The engine that builds the map: FORGE_UNREAL_EDITOR, else the version the project asks for. Another version would convert
    the project, so the newest one is used only when the project names none."""
    if (chosen := os.environ.get(ENV)) and (cmd := _command(Path(chosen))):
        return cmd
    if found := unreal_find.engine_for(project):
        return Path(found.cmd)
    try:
        wants = json.loads(project.read_text(encoding="utf-8-sig")).get("EngineAssociation")
    except (OSError, ValueError):
        wants = None
    if wants:
        raise FileNotFoundError(tr("this project uses Unreal {version}, which was not found: set {env} to its folder", version=wants, env=ENV))
    return next((Path(e["cmd"]) for e in engines()), None)


def command(cmd: str, uproject: Path, script: Path, log: Path) -> list[str]:
    return [cmd, str(uproject), f"-ExecutePythonScript={script.as_posix()}", "-EnablePlugins=PythonScriptPlugin", "-unattended", "-nosplash",
            "-nopause", "-RenderOffScreen", "-NoSound", f"-abslog={log}"]


def run_script(script: Path, uproject: Path, cmd: str, *, env: dict[str, str] | None = None, timeout: float = 3600) -> str:
    """Runs a Python file in a hidden editor (with frames: not a commandlet) and returns its log."""
    with tempfile.TemporaryDirectory(prefix="forge-unreal-", ignore_cleanup_errors=True) as tmp:
        log = Path(tmp) / "unreal.log"
        subprocess.run(command(cmd, uproject.resolve(), script.resolve(), log), env={**os.environ, **(env or {})}, timeout=timeout,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, check=False)
        return log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""


def import_package(folder: str | Path, uproject: str | Path, *, engine: str | None = None, timeout: float = 3600,
                   log: Callable[[str], None] = lambda s: None) -> dict[str, Any]:
    """Builds the package's level in the project. The report of import_map.py: {ok, level, target, made, warnings, errors}."""
    script, project = Path(folder) / "import_map.py", Path(uproject)
    if not script.is_file():
        raise FileNotFoundError(tr("{folder} is not an Unreal map package (no import_map.py)", folder=folder))
    if project.is_dir():
        project = next(iter(sorted(project.glob("*.uproject"))), project / "?.uproject")
    if project.suffix.lower() != ".uproject" or not project.is_file():
        raise FileNotFoundError(tr("no .uproject file in {path}", path=uproject))
    cmd = _command(Path(engine)) if engine else engine_for(project)
    if cmd is None:
        raise FileNotFoundError(tr("Unreal Engine 5 was not found: set {env} to its folder", env=ENV))
    if unreal_find.is_open(project.resolve()) or unreal_find.is_open(project):
        raise RuntimeError(tr("{name} is open in Unreal: close it, or run import_map.py inside the editor", name=project.stem))
    log(tr("building the map with {engine}", engine=cmd))
    with tempfile.TemporaryDirectory(prefix="forge-unreal-") as tmp:
        answer = Path(tmp) / "report.json"
        text = run_script(script, project, str(cmd), env={"ASSET_FORGE_REPORT": str(answer)}, timeout=timeout)
        if answer.is_file():
            return json.loads(answer.read_text(encoding="utf-8"))
    errors = [m.group(1).strip() for m in re.finditer(r"Error: (.+)", text)]
    raise RuntimeError(tr("Unreal closed before the map was ready: {error}", error=" | ".join(errors[-3:]) or "?"))
