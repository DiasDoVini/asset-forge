"""Send to Unreal: stages the assets and runs the importer, headless or inside an editor that is already open.

Rules that keep the user's project safe:
- the destination is always a project the user registered and named in the call; there is no default;
- everything is created under /Game/AssetForge and tagged; an asset without our tag is never written (checked in the engine);
- the .uproject and the project's settings are never edited;
- a project that is open is never touched from outside: either the editor itself imports (the project must have Unreal's
  "Enable Remote Execution" on and the user must have allowed it here) or the send is refused with an explanation.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Literal

from ..config import get_settings
from ..i18n import tr
from . import BridgeError, unreal_find
from .unreal_stage import UnrealOptions, stage

SCRIPTS = Path(__file__).parent / "engine_scripts"
TIMEOUT = 45 * 60            # the first run of a project compiles shaders and may take many minutes
Mode = Literal["auto", "headless", "live"]
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def work_dir() -> Path:
    return get_settings().projects_dir.parent / "bridge"


def _new_dir(kind: str) -> Path:
    root = work_dir() / kind
    root.mkdir(parents=True, exist_ok=True)
    old = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)[:-4]
    for p in old:                      # the last few stay for diagnosis
        if time.time() - p.stat().st_mtime > 3600:
            shutil.rmtree(p, ignore_errors=True)
    for n in range(1000):
        d = root / (time.strftime("%Y%m%d-%H%M%S") + (f"-{n}" if n else ""))
        try:
            d.mkdir()
            return d
        except FileExistsError:
            continue
    raise BridgeError(tr("could not create a work folder in {path}", path=root))


def _command(engine: unreal_find.Engine, uproject: Path, script: Path) -> list[str]:
    return [engine.cmd, str(uproject), "-run=pythonscript", f"-script={script.as_posix()}", "-EnablePlugins=PythonScriptPlugin,EditorScriptingUtilities",
            "-unattended", "-nopause", "-nosplash", "-AllowCommandletRendering", "-RenderOffscreen", "-NoSound", "-stdout", "-FullStdOutLogOutput"]


def _loader(job: Path) -> str:
    """Python source that loads the importer fresh and runs one job (used headless and in the open editor)."""
    return ("import importlib.util as _u\n"
            f"_s = _u.spec_from_file_location('forge_unreal_import', {(SCRIPTS / 'unreal_import.py').as_posix()!r})\n"
            "_m = _u.module_from_spec(_s)\n_s.loader.exec_module(_m)\n"
            f"_m.main({job.as_posix()!r})\n")


def explain_log(log: Path) -> str:
    """The part of Unreal's log that says what went wrong, with a hint for the common cases."""
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if re.search(r"modules are missing or built with a different engine version|Incompatible or missing module", text):
        return tr("the project has C++ code that is not compiled for this engine: open it once in Unreal and let it build")
    if "PythonScriptPlugin" in text and "not found" in text:
        return tr("this engine has no Python plugin")
    lines = [re.sub(r"^\[[^\]]*\]\[[^\]]*\]", "", ln).strip() for ln in text.splitlines()
             if re.search(r"\b(Error|Fatal|Critical)\b[: ]", ln) and "0 error" not in ln]
    return "\n".join(dict.fromkeys(lines))[-1500:]


