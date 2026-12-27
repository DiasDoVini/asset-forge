"""Execution of a pipeline in an isolated subprocess (multiprocessing spawn).

A native crash (access violation in pymeshlab/torch/PIL) kills only the worker; the server
reports the job as an error with the exit code. Cancellation: the parent signals `cancel` (the pipeline
sees it via ctx.check_cancelled / ComfyClient.wait) and, if the worker does not exit within `grace` seconds,
the process is terminated. Prompts the worker left in ComfyUI, for whatever reason, are removed by the parent; if it is
the parent that dies, the worker cancels itself.

Messages from the child to the parent (tuples on the queue):
    ("reserved", slug, version)    version folder created (for cleanup in case of a crash)
    ("log", line)
    ("progress", value, message)
    ("prompt", "opened" | "closed", url, prompt_id, info)   see comfy_prompts
    ("done", ref)
    ("error", "Type: message", cancelled: bool)
"""
from __future__ import annotations

import multiprocessing as mp
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .comfy_prompts import cancelled_message, release
from .i18n import tr

ORPHAN_GRACE = 15.0   # seconds a worker without a parent has to leave ComfyUI and exit

_ctx = mp.get_context("spawn")


@dataclass
class WorkerRequest:
    project_root: str
    pipeline: str
    params: dict[str, Any]
    asset: str | None = None
    name: str | None = None
    tags: list[str] = field(default_factory=list)
    comfy_url: str | None = None
    folder: str | None = None
    category: str | None = None


def _child(req: WorkerRequest, out: Any, cancel_flag: Any) -> None:
    import sys

    # under MCP (stdio) the inherited stdout is the protocol channel: a pipeline print would corrupt it
    sys.stdout = sys.stderr
    from . import comfy_prompts
    from .pipeline import Cancelled
    from .project import Project
    from .runner import run_pipeline

    cancel = threading.Event()

    parent = mp.parent_process()

    def watch() -> None:
        while not cancel.is_set():
            if cancel_flag.wait(0.25):
                cancel.set()
            elif parent is not None and not parent.is_alive():   # nobody will collect the result
                cancel.set()
                time.sleep(ORPHAN_GRACE)
                os._exit(1)

    comfy_prompts.set_listener(lambda ev: out.put(("prompt", *ev)))
    threading.Thread(target=watch, daemon=True).start()
    try:
        project = Project.load(Path(req.project_root))
        av = run_pipeline(
            project, req.pipeline, req.params, asset=req.asset, name=req.name, tags=req.tags,
            comfy_url=req.comfy_url,
            on_log=lambda line: out.put(("log", line)),
            on_progress=lambda v, m: out.put(("progress", v, m)),
            on_reserved=lambda slug, ver: out.put(("reserved", slug, ver)),
            cancel=cancel, folder=req.folder, category=req.category,
        )
        out.put(("done", av.ref))
    except Cancelled:
        out.put(("error", tr("cancelled"), True))
    except BaseException as e:  # noqa: BLE001 - everything becomes a message for the parent
        out.put(("error", f"{type(e).__name__}: {e}", cancel.is_set()))
    finally:
        cancel.set()


def describe_exit(code: int | None) -> str:
    if code is None:
        return tr("process did not finish")
    u = code & 0xFFFFFFFF
    known = {0xC0000005: "access violation", 0xC00000FD: "stack overflow", 0xC0000409: "stack buffer overrun"}
    if u in known:
        return tr("process ended with 0x{u:08X} ({known})", u=u, known=known[u])
    if code < 0:
        return tr("process killed by signal {code}", code=-code)
    return tr("process exited with code {code}", code=code)


class WorkerResult:
    def __init__(self) -> None:
        self.ref: str | None = None
        self.error: str | None = None
        self.cancelled = False
        self.reserved: tuple[str, int] | None = None
        self.exitcode: int | None = None
        self.note: str | None = None    # what the user should know about a cancellation


def run_isolated(req: WorkerRequest, *, on_log: Callable[[str], None] | None = None,
                 on_progress: Callable[[float, str | None], None] | None = None,
                 cancel: threading.Event | None = None, grace: float = 10.0) -> WorkerResult:
    """Blocking (call via asyncio.to_thread). Never raises because of a child crash."""
    out = _ctx.Queue()
    cancel_flag = _ctx.Event()
    proc = _ctx.Process(target=_child, args=(req, out, cancel_flag), daemon=True, name=f"forge-{req.pipeline}")
    proc.start()
    res = WorkerResult()
    cancel_at: float | None = None
    finished = False
    prompts: dict[tuple[str, str], bool] = {}   # prompts still in ComfyUI -> slow to interrupt
    slow: dict[tuple[str, str], bool] = {}

    def handle(msg: tuple) -> None:
        nonlocal finished
        kind = msg[0]
        if kind == "log" and on_log:
            on_log(msg[1])
        elif kind == "progress" and on_progress:
            on_progress(msg[1], msg[2])
        elif kind == "reserved":
            res.reserved = (msg[1], msg[2])
        elif kind == "prompt":
            _, event, url, pid, info = msg
            if event == "opened":
                prompts[url, pid] = slow[url, pid] = bool(info)
            else:
                prompts.pop((url, pid), None)
                if info != "finished":
                    res.note = cancelled_message(info, slow.get((url, pid), False))
        elif kind == "done":
            res.ref, finished = msg[1], True
        elif kind == "error":
            res.error, res.cancelled, finished = msg[1], bool(msg[2]), True

    while True:
        try:
            handle(out.get(timeout=0.25))
            continue
        except queue.Empty:
            pass
        if cancel is not None and cancel.is_set() and cancel_at is None:
            cancel_flag.set()
            cancel_at = time.monotonic()
        if cancel_at is not None and proc.is_alive() and time.monotonic() - cancel_at > grace:
            proc.terminate()
        if not proc.is_alive():
            # drains what is left in the queue
            while True:
                try:
                    handle(out.get(timeout=0.1))
                except queue.Empty:
                    break
            break
    proc.join(5)
    res.exitcode = proc.exitcode
    for (url, pid), is_slow in prompts.items():
        res.note = cancelled_message(release(url, pid), is_slow)
    if not finished:
        res.cancelled = cancel_at is not None
        res.error = tr("cancelled (process terminated)") if res.cancelled else describe_exit(proc.exitcode)
    return res
