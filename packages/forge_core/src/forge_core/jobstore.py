"""Persistent job history (SQLite in <projects_dir>/.forge/jobs.db).

Records jobs from the server, CLI and MCP so failures can be looked up and repeated without retyping.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import procs

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    created TEXT NOT NULL,
    started TEXT, finished TEXT,
    status TEXT NOT NULL,
    project TEXT NOT NULL,
    pipeline TEXT NOT NULL,
    request TEXT NOT NULL,       -- JSON of the JobRequest (params, asset, name, tags)
    result TEXT, error TEXT,
    progress REAL DEFAULT 0, message TEXT,
    logs TEXT,                   -- JSON (last lines)
    source TEXT DEFAULT 'server',
    retry_of TEXT
);
CREATE INDEX IF NOT EXISTS jobs_created ON jobs(created DESC);
-- process that runs each unfinished job (a separate table: older versions keep reading and writing `jobs`)
CREATE TABLE IF NOT EXISTS job_process (id TEXT PRIMARY KEY, pid INTEGER NOT NULL, token TEXT, host TEXT);
"""

MAX_LOG_LINES = 300
INTERRUPTED = "interrupted (server restarted or process ended)"


class JobStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.on_dead: Callable[[], None] | None = None   # called when reap() finds jobs whose process died
        with self._conn() as c:
            c.executescript(_SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def save(self, job: dict[str, Any]) -> None:
        """Upsert of a job (dict in the format of Job.model_dump(mode='json'))."""
        req = job["request"]
        row = (job["id"], job["created"], job.get("started"), job.get("finished"), job["status"], req["project"],
               req["pipeline"], json.dumps(req, ensure_ascii=False), job.get("result"), job.get("error"),
               job.get("progress", 0), job.get("message"), json.dumps((job.get("logs") or [])[-MAX_LOG_LINES:], ensure_ascii=False),
               job.get("source", "server"), job.get("retry_of"))
        with self._lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
            if job["status"] in ("queued", "running"):
                c.execute("INSERT OR REPLACE INTO job_process VALUES (?,?,?,?)",
                          (job["id"], os.getpid(), procs.own_token(), procs.host()))
            else:
                c.execute("DELETE FROM job_process WHERE id=?", (job["id"],))

    @staticmethod
    def _row(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        d["request"] = json.loads(d["request"])
        d["logs"] = json.loads(d["logs"] or "[]")
        return d

    def get(self, job_id: str) -> dict[str, Any] | None:
        self.reap()
        with self._conn() as c:
            r = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self._row(r) if r else None

    def list(self, project: str | None = None, status: str | None = None, pipeline: str | None = None,
             limit: int = 200) -> list[dict[str, Any]]:
        self.reap()
        where, args = [], []
        if project:
            where.append("project=?"); args.append(project)
        if status:
            st = status.split(",")
            where.append(f"status IN ({','.join('?' * len(st))})"); args += st
        if pipeline:
            where.append("pipeline=?"); args.append(pipeline)
        sql = "SELECT * FROM jobs" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY created DESC LIMIT ?"
        with self._conn() as c:
            rows = c.execute(sql, [*args, limit]).fetchall()
        return [self._row(r) for r in rows]

    def delete(self, job_id: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM jobs WHERE id=?", (job_id,))

    def clear(self, status: str | None = None, project: str | None = None) -> int:
        where, args = ["status NOT IN ('queued','running')"], []
        if status:
            st = status.split(",")
            where.append(f"status IN ({','.join('?' * len(st))})"); args += st
        if project:
            where.append("project=?"); args.append(project)
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM jobs WHERE " + " AND ".join(where), args).rowcount

    def reap(self, server_start: bool = False) -> int:
        """Jobs left 'running/queued' by a process that no longer exists become errors. Records without a known process
        (older versions, another computer) count as dead after a day, since a live one would have written something; those
        of an older server only when this server starts (`server_start`), as nothing else writes them."""
        day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        with self._conn() as c:
            rows = c.execute(
                "SELECT j.id, j.source, COALESCE(j.started, j.created) AS since, p.pid, p.token, p.host "
                "FROM jobs j LEFT JOIN job_process p ON p.id = j.id WHERE j.status IN ('queued','running')").fetchall()
        dead = []
        for r in rows:
            if r["pid"] is not None and r["host"] == procs.host():
                gone = not procs.is_alive(r["pid"], r["token"])
            elif r["pid"] is None and r["source"] == "server":
                gone = server_start
            else:
                gone = r["since"] < day_ago
            if gone:
                dead.append(r["id"])
        if not dead:
            return 0
        now = datetime.now(timezone.utc).isoformat()
        marked = 0
        with self._lock, self._conn() as c:
            for job_id in dead:
                marked += c.execute("UPDATE jobs SET status='error', error=?, finished=? "
                                    "WHERE id=? AND status IN ('queued','running')", (INTERRUPTED, now, job_id)).rowcount
                c.execute("DELETE FROM job_process WHERE id=?", (job_id,))
        if marked and self.on_dead is not None:
            self.on_dead()
        return marked


def default_store() -> JobStore:
    from .config import get_settings

    return JobStore(get_settings().projects_dir / ".forge" / "jobs.db")


def record_direct_run(source: str, project: str, pipeline: str, params: dict[str, Any], asset: str | None,
                      name: str | None, tags: list[str] | None, fn, retry_of: str | None = None):
    """Runs `fn()` (synchronous run_pipeline) recording the job in the history (CLI/MCP)."""
    import uuid

    store = default_store()
    now = lambda: datetime.now(timezone.utc).isoformat()  # noqa: E731
    job: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12], "created": now(), "started": now(), "status": "running", "source": source,
        "request": {"project": project, "pipeline": pipeline, "params": params, "asset": asset, "name": name, "tags": tags or []},
        "logs": [], "retry_of": retry_of,
    }
    store.save(job)
    try:
        av = fn(job["logs"])
        job.update(status="done", result=av.ref, progress=1.0)
        return av
    except BaseException as e:
        job.update(status="error", error=f"{type(e).__name__}: {e}")
        raise
    finally:
        job["finished"] = now()
        store.save(job)
