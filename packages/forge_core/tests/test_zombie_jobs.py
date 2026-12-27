"""Jobs whose process died without writing the end: marked as interrupted, live ones left alone."""
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fake_comfy import FakeComfy  # noqa: E402
from forge_core import comfy_workflows as cw, procs  # noqa: E402
from forge_core.jobstore import INTERRUPTED, JobStore  # noqa: E402


@pytest.fixture
def store(tmp_path):
    return JobStore(tmp_path / "jobs.db")


@pytest.fixture
def dead_process():
    """(pid, token) of a process that ended."""
    p = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    token = procs.start_token(p.pid)
    assert token and procs.is_alive(p.pid, token)
    p.communicate(b"\n")
    return p.pid, token


def _job(job_id, source="cli", status="running", hours_ago=0.0):
    t = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
    return {"id": job_id, "created": t, "started": t, "status": status, "source": source,
            "request": {"project": "demo", "pipeline": "fake.draw", "params": {}}}


def _owner(store, job_id, pid=None, token=None, host=None):
    """Rewrites the recorded process (pid None = record of an older version)."""
    with sqlite3.connect(store.path) as c:
        c.execute("DELETE FROM job_process WHERE id=?", (job_id,))
        if pid is not None:
            c.execute("INSERT INTO job_process VALUES (?,?,?,?)", (job_id, pid, token, host or procs.host()))


def test_process_identity(dead_process):
    me = procs.own_token()
    assert me and procs.is_alive(os.getpid(), me) and procs.is_alive(os.getpid(), None)
    assert not procs.is_alive(os.getpid(), "another start time")      # reused pid
    assert not procs.is_alive(*dead_process)


def test_only_dead_jobs_are_marked(store, dead_process):
    store.save(_job("live", hours_ago=2000))            # this process, no matter how old
    store.save(_job("live-server", source="server"))
    store.save(_job("dead", source="mcp"))
    _owner(store, "dead", *dead_process)
    store.save(_job("reused"))
    _owner(store, "reused", os.getpid(), "another start time")
    store.save(_job("old-record", hours_ago=25))
    _owner(store, "old-record")
    store.save(_job("recent-record", hours_ago=1))
    _owner(store, "recent-record")
    store.save(_job("elsewhere", hours_ago=1))
    _owner(store, "elsewhere", *dead_process, host="another-computer")
    calls = []
    store.on_dead = lambda: calls.append(1)
    rows = {r["id"]: r for r in store.list()}
    assert {i for i, r in rows.items() if r["status"] == "error"} == {"dead", "reused", "old-record"}
    assert rows["dead"]["error"] == INTERRUPTED and rows["dead"]["finished"]
    assert calls == [1]
    store.list()
    assert calls == [1]
    assert len(store.list(status="running")) == 4


def test_server_records_without_a_process_wait_for_the_server_start(store):
    store.save(_job("s", source="server", hours_ago=30))
    _owner(store, "s")
    assert store.get("s")["status"] == "running"
    assert store.reap(server_start=True) == 1
    assert store.get("s")["status"] == "error"


def test_finished_job_forgets_its_process(store, dead_process):
    store.save(_job("a"))
    store.save({**_job("a"), "status": "done"})
    with sqlite3.connect(store.path) as c:
        assert c.execute("SELECT COUNT(*) FROM job_process").fetchone() == (0,)


def test_older_database_keeps_working(tmp_path):
    db = tmp_path / "jobs.db"
    JobStore(db).save(_job("x", hours_ago=2000))
    with sqlite3.connect(db) as c:
        c.execute("DROP TABLE job_process")
    assert JobStore(db).get("x")["status"] == "error"
    with sqlite3.connect(db) as c:      # an older version writes rows with exactly these columns
        c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("y", "t", None, None, "done", "p", "x", "{}",
                                                                             None, None, 0, None, "[]", "cli", None))


def test_prompts_of_dead_processes_leave_comfy(tmp_path, monkeypatch, dead_process):
    monkeypatch.setattr(cw, "_dir", lambda: tmp_path)
    comfy = FakeComfy()
    try:
        comfy.running, comfy.pending = ["mine", ], ["dead", "foreign"]
        for pid in ("mine", "dead", "finished"):
            cw.record(comfy.url, {}, prompt_id=pid)
        for pid in ("dead", "finished"):
            f = tmp_path / f"{pid}.json"
            f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), "pid": dead_process[0],
                                     "pid_token": dead_process[1]}), encoding="utf-8")
        assert cw.cancel_orphans() == 1
        assert comfy.pending == ["foreign"] and comfy.interrupts == []
    finally:
        comfy.close()
