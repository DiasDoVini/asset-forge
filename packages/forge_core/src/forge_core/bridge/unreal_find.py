"""Finds Unreal Engine installs and describes the projects the user registered.

Projects are never searched for on disk nor chosen by default: the user adds a .uproject and picks it on every send.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .. import procs, user_settings
from ..i18n import tr
from . import BridgeError

SECTION = "unreal"


class Engine(BaseModel):
    version: str              # "5.9"
    full: str                 # "5.9.1"
    dir: str
    cmd: str                  # UnrealEditor-Cmd
    editor: str
    source: str               # launcher | registry | setting


def _exe(root: Path, name: str) -> Path:
    if os.name == "nt":
        return root / "Engine/Binaries/Win64" / f"{name}.exe"
    return root / "Engine/Binaries" / ("Mac" if os.uname().sysname == "Darwin" else "Linux") / name


def read_engine(root: str | Path, source: str) -> Engine | None:
    """None when the folder has no usable editor (uninstalled engines stay listed by the launcher)."""
    root = Path(root)
    if root.name == "Engine" and (root / "Build").is_dir():
        root = root.parent
    cmd = _exe(root, "UnrealEditor-Cmd")
    if not cmd.exists():
        cmd = _exe(root, "UnrealEditor")
    if not cmd.exists():
        return None
    try:
        v = json.loads((root / "Engine/Build/Build.version").read_text(encoding="utf-8"))
        full = f"{v['MajorVersion']}.{v['MinorVersion']}.{v['PatchVersion']}"
    except (OSError, ValueError, KeyError):
        m = re.search(r"(\d+)\.(\d+)", root.name)
        full = f"{m[1]}.{m[2]}.0" if m else "5.0.0"
    return Engine(version=".".join(full.split(".")[:2]), full=full, dir=root.as_posix(), cmd=cmd.as_posix(),
                  editor=_exe(root, "UnrealEditor").as_posix(), source=source)


def _launcher_file() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "Epic/UnrealEngineLauncher/LauncherInstalled.dat"
    return Path.home() / "Library/Application Support/Epic/UnrealEngineLauncher/LauncherInstalled.dat"


def launcher_engines(path: Path | None = None) -> list[str]:
    try:
        rows = json.loads((path or _launcher_file()).read_text(encoding="utf-8")).get("InstallationList", [])
    except (OSError, ValueError):
        return []
    return [r["InstallLocation"] for r in rows if re.fullmatch(r"UE_\d+\.\d+\w*", r.get("AppName", "")) and r.get("InstallLocation")]


def registry_engines() -> list[str]:
    if os.name != "nt":
        return []
    import winreg

    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EpicGames\Unreal Engine") as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    with winreg.OpenKey(k, winreg.EnumKey(k, i)) as v:
                        out.append(winreg.QueryValueEx(v, "InstalledDirectory")[0])
                except OSError:
                    continue
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Epic Games\Unreal Engine\Builds") as k:
            out += [winreg.EnumValue(k, i)[1] for i in range(winreg.QueryInfoKey(k)[1])]
    except OSError:
        pass
    return out


def engines() -> list[Engine]:
    """Newest first, without repeats."""
    found: dict[str, Engine] = {}
    for source, dirs in (("setting", user_settings.get(SECTION, "engines", []) or []), ("launcher", launcher_engines()),
                         ("registry", registry_engines())):
        for d in dirs:
            e = read_engine(d, source)
            if e:
                found.setdefault(os.path.normcase(os.path.normpath(e.dir)), e)
    return sorted(found.values(), key=lambda e: [int(x) for x in e.full.split(".")], reverse=True)


def add_engine(path: str) -> Engine:
    e = read_engine(path.strip().strip('"'), "setting")
    if e is None:
        raise BridgeError(tr("no Unreal editor in this folder: choose the one that contains 'Engine' (e.g. UE_5.9)"))
    cur = user_settings.get(SECTION, "engines", []) or []
    if e.dir not in cur:
        user_settings.update(SECTION, engines=[*cur, e.dir])
    return e


# ---------------------------------------------------------------- projects

def _ini_flag(root: Path, section: str, key: str) -> str | None:
    """Last value of a key in Config/DefaultEngine.ini (Unreal's ini repeats keys, so configparser does not apply)."""
    value, cur = None, ""
    try:
        lines = (root / "Config/DefaultEngine.ini").read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            cur = line[1:-1]
        elif cur.lower() == section.lower() and "=" in line and not line.startswith(";"):
            k, v = line.split("=", 1)
            if k.strip().lstrip("+").lower() == key.lower():
                value = v.strip()
    return value


def forward_shading(root: Path) -> bool:
    return (_ini_flag(root, "/Script/Engine.RendererSettings", "r.ForwardShading") or "").lower() in ("true", "1")


def remote_execution(root: Path) -> bool:
    return (_ini_flag(root, "/Script/PythonScriptPlugin.PythonScriptPluginSettings", "bRemoteExecution") or "").lower() in ("true", "1")


def _norm(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def normalize_project(path: str) -> Path:
    p = Path(path.strip().strip('"'))
    if p.is_dir():
        found = sorted(p.glob("*.uproject"))
        if len(found) != 1:
            raise BridgeError(tr("choose the .uproject file of the project"))
        p = found[0]
    if p.suffix.lower() != ".uproject" or not p.is_file():
        raise BridgeError(tr("this is not an Unreal project (.uproject): {path}", path=path))
    return p


def _registered() -> list[dict[str, Any]]:
    rows = user_settings.get(SECTION, "projects", []) or []
    return [r for r in rows if isinstance(r, dict) and r.get("path")]


def add_project(path: str) -> dict[str, Any]:
    p = normalize_project(path)
    rows = _registered()
    if not any(_norm(r["path"]) == _norm(p) for r in rows):
        user_settings.update(SECTION, projects=[*rows, {"path": p.as_posix(), "added": time.time(), "live": False}])
    return project_info(p)


def remove_project(path: str) -> None:
    """Only forgets it: nothing in the Unreal project changes."""
    user_settings.update(SECTION, projects=[r for r in _registered() if _norm(r["path"]) != _norm(path)])


def set_live(path: str, live: bool) -> dict[str, Any]:
    """Allows sending into this project's open editor (off by default)."""
    rows = _registered()
    row = next((r for r in rows if _norm(r["path"]) == _norm(path)), None)
    if row is None:
        raise BridgeError(tr("add the project first"))
    row["live"] = bool(live)
    user_settings.update(SECTION, projects=rows)
    return project_info(Path(row["path"]))


def mark_used(path: str | Path) -> None:
    rows = _registered()
    for r in rows:
        if _norm(r["path"]) == _norm(path):
            r["used"] = time.time()
    user_settings.update(SECTION, projects=rows)


def registered(path: str) -> dict[str, Any]:
    """The registration of a project; sending to one that the user never added is refused."""
    row = next((r for r in _registered() if _norm(r["path"]) == _norm(path)), None)
    if row is None:
        raise BridgeError(tr("this Unreal project is not in the list: add it in Options > Connected tools (or: forge unreal add <file>)"))
    if not Path(row["path"]).is_file():
        raise BridgeError(tr("the project is no longer there: {path}", path=row["path"]))
    return row


def find_registered(name_or_path: str) -> dict[str, Any]:
    """Accepts the path or the project's name (when only one has it)."""
    hits = [r for r in _registered() if Path(r["path"]).stem.lower() == name_or_path.strip().lower()]
    if len(hits) == 1:
        return registered(hits[0]["path"])
    if len(hits) > 1:
        raise BridgeError(tr("more than one project is called '{name}': use the full path", name=name_or_path))
    return registered(name_or_path)


def engine_for(uproject: Path, available: list[Engine] | None = None) -> Engine | None:
    """The engine the project asks for. A different version would convert the project, so there is no fallback to another one."""
    available = engines() if available is None else available
    try:
        want = str(json.loads(uproject.read_text(encoding="utf-8-sig")).get("EngineAssociation") or "")
    except (OSError, ValueError):
        return None
    if re.fullmatch(r"\d+\.\d+", want):
        return next((e for e in available if e.version == want), None)
    if os.name == "nt" and want.startswith("{"):        # engine built from source
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Epic Games\Unreal Engine\Builds") as k:
                return read_engine(winreg.QueryValueEx(k, want)[0], "registry")
        except OSError:
            return None
    if not want:                                        # project inside a source build
        for parent in uproject.resolve().parents:
            if (parent / "Engine/Build/Build.version").is_file():
                return read_engine(parent, "registry")
    return None


def manifest(uproject: Path) -> dict[str, Any]:
    try:
        d = json.loads((uproject.parent / "Content/AssetForge/asset-forge.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def project_info(uproject: Path, running: list[str] | None = None, available: list[Engine] | None = None) -> dict[str, Any]:
    root = uproject.parent
    row = next((r for r in _registered() if _norm(r["path"]) == _norm(uproject)), {})
    if not uproject.is_file():
        return {"path": uproject.as_posix(), "name": uproject.stem, "missing": True, "used": row.get("used")}
    try:
        want = str(json.loads(uproject.read_text(encoding="utf-8-sig")).get("EngineAssociation") or "")
    except (OSError, ValueError):
        want = ""
    e = engine_for(uproject, available)
    lines = editor_command_lines() if running is None else running
    return {"path": uproject.as_posix(), "name": uproject.stem, "missing": False, "engine": want, "engine_installed": e is not None,
            "open": is_open(uproject, lines), "remote_execution": remote_execution(root), "live": bool(row.get("live")),
            "forward_shading": forward_shading(root), "mannequin": (root / "Content/Characters/Mannequins").is_dir(),
            "assets_sent": len(manifest(uproject).get("assets") or {}), "used": row.get("used")}


def projects() -> list[dict[str, Any]]:
    running, available = editor_command_lines(), engines()
    rows = [project_info(Path(r["path"]), running, available) for r in _registered()]
    return sorted(rows, key=lambda r: -(r.get("used") or 0))


# ---------------------------------------------------------------- running editors

def editor_command_lines() -> list[str]:
    """Command lines of the Unreal editors running now (read only)."""
    if os.name == "nt":
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
               "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process -Filter \"Name like 'UnrealEditor%'\" | "
               "ForEach-Object { \"$($_.ProcessId)|$($_.CommandLine)\" }"]
    else:
        cmd = ["ps", "-axo", "command="]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return []
    rows = [line.strip() for line in r.stdout.splitlines() if "UnrealEditor" in line]
    if os.name != "nt":
        return rows
    split = [line.split("|", 1) for line in rows if line.split("|", 1)[0].isdigit()]
    return [line for pid, line in split if procs.start_token(int(pid)) != ""]     # a crashed editor may linger in the list


def is_open(uproject: Path, lines: list[str] | None = None) -> bool:
    lines = editor_command_lines() if lines is None else lines
    want = str(uproject).replace("\\", "/").lower()
    return any(want in line.replace("\\", "/").lower() for line in lines)
