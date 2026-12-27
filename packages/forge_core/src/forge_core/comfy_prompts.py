"""Life cycle of the prompts Asset Forge leaves in a ComfyUI queue: who is responsible for them and how to take them out.

A prompt outlives the process that submitted it: if a cancelled or killed job does not remove it, it keeps the GPU busy
for nothing. `ComfyClient` removes its own prompt when the wait ends early, and reports each prompt through `notify()`
so that the server, which can outlive the worker subprocess, can do it when the worker could not.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Literal

import httpx

from .i18n import tr

log = logging.getLogger("forge.comfy")

Outcome = Literal["removed", "interrupted", "gone"]
# ("opened", url, prompt_id, slow_interrupt) after submission; ("closed", url, prompt_id, outcome) when nothing is left in
# ComfyUI: "finished" or the outcome of cancel_prompt()
Listener = Callable[[tuple[str, str, str, Any]], None]

_listener: Listener | None = None


def set_listener(fn: Listener | None) -> None:
    """One per process: the worker subprocess runs a single job."""
    global _listener
    _listener = fn


def notify(event: str, url: str, prompt_id: str, info: Any = None) -> None:
    if _listener is not None:
        _listener((event, url, prompt_id, info))


def slow_to_interrupt(graph: dict[str, Any]) -> bool:
    """The ComfyUI-Trellis2 nodes never check for an interrupt: it only takes effect when the running node ends."""
    return any(str(n.get("class_type", "")).startswith("Trellis2") for n in graph.values() if isinstance(n, dict))


def cancelled_message(outcome: str | None, slow: bool) -> str:
    if outcome == "interrupted" and slow:
        return tr("cancelled; TRELLIS only stops at the end of the current sampling, so the GPU stays busy until then")
    return tr("cancelled")


def cancel_prompt(url: str, prompt_id: str, timeout: float = 5.0) -> Outcome:
    """Takes one prompt out of ComfyUI: deleted if waiting, interrupted if it is the one running. Never touches another
    prompt. Raises httpx.HTTPError if ComfyUI does not answer."""
    def ids(q: dict[str, Any], key: str) -> set[str]:
        return {e[1] for e in q.get(key, [])}

    outcome: Outcome = "gone"
    with httpx.Client(base_url=url, timeout=timeout) as c:
        for _ in range(2):   # the second look catches a prompt that started running while it was being deleted
            r = c.get("/queue")
            r.raise_for_status()
            q = r.json()
            if prompt_id in ids(q, "queue_running"):
                # the id makes current ComfyUI versions check again that this is the prompt being interrupted
                c.post("/interrupt", json={"prompt_id": prompt_id}).raise_for_status()
                return "interrupted"
            if prompt_id not in ids(q, "queue_pending"):
                break
            c.post("/queue", json={"delete": [prompt_id]}).raise_for_status()
            outcome = "removed"
    return outcome


def release(url: str, prompt_id: str, patience: float = 1800.0) -> Outcome | None:
    """cancel_prompt() for a prompt whose owner is gone. Heavy nodes keep ComfyUI from answering for minutes, so after a
    timeout it keeps trying in the background (returns None). If ComfyUI is down there is no queue left to clean."""
    try:
        return cancel_prompt(url, prompt_id)
    except httpx.TimeoutException:
        pass
    except (httpx.HTTPError, ValueError) as e:
        log.warning("could not remove prompt %s from %s: %s", prompt_id, url, e)
        return None

    def insist() -> None:
        end = time.monotonic() + patience
        while time.monotonic() < end:
            try:
                cancel_prompt(url, prompt_id, timeout=60)
                return
            except httpx.TimeoutException:
                continue
            except (httpx.HTTPError, ValueError):
                return

    threading.Thread(target=insist, daemon=True, name=f"release-{prompt_id[:8]}").start()
    return None
