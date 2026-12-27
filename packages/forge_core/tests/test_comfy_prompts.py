"""Prompts left in ComfyUI: cancelling, waiting and cleaning up after a dead worker."""
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # crashy (the child inherits sys.path) and fake_comfy

from fake_comfy import FakeComfy  # noqa: E402
from forge_core import comfy as comfy_mod  # noqa: E402
from forge_core.comfy import ComfyClient, ComfyError  # noqa: E402
from forge_core.comfy_prompts import cancel_prompt  # noqa: E402
from forge_core.pipeline import set_registry  # noqa: E402
from forge_core.project import Project  # noqa: E402
from forge_core.worker import WorkerRequest, run_isolated  # noqa: E402

GRAPH = {"1": {"class_type": "KSampler", "inputs": {}}}


@pytest.fixture
def server():
    s = FakeComfy()
    yield s
    s.close()


def test_cancel_only_touches_its_own_prompt(server):
    server.running, server.pending = ["other"], ["mine", "third"]
    assert cancel_prompt(server.url, "mine") == "removed"
    assert server.pending == ["third"] and server.interrupts == []
    assert cancel_prompt(server.url, "mine") == "gone" and server.interrupts == []
    assert cancel_prompt(server.url, "other") == "interrupted" and server.interrupts == ["other"]


def test_cancelling_the_wait_removes_the_prompt(server):
    server.running = ["other"]
    c = ComfyClient(server.url)
    threading.Timer(0.5, c.cancel_event.set).start()
    with pytest.raises(ComfyError, match="^cancelled$"):
        c.run_workflow(GRAPH)
    assert server.deleted == ["p1"] and server.interrupts == []


def test_cancelling_a_running_trellis_says_it_takes_a_while(server):
    c = ComfyClient(server.url)
    threading.Timer(0.5, c.cancel_event.set).start()
    with pytest.raises(ComfyError, match="TRELLIS only stops at the end"):
        c.run_workflow({"1": {"class_type": "Trellis2ShapeGenerator", "inputs": {}}})
    assert server.interrupts == ["p1"]


def test_wait_only_counts_time_without_progress(server):
    c = ComfyClient(server.url)
    pid = c.queue(GRAPH)
    seen = []

    def work():
        for i in range(8):    # 4 s in total, twice the idle limit
            time.sleep(0.5)
            server.outbox.append({"type": "progress", "data": {"prompt_id": pid, "node": "1", "value": i + 1, "max": 8}})
        server.finish(pid)
        server.outbox.append({"type": "executing", "data": {"prompt_id": pid, "node": None}})

    threading.Thread(target=work, daemon=True).start()
    assert c.wait(pid, lambda v, m: seen.append(v), idle_timeout=2)["status"]["completed"]
    assert seen[-1] == 1.0 and server.interrupts == []


def test_pending_prompt_is_not_idle_but_has_a_hard_limit(server):
    server.websocket = False           # also without a websocket
    server.running = ["other"]
    c = ComfyClient(server.url)
    pid = c.queue(GRAPH)
    t = time.monotonic()
    with pytest.raises(ComfyError, match="FORGE_COMFY_MAX_WAIT"):
        c.wait(pid, idle_timeout=4, max_wait=7)
    assert time.monotonic() - t > 6.5 and server.deleted == [pid]


def test_stuck_prompt_is_interrupted(server, monkeypatch):
    monkeypatch.setenv("FORGE_COMFY_IDLE_TIMEOUT", "1")
    c = ComfyClient(server.url)
    with pytest.raises(ComfyError, match="FORGE_COMFY_IDLE_TIMEOUT"):
        c.run_workflow(GRAPH)
    assert server.interrupts == ["p1"]


def test_prompt_that_left_the_queue_is_reported(server):
    c = ComfyClient(server.url)
    pid = c.queue(GRAPH)
    server.running = []                # queue cleared by somebody else
    with pytest.raises(ComfyError, match="no longer in ComfyUI"):
        c.wait(pid)


def test_comfy_going_down_ends_the_wait(server, monkeypatch):
    monkeypatch.setattr(comfy_mod, "DOWN_LIMIT", 1.0)
    c = ComfyClient(server.url)
    pid = c.queue(GRAPH)
    server.close()
    with pytest.raises(ComfyError, match="went down"):
        c.wait(pid)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_MODALITIES", "crashy:modality")
    set_registry(None)
    yield Project.create(tmp_path / "p")
    set_registry(None)


@pytest.mark.parametrize("pipeline", ["crashy.comfy_hang", "crashy.comfy_wait"])
def test_worker_cancelled_or_killed_leaves_nothing_in_comfy(project, server, pipeline):
    cancel = threading.Event()

    def when_queued():
        while not server.running:
            time.sleep(0.05)
        time.sleep(0.5)
        cancel.set()

    threading.Thread(target=when_queued, daemon=True).start()
    grace = 1.0 if pipeline == "crashy.comfy_hang" else 20.0
    res = run_isolated(WorkerRequest(str(project.root), pipeline, {}, comfy_url=server.url), cancel=cancel, grace=grace)
    assert res.cancelled and server.interrupts == ["p1"]
    assert "TRELLIS" in res.note


def test_worker_leaves_when_its_parent_dies(project, server):
    code = ("import os, sys; from forge_core.worker import WorkerRequest, run_isolated\n"
            "if __name__ == '__main__':\n"
            "    print(os.getpid(), flush=True)\n"
            "    run_isolated(WorkerRequest(sys.argv[1], 'crashy.comfy_wait', {}, comfy_url=sys.argv[2]))\n")
    script = project.root / "parent.py"
    script.write_text(code, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).parent)}
    parent = subprocess.Popen([sys.executable, str(script), str(project.root), server.url], env=env,
                              stdout=subprocess.PIPE, text=True)
    pid = int(parent.stdout.readline())
    _until(lambda: server.running)
    os.kill(pid, signal.SIGTERM)
    _until(lambda: server.interrupts == ["p1"])


def _until(cond, timeout=60):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)