def run_headless(engine: unreal_find.Engine, uproject: Path, job: Path, *, log: Callable[[str], None] = lambda s: None,
                 cancel: Callable[[], bool] = lambda: False) -> dict[str, Any]:
    d = job.parent
    script = d / "run.py"
    script.write_text(_loader(job), encoding="utf-8")
    logfile = d / "unreal.log"
    log(tr("opening {name} in Unreal {version} without a window (the first time can take a few minutes)", name=uproject.stem, version=engine.version))
    with logfile.open("wb") as f:
        proc = subprocess.Popen(_command(engine, uproject, script), stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        start, seen = time.time(), 0
        said: set[str] = set()
        while proc.poll() is None:
            if cancel() or time.time() - start > TIMEOUT:
                proc.kill()             # only the process started here
                proc.wait()
                raise BridgeError(tr("cancelled") if cancel() else tr("Unreal took more than {n} minutes and was stopped", n=TIMEOUT // 60))
            time.sleep(0.5)
            try:
                with logfile.open("rb") as r:
                    r.seek(seen)
                    chunk = r.read()
                last = chunk.rfind(b"\n") + 1
                seen += last
                for ln in chunk[:last].decode("utf-8", "replace").splitlines():
                    if "Asset Forge:" in ln:
                        text = ln.split("Asset Forge:", 1)[1].strip()
                        if text not in said:            # Unreal repeats the warnings in the summary at the end
                            said.add(text)
                            log(text)
            except OSError:
                pass
    result = d / "result.json"
    if not result.exists():
        raise BridgeError(tr("Unreal closed without importing (code {code}). {why}", code=proc.returncode, why=explain_log(logfile))
                          + "\n" + tr("Full log: {path}", path=logfile))
    return json.loads(result.read_text(encoding="utf-8"))


def _remote_module(engine: unreal_find.Engine):
    """Unreal's own remote execution client, loaded from the user's install (it is Epic's code, so it is not copied here)."""
    f = next(iter(sorted(Path(engine.dir).glob("Engine/Plugins/**/PythonScriptPlugin/Content/Python/remote_execution.py"))), None)
    if f is None:
        raise BridgeError(tr("this engine has no Python plugin"))
    spec = importlib.util.spec_from_file_location("forge_unreal_remote_execution", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_live(engine: unreal_find.Engine, uproject: Path, job: Path, *, log: Callable[[str], None] = lambda s: None,
             wait: float = 8.0) -> dict[str, Any]:
    """Runs the job in the open editor of this exact project, through Unreal's Python remote execution (this computer only)."""
    remote = _remote_module(engine).RemoteExecution()
    remote.start()
    try:
        want, deadline, node = unreal_find._norm(uproject.parent), time.time() + wait, None
        while node is None and time.time() < deadline:
            time.sleep(0.3)
            node = next((n for n in remote.remote_nodes if unreal_find._norm(n.get("project_root", "")) == want), None)
        if node is None:
            raise BridgeError(tr("the open editor did not answer. In Unreal, turn on Edit > Project Settings > Plugins > Python > "
                                 "Enable Remote Execution, or close the project and send again"))
        log(tr("importing in the editor that is open ({name})", name=uproject.stem))
        remote.open_command_connection(node["node_id"])
        script = job.parent / "run.py"
        script.write_text(_loader(job), encoding="utf-8")
        answer = remote.run_command(f"exec(open({script.as_posix()!r}, encoding='utf-8').read(), {{}})", unattended=True, exec_mode="ExecuteStatement")
    finally:
        remote.stop()
    result = job.parent / "result.json"
    if not result.exists():
        raise BridgeError(tr("the editor did not finish the import: {why}", why=str(answer.get("result"))[:800]))
    return json.loads(result.read_text(encoding="utf-8"))


def send(project, refs: list[str], uproject: str, options: UnrealOptions | dict[str, Any] | None = None, *, mode: Mode = "auto",
         log: Callable[[str], None] = lambda s: None, cancel: Callable[[], bool] = lambda: False) -> dict[str, Any]:
    """Imports the assets into a registered project and returns what was created, per asset."""
    if not (uproject or "").strip():
        raise BridgeError(tr("say which Unreal project will receive the assets"))
    row = unreal_find.find_registered(uproject)
    target = Path(row["path"])
    engine = unreal_find.engine_for(target)
    if engine is None:
        raise BridgeError(tr("the Unreal version this project uses is not installed (or was not found): add its folder in Options > Connected tools"))
    if int(engine.version.split(".")[0]) < 5:
        raise BridgeError(tr("Unreal 5 is needed; this project uses {version}", version=engine.version))
    opts = options if isinstance(options, UnrealOptions) else UnrealOptions.model_validate(options or {})
    key = unreal_find._norm(target)
    with _locks_guard:
        lock = _locks.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        raise BridgeError(tr("another send to this project is still running"))
    try:
        opened = unreal_find.is_open(target)
        live = mode == "live" or (mode == "auto" and opened)
        if live and not opened:
            raise BridgeError(tr("the project is not open in Unreal"))
        if live and not row.get("live"):
            raise BridgeError(tr("{name} is open in Unreal. Close it and send again, or allow 'Send into the open editor' for this project in "
                                 "Options > Connected tools", name=target.stem))
        if opened and not live:
            raise BridgeError(tr("{name} is open in Unreal: close it before importing without a window", name=target.stem))
        d = _new_dir("unreal")
        log(tr("preparing {n} asset(s)", n=len(refs)))
        known = (unreal_find.manifest(target).get("folders") or {}).get(project.slug) or {}
        staged = stage(project, refs, d, opts, forward_shading=unreal_find.forward_shading(target.parent), known=known)
        run = run_live(engine, target, Path(staged.job), log=log) if live else run_headless(engine, target, Path(staged.job), log=log, cancel=cancel)
        warnings = {i["ref"]: i.get("warnings") or [] for i in staged.items}
        for it in run.get("items", []):
            it["warnings"] = [*warnings.get(it["ref"], []), *(it.get("warnings") or [])]
        if run.get("error"):
            raise BridgeError(tr("Unreal could not import: {why}", why=str(run["error"]).strip().splitlines()[-1]))
        unreal_find.mark_used(target)
        return {"project": target.as_posix(), "name": target.stem, "engine": run.get("engine"), "mode": "live" if live else "headless",
                "ok": bool(run.get("ok")), "items": run.get("items", []), "manifest": run.get("manifest"), "log": (d / "unreal.log").as_posix() if not live else None}
    finally:
        lock.release()


def open_editor(uproject: str) -> dict[str, Any]:
    row = unreal_find.find_registered(uproject)
    target = Path(row["path"])
    engine = unreal_find.engine_for(target)
    if engine is None:
        raise BridgeError(tr("the Unreal version this project uses is not installed (or was not found): add its folder in Options > Connected tools"))
    if unreal_find.is_open(target):
        return {"opened": False, "already_open": True, "project": target.as_posix()}
    subprocess.Popen([engine.editor, str(target)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0), close_fds=True)
    return {"opened": True, "already_open": False, "project": target.as_posix()}
