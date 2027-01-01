"""Jobs started by an agent over MCP: they run in the background of the MCP process, so a call can wait for them, leave and
ask again later (job_status), whatever time limit the agent's program has."""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .i18n import tr
from .jobstore import JobLog, default_store, new_job, run_job

WAIT = 1500.0     # seconds run_pipeline waits before it answers with the job id; below the limit of known agents (30 min)


@dataclass
class Running:
    id: str
    cancel: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    log: JobLog | None = None
    asset: Any = None
    error: BaseException | None = None


_running: dict[str, Running] = {}


def start(jobs: list[tuple[dict[str, Any], Callable[[Running], Any]]]) -> list[Running]:
    """Each item: (request as in the history, function that runs it). They run one after the other, in the background."""
    store = default_store()
    todo: queue.SimpleQueue = queue.SimpleQueue()
    out = []
    for request, fn in jobs:
        retry_of = request.pop("retry_of", None)
        job = new_job("mcp", request, retry_of=retry_of, status="queued")
        r = Running(job["id"], log=job["logs"])
        store.save(job)
        _running[r.id] = r
        todo.put((r, job, fn))
        out.append(r)

    def work() -> None:
        while not todo.empty():
            r, job, fn = todo.get()
            try:
                r.asset = run_job(store, job, lambda _log: fn(r), cancelled=r.cancel.is_set)
            except BaseException as e:  # noqa: BLE001 - told to whoever asks for the job
                r.error = e
            finally:
                r.done.set()

    threading.Thread(target=work, daemon=True, name="forge-mcp-jobs").start()
    return out


def get(job_id: str) -> Running | None:
    return _running.get(job_id)


def cancel(job_id: str) -> bool:
    """False when this process is not the one running it."""
    r = _running.get(job_id)
    if r is None or r.done.is_set():
        return False
    r.cancel.set()
    return True


def status(job_id: str) -> dict[str, Any]:
    """What the history knows of a job, whoever runs it."""
    row = default_store().get(job_id)
    if row is None:
        raise ValueError(tr("job not found: {job_id}", job_id=job_id))
    out = {"job_id": row["id"], "status": row["status"], "pipeline": row["request"]["pipeline"], "project": row["request"]["project"],
           "progress": round(row["progress"] or 0, 3), "message": row["message"], "log_tail": row["logs"][-8:]}
    if row["result"]:
        out["result"] = row["result"]
    if row["error"]:
        out["error"] = row["error"]
    if row["started"] and row["status"] == "running":
        from datetime import datetime, timezone

        out["running_for_s"] = round((datetime.now(timezone.utc) - datetime.fromisoformat(row["started"])).total_seconds())
    return out


def wait(job_id: str, seconds: float, on_news: Callable[[float, str], None] | None = None) -> bool:
    """Waits until the job ends or the time is up; True when it ended. Tells progress at least every 15 s, so the agent's program
    does not take the call for a dead one."""
    end, told, last = time.monotonic() + seconds, 0.0, None
    r = _running.get(job_id)
    while True:
        if r is not None:
            finished = r.done.wait(min(1.0, max(0.0, end - time.monotonic())))
            news = (r.log.value, r.log.message or "") if r.log is not None else (0.0, "")
        else:
            row = default_store().get(job_id)
            finished = row is None or row["status"] not in ("queued", "running")
            news = (row["progress"] or 0, row["message"] or "") if row else (0.0, "")
            if not finished:
                time.sleep(min(1.0, max(0.0, end - time.monotonic())))
        if finished:
            return True
        now = time.monotonic()
        if on_news and (news != last or now - told > 15):
            on_news(*news)
            told, last = now, news
        if now >= end:
            return False
