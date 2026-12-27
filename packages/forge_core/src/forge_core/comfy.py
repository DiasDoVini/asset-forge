"""Minimal ComfyUI API client ("API" workflow format).

Templates: any string value equal to "{{name}}" in the graph inputs is replaced by
`values["name"]` (keeping the value's type). Uploads: `uploads={"name": Path}` uploads the file
to input/forge/ and injects the resulting name into the placeholder "{{name}}".
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

from .comfy_prompts import cancel_prompt, cancelled_message, notify, slow_to_interrupt
from .i18n import tr

ProgressFn = Callable[[float, str | None], None]


POLL_TIMEOUT = 10.0   # per request while waiting; a ComfyUI that is busy is asked again
DOWN_LIMIT = 30.0     # seconds refusing connections before a wait gives up


class ComfyError(RuntimeError):
    pass


class ComfyOffline(ComfyError, httpx.ConnectError):
    """Nothing answers at the URL. Also an httpx error, so code that handles those keeps working."""


class _Http(httpx.Client):
    def send(self, request: httpx.Request, **kw: Any) -> httpx.Response:
        try:
            return super().send(request, **kw)
        except httpx.ConnectError:
            url = f"{request.url.scheme}://{request.url.netloc.decode()}"
            raise ComfyOffline(tr("ComfyUI is offline at {url}. Start it in Options > ComfyUI, or install it in Setup.",
                                  url=url)) from None


def _seconds(var: str, default: float) -> float:
    try:
        value = float(os.environ.get(var) or default)
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass
class ComfyOutput:
    node_id: str
    filename: str
    subfolder: str
    type: str
    path: Path | None = None  # filled in when saved to out_dir
    data: bytes | None = None


def load_workflow(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def fill(graph: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """Replaces "{{key}}" placeholders in inputs. Raises an error if a placeholder is left without a value."""
    g = copy.deepcopy(graph)
    missing: set[str] = set()
    for node in g.values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs", {})
        for k, v in list(inputs.items()):
            if isinstance(v, str) and v.startswith("{{") and v.endswith("}}"):
                key = v[2:-2].strip()
                if key in values:
                    inputs[k] = values[key]
                else:
                    missing.add(key)
    if missing:
        raise ComfyError(tr("placeholders without a value in the workflow: {missing}", missing=sorted(missing)))
    return g


def find_nodes(graph: dict[str, Any], class_type: str | None = None, title: str | None = None) -> list[str]:
    out = []
    for nid, node in graph.items():
        if class_type and node.get("class_type") != class_type:
            continue
        if title and node.get("_meta", {}).get("title") != title:
            continue
        out.append(nid)
    return out


class ComfyClient:
    def __init__(self, url: str = "http://127.0.0.1:8188", timeout: float = 30.0,
                 cancel_event: threading.Event | None = None):
        self.url = url.rstrip("/")
        self.client_id = uuid.uuid4().hex
        self.http = _Http(base_url=self.url, timeout=timeout)
        self.cancel_event = cancel_event or threading.Event()
        # transforms the graph before sending (e.g. hidden safety prompts in 18+ projects)
        self.graph_filter: Any = None
        # project/pipeline/asset of the job, saved with each submitted workflow (Workflows menu)
        self.meta: dict[str, Any] = {}
        self._uploaded: set[str] = set()

    # ---- state --------------------------------------------------------
    def ping(self) -> bool:
        try:
            return self.http.get("/system_stats", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def system_stats(self) -> dict[str, Any]:
        return self._json(self.http.get("/system_stats"))

    def object_info(self, node_class: str | None = None) -> dict[str, Any]:
        return self._json(self.http.get(f"/object_info/{node_class}" if node_class else "/object_info"))

    def models(self, folder: str) -> list[str]:
        """Lists files in a models folder (checkpoints, loras, diffusion_models, ...)."""
        try:
            return self._json(self.http.get(f"/models/{folder}"))
        except ComfyOffline:
            raise
        except ComfyError:
            return []

    # ---- files ------------------------------------------------------
    def upload_image(self, path: str | Path, subfolder: str = "forge", overwrite: bool = True) -> str:
        path = Path(path)
        name = f"{uuid.uuid4().hex[:8]}_{path.name}"
        with path.open("rb") as f:
            r = self.http.post("/upload/image", files={"image": (name, f, "application/octet-stream")},
                               data={"subfolder": subfolder, "type": "input", "overwrite": str(overwrite).lower()})
        d = self._json(r)
        ref = f"{d['subfolder']}/{d['name']}" if d.get("subfolder") else d["name"]
        self._uploaded.add(ref)
        return ref

    def download(self, filename: str, subfolder: str = "", type_: str = "output") -> bytes:
        r = self.http.get("/view", params={"filename": filename, "subfolder": subfolder, "type": type_}, timeout=120)
        if r.status_code != 200:
            raise ComfyError(tr("failed to download {filename}: HTTP {status_code}", filename=filename, status_code=r.status_code))
        return r.content

    # ---- execution ------------------------------------------------------
    def queue(self, graph: dict[str, Any]) -> str:
        """Submits the graph, after checking that this ComfyUI has the nodes and files it needs."""
        from .comfy_preflight import explain_rejection, missing_in
        from .comfy_workflows import record

        missing = missing_in(self.url, graph, lambda: self._json(self.http.get("/object_info", timeout=20)), self._uploaded)
        if missing:
            msg = missing.message(self.url)
            record(self.url, graph, prompt_id=None, meta=self.meta, error=msg)
            raise ComfyError(msg)
        try:
            r = self.http.post("/prompt", json={"prompt": graph, "client_id": self.client_id})
        except httpx.HTTPError as e:
            msg = str(e) if isinstance(e, ComfyOffline) else tr("ComfyUI unreachable: {e}", e=e)
            record(self.url, graph, prompt_id=None, meta=self.meta, error=msg)
            raise e if isinstance(e, ComfyError) else ComfyError(msg) from None
        if r.status_code != 200:
            try:
                detail = r.json()
            except Exception:
                detail = r.text
            msg = explain_rejection(self.url, detail) or tr("ComfyUI rejected the workflow: {dumps}", dumps=json.dumps(detail, ensure_ascii=False)[:2000])
            record(self.url, graph, prompt_id=None, meta=self.meta, error=msg)
            raise ComfyError(msg)
        pid = r.json()["prompt_id"]
        notify("opened", self.url, pid, slow_to_interrupt(graph))
        record(self.url, graph, prompt_id=pid, meta=self.meta)
        return pid

    def wait(self, prompt_id: str, on_progress: ProgressFn | None = None, idle_timeout: float | None = None,
             max_wait: float | None = None, slow_interrupt: bool = False) -> dict[str, Any]:
        """Waits for the prompt and returns its history entry. If the wait ends early (cancelled, timeout, Ctrl+C...),
        the prompt is taken out of ComfyUI.

        `idle_timeout`: seconds running without any sign of progress; waiting behind other prompts does not count.
        `max_wait`: hard limit on the total. Defaults: FORGE_COMFY_IDLE_TIMEOUT (1800) and FORGE_COMFY_MAX_WAIT (21600)."""
        idle = _seconds("FORGE_COMFY_IDLE_TIMEOUT", 1800) if idle_timeout is None else idle_timeout
        limit = _seconds("FORGE_COMFY_MAX_WAIT", 6 * 3600) if max_wait is None else max_wait
        outcome: str | None = "finished"
        try:
            return self._follow(prompt_id, on_progress, idle, limit)
        except BaseException as e:
            try:
                outcome = cancel_prompt(self.url, prompt_id)
            except (httpx.HTTPError, ValueError):
                outcome = None    # still there: the server takes over when this process ends
            if isinstance(e, ComfyError) and self.cancel_event.is_set():
                raise ComfyError(cancelled_message(outcome, slow_interrupt)) from None
            raise
        finally:
            if outcome is not None:
                notify("closed", self.url, prompt_id, outcome)

    def _follow(self, prompt_id: str, on_progress: ProgressFn | None, idle: float, limit: float) -> dict[str, Any]:
        """The websocket gives the progress; the history (polled) decides when the prompt is over."""
        start = active = time.monotonic()
        next_poll = next_queue = next_ws = 0.0
        down_since: float | None = None
        absent = 0
        place: Any = None
        ws: Any = None
        try:
            while True:
                if self.cancel_event.is_set():
                    raise ComfyError(tr("cancelled"))
                now = time.monotonic()
                if now - start > limit:
                    raise ComfyError(tr("gave up on ComfyUI after {minutes} min (limit: FORGE_COMFY_MAX_WAIT)",
                                        minutes=round((now - start) / 60)))
                if now - active > idle:
                    raise ComfyError(tr("ComfyUI made no progress for {minutes} min (limit: FORGE_COMFY_IDLE_TIMEOUT)",
                                        minutes=round((now - active) / 60)))
                if ws is None and now >= next_ws:
                    ws, next_ws = self._connect_ws(), now + 15
                if now >= next_poll:
                    next_poll = now + 1
                    try:
                        entry = self._history(prompt_id, allow_missing=True)
                        if entry:
                            return entry
                        if now >= next_queue:
                            next_queue = now + 3
                            seen = self._queue_place(prompt_id)
                            absent = absent + 1 if seen is None else 0
                            if absent >= 3:   # several looks: it may be moving from the queue to the history
                                raise ComfyError(tr("the prompt is no longer in ComfyUI (restarted or queue cleared)"))
                            if seen != place or (seen or 0) > 0:   # waiting for others is not being stuck
                                place, active = seen, now
                        down_since = None
                    except httpx.TimeoutException:    # heavy nodes keep ComfyUI from answering
                        down_since = None
                    except httpx.TransportError:
                        down_since = down_since or now
                        if now - down_since > DOWN_LIMIT:
                            raise ComfyError(tr("ComfyUI at {url} went down during the job", url=self.url)) from None
                if ws is None:
                    self.cancel_event.wait(0.5)
                    continue
                try:
                    msg = ws.recv(timeout=1.0)
                except TimeoutError:
                    continue
                except Exception:   # noqa: BLE001 - connection lost: polling goes on and it reconnects
                    self._close_ws(ws)
                    ws = None
                    continue
                if isinstance(msg, bytes):  # binary previews
                    continue
                m = json.loads(msg)
                data = m.get("data") or {}
                t = m.get("type")
                if data.get("prompt_id") != prompt_id and not (t == "progress" and data.get("prompt_id") is None):
                    continue
                active = time.monotonic()
                if t == "progress" and on_progress and data.get("max"):
                    on_progress(data["value"] / data["max"], tr("node {node}", node=data.get('node')))
                elif t == "execution_success" or (t == "executing" and data.get("node") is None):
                    next_poll = 0.0
                elif t == "execution_error":
                    raise ComfyError(tr("error in node {node_type}: {exception_message}", node_type=data.get('node_type'), exception_message=data.get('exception_message')))
                elif t == "execution_interrupted":
                    raise ComfyError(tr("execution interrupted"))
        finally:
            if ws is not None:
                self._close_ws(ws)

    def _connect_ws(self) -> Any:
        from websockets.sync.client import connect

        u = urlparse(self.url)
        ws_url = f"{'wss' if u.scheme == 'https' else 'ws'}://{u.netloc}/ws?clientId={self.client_id}"
        try:
            # no keepalive: heavy nodes (TRELLIS) hold the GIL for minutes and the ping would drop the connection
            return connect(ws_url, open_timeout=5, close_timeout=1, max_size=None, ping_interval=None).__enter__()
        except Exception:  # noqa: BLE001 - without it there is no progress, only the final result
            return None

    @staticmethod
    def _close_ws(ws: Any) -> None:
        try:
            ws.close()
        except Exception:  # noqa: BLE001
            pass

    def _queue_place(self, prompt_id: str) -> int | None:
        """0 = running, n = n-th in line, None = not in the queue."""
        q = self._json(self.http.get("/queue", timeout=POLL_TIMEOUT))
        if any(e[1] == prompt_id for e in q.get("queue_running", [])):
            return 0
        pending = [e[1] for e in sorted(q.get("queue_pending", []), key=lambda e: e[0])]
        return pending.index(prompt_id) + 1 if prompt_id in pending else None

    def _history(self, prompt_id: str, allow_missing: bool = False) -> dict[str, Any]:
        h = self._json(self.http.get(f"/history/{prompt_id}", timeout=POLL_TIMEOUT))
        entry = h.get(prompt_id)
        if not entry:
            if allow_missing:
                return {}
            raise ComfyError(tr("prompt {prompt_id} has no history", prompt_id=prompt_id))
        status = entry.get("status", {})
        if status.get("status_str") == "error":
            if any(m[0] == "execution_interrupted" for m in status.get("messages", [])):
                raise ComfyError(tr("execution interrupted"))
            msgs = [m for m in status.get("messages", []) if m[0] == "execution_error"]
            detail = msgs[0][1].get("exception_message") if msgs else tr("unknown error")
            raise ComfyError(tr("workflow failed: {detail}", detail=detail))
        if not status.get("completed", True) and allow_missing:
            return {}
        return entry

    def run_workflow(self, graph: dict[str, Any], uploads: dict[str, str | Path] | None = None,
                     values: dict[str, Any] | None = None, out_dir: str | Path | None = None,
                     on_progress: ProgressFn | None = None, output_nodes: list[str] | None = None,
                     prefix: str = "out") -> list[ComfyOutput]:
        """Fills in, submits, waits and downloads the workflow's outputs (images/files)."""
        vals = dict(values or {})
        for key, p in (uploads or {}).items():
            vals[key] = self.upload_image(p)
        g = fill(graph, vals)
        if self.graph_filter is not None:
            g = self.graph_filter(g)
        if self.cancel_event.is_set():
            raise ComfyError(tr("cancelled"))
        pid = self.queue(g)
        entry = self.wait(pid, on_progress, slow_interrupt=slow_to_interrupt(g))
        outs: list[ComfyOutput] = []
        for nid, node_out in entry.get("outputs", {}).items():
            if output_nodes and nid not in output_nodes:
                continue
            for key in ("images", "gifs", "files", "3d", "meshes", "audio"):
                for item in node_out.get(key, []) or []:
                    if not isinstance(item, dict) or "filename" not in item:
                        continue
                    if item.get("type") == "temp" and key == "images" and not output_nodes:
                        continue  # previews
                    outs.append(ComfyOutput(nid, item["filename"], item.get("subfolder", ""), item.get("type", "output")))
        if out_dir is not None:
            out_dir = Path(out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            for i, o in enumerate(outs):
                o.data = self.download(o.filename, o.subfolder, o.type)
                suffix = Path(o.filename).suffix or ".png"
                o.path = out_dir / (f"{prefix}{suffix}" if len(outs) == 1 else f"{prefix}_{i + 1:02d}{suffix}")
                o.path.write_bytes(o.data)
        return outs

    @staticmethod
    def _json(r: httpx.Response) -> Any:
        if r.status_code != 200:
            raise ComfyError(f"HTTP {r.status_code}: {r.text[:500]}")
        return r.json()

    def close(self) -> None:
        self.http.close()
