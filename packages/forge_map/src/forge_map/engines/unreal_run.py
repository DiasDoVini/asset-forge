"""Builds an exported Unreal package in a project without opening the editor by hand.

    engines()                          installed engines, newest first
    import_package(folder, uproject)   runs the package's import_map.py headless; returns its report

An engine is found through FORGE_UNREAL_EDITOR (the engine's folder or its UnrealEditor-Cmd) or the Epic launcher's list.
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


def launcher_list() -> Path:
    base = os.environ.get("PROGRAMDATA") or "/Users/Shared"
    return Path(base) / "Epic" / "UnrealEngineLauncher" / "LauncherInstalled.dat"


def engines(launcher: Path | None = None) -> list[dict[str, Any]]:
    """[{version: (5, 9), cmd: path}]: the one of the environment variable first, then the launcher's, newest first."""
    out: list[dict[str, Any]] = []
    chosen = os.environ.get(ENV)
    if chosen and (cmd := _command(Path(chosen))):
        out.append({"version": _version(cmd), "cmd": str(cmd)})
    try:
        items = json.loads((launcher or launcher_list()).read_text(encoding="utf-8-sig")).get("InstallationList", [])
    except (OSError, ValueError):
        items = []
    found = [cmd for i in items if re.fullmatch(r"UE_5\.\d+", str(i.get("AppName", ""))) and (cmd := _command(Path(i.get("InstallLocation", ""))))]
    seen = {Path(e["cmd"]) for e in out}
    more = [{"version": _version(c), "cmd": str(c)} for c in dict.fromkeys(found) if c not in seen]
    return out + sorted(more, key=lambda e: e["version"], reverse=True)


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
    if engine:
        cmd = _command(Path(engine))
    else:
        cmd = next((Path(e["cmd"]) for e in engines()), None)
    if cmd is None:
        raise FileNotFoundError(tr("Unreal Engine 5 was not found: set {env} to its folder", env=ENV))
    log(tr("building the map with {engine}", engine=cmd))
    with tempfile.TemporaryDirectory(prefix="forge-unreal-") as tmp:
        answer = Path(tmp) / "report.json"
        text = run_script(script, project, str(cmd), env={"ASSET_FORGE_REPORT": str(answer)}, timeout=timeout)
        if answer.is_file():
            return json.loads(answer.read_text(encoding="utf-8"))
    errors = [m.group(1).strip() for m in re.finditer(r"Error: (.+)", text)]
    raise RuntimeError(tr("Unreal closed before the map was ready: {error}", error=" | ".join(errors[-3:]) or "?"))
