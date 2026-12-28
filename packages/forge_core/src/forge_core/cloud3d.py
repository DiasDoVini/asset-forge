"""Clients of the paid 3D services the user can plug in with their own API key: Meshy (API v2) and Tripo (API v3).

- The key lives in `settings.json` on this machine (section `cloud3d`) or in MESHY_API_KEY / TRIPO_API_KEY. It is only
  sent to the provider's own API: never to download links, logs, asset files or the browser.
- Creating a task costs the user's credits, so a create that timed out is never repeated: it may have been accepted.
  Reads are repeated freely.
- Every task has an id. The pipelines log it and accept it back, so a paid result can be fetched again without paying.
"""
from __future__ import annotations

import base64
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, ClassVar
from urllib.parse import urlsplit

import httpx

from . import user_settings
from .i18n import tr

SECTION = "cloud3d"
POLL_SECONDS = 5.0
MAX_WAIT_SECONDS = 2 * 3600
READ_RETRIES = 5
MAX_DOWNLOAD = 1024 ** 3


class CloudError(RuntimeError):
    """The provider refused or failed. The message is ready to show to the user."""


@dataclass
class CloudTask:
    id: str
    status: str                      # pending | running | done | failed | cancelled
    progress: float = 0.0            # 0..1
    output: dict[str, Any] | None = None
    credits: float | None = None
    error: str | None = None

    @property
    def finished(self) -> bool:
        return self.status in ("done", "failed", "cancelled")


def _int_header(r: httpx.Response, name: str, default: float) -> float:
    try:
        return max(0.0, min(float(r.headers.get(name, default)), 60.0))
    except ValueError:
        return default


class CloudClient:
    id: ClassVar[str]
    title: ClassVar[str]
    base: ClassVar[str]
    env: ClassVar[str]
    key_url: ClassVar[str]
    key_prefix: ClassVar[str]

    def __init__(self, key: str | None = None, transport: httpx.BaseTransport | None = None):
        self._key = key or saved_key(self.id)
        if not self._key:
            raise CloudError(tr("no {service} API key: paste yours in Options › Cloud 3D", service=self.title))
        self._transport = transport or _transport

    # ---- HTTP -----------------------------------------------------------
    def _send(self, method: str, url: str, timeout: float, **kw: Any) -> httpx.Response:
        with httpx.Client(transport=self._transport, timeout=timeout) as c:
            return c.request(method, url, headers={"Authorization": f"Bearer {self._key}"}, **kw)

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        for attempt in range(READ_RETRIES):
            last = attempt == READ_RETRIES - 1
            try:
                r = self._send("GET", self.base + path, 30, params=params)
            except httpx.TransportError as e:
                if last:
                    raise CloudError(tr("no connection to {service}: {error}", service=self.title, error=type(e).__name__)) from None
                time.sleep(2 ** attempt)
                continue
            if (r.status_code == 429 or r.status_code >= 500) and not last:
                time.sleep(_int_header(r, "Retry-After", 2 ** attempt))
                continue
            return self._body(r)

    def _post(self, path: str, body: dict[str, Any] | None = None, timeout: float = 120, **kw: Any) -> Any:
        """One attempt. Only a 429 with Retry-After is tried again: there the provider says it did nothing."""
        for attempt in range(3):
            try:
                r = self._send("POST", self.base + path, timeout, **({"json": body} if body is not None else {}), **kw)
            except httpx.ConnectError:
                raise CloudError(tr("no connection to {service}: {error}", service=self.title, error="ConnectError")) from None
            except httpx.TransportError:
                raise CloudError(tr("{service} did not answer in time. The request may have been accepted and charged: look at your tasks "
                                    "on their site before trying again.", service=self.title)) from None
            if r.status_code == 429 and "Retry-After" in r.headers and attempt < 2:
                time.sleep(_int_header(r, "Retry-After", 5))
                continue
            return self._body(r)

    def _body(self, r: httpx.Response) -> Any:
        try:
            data = r.json() if r.content else {}
        except ValueError:
            data = {}
        if r.status_code >= 400 or self._is_error(data):
            raise self._error(r.status_code, data if isinstance(data, dict) else {})
        return data

    def _is_error(self, data: Any) -> bool:
        return False

    def _error(self, status: int, data: dict[str, Any]) -> CloudError:
        code, detail = data.get("code"), str(data.get("message") or data.get("error") or f"HTTP {status}")[:300]
        if status == 401:
            return CloudError(tr("{service} rejected the API key", service=self.title))
        if self._no_credits(status, code):
            return CloudError(tr("not enough {service} credits: {detail}", service=self.title, detail=detail))
        if code == "plan_upgrade_required":
            return CloudError(tr("your {service} plan does not include the API: {detail}", service=self.title, detail=detail))
        if status == 429:
            return CloudError(tr("{service} is limiting requests or has too many tasks running: {detail}", service=self.title, detail=detail))
        return CloudError(f"{self.title}: {detail}" + (f" ({code})" if code else ""))

    def _no_credits(self, status: int, code: Any) -> bool:
        raise NotImplementedError

    # ---- to be written by each provider ----------------------------------
    def create(self, path: str, body: dict[str, Any]) -> str:
        raise NotImplementedError

    def task(self, task_id: str) -> CloudTask:
        raise NotImplementedError

    def cancel(self, task_id: str) -> bool:
        """True when the provider dropped the task and gave the credits back."""
        return False

    def account(self) -> dict[str, Any]:
        """{"balance": credits, "plan": str | None}. Free; also proves the key works."""
        raise NotImplementedError

    def image(self, path: Path) -> str:
        """A local image in the form the API takes in its image fields."""
        raise NotImplementedError

    def model(self, path: Path) -> str:
        """A local GLB in the form the API takes in its model fields."""
        raise NotImplementedError

    # ---- shared -----------------------------------------------------------
    def wait(self, task_id: str, on_progress: Callable[[float], None] = lambda v: None,
             check: Callable[[], None] = lambda: None) -> CloudTask:
        """Follow a task to its end. ``check`` raises to stop waiting (job cancelled)."""
        end = time.monotonic() + MAX_WAIT_SECONDS
        while True:
            check()
            t = self.task(task_id)
            if t.status == "done":
                return t
            if t.finished:
                raise CloudError(tr("{service} task {status}: {detail}", service=self.title, status=tr(t.status), detail=t.error or task_id))
            on_progress(t.progress)
            if time.monotonic() > end:
                raise CloudError(tr("{service} is taking too long. The task {task} may still finish: fetch it later by its id.",
                                    service=self.title, task=task_id))
            stop = time.monotonic() + POLL_SECONDS
            while time.monotonic() < stop:
                check()
                time.sleep(min(0.25, POLL_SECONDS))

    def download(self, url: str, dest: Path) -> Path:
        """Result files are on signed links of a storage host: fetched without the key."""
        if urlsplit(url).scheme != "https":
            raise CloudError(tr("{service} returned an invalid download link", service=self.title))
        for attempt in range(3):
            try:
                size = 0
                with httpx.Client(transport=self._transport, timeout=120, follow_redirects=True) as c, c.stream("GET", url) as r:
                    r.raise_for_status()
                    with open(dest, "wb") as f:
                        for chunk in r.iter_bytes():
                            size += len(chunk)
                            if size > MAX_DOWNLOAD:
                                raise CloudError(tr("the file {service} returned is too large", service=self.title))
                            f.write(chunk)
                return dest
            except httpx.HTTPError as e:
                if attempt == 2:
                    dest.unlink(missing_ok=True)
                    status = getattr(getattr(e, "response", None), "status_code", type(e).__name__)
                    raise CloudError(tr("could not download the result from {service} ({error})", service=self.title, error=status)) from None
                time.sleep(2 ** attempt)
        return dest


class Meshy(CloudClient):
    id, title = "meshy", "Meshy"
    base = "https://api.meshy.ai/openapi/v2"
    env = "MESHY_API_KEY"
    key_url = "https://docs.meshy.ai/api/authentication"
    key_prefix = "msy_"
    _STATUS = {"PENDING": "pending", "IN_PROGRESS": "running", "SUCCEEDED": "done", "FAILED": "failed", "CANCELED": "cancelled"}

    def _no_credits(self, status, code):
        return code in ("insufficient_credits", "credit_limit_reached")

    def create(self, path, body):
        return str(self._post(path, body)["id"])

    def task(self, task_id):
        d = self._get(f"/tasks/{task_id}")
        err = d.get("task_error") or {}
        return CloudTask(task_id, self._STATUS.get(d.get("status"), "running"), float(d.get("progress") or 0) / 100,
                         d.get("output") or {}, d.get("consumed_credits"), err.get("message") or None)

    def cancel(self, task_id):
        try:
            return self._send("DELETE", f"{self.base}/tasks/{task_id}", 30).status_code < 300   # 409: already running
        except httpx.TransportError:
            return False

    def account(self):
        balance = self._get("/balance").get("balance")
        plan = None
        try:   # restricted keys may not read it
            r = self._send("GET", "https://api.meshy.ai/openapi/oauth/userinfo", 15)
            plan = r.json().get("plan") if r.status_code == 200 else None
        except (httpx.TransportError, ValueError):
            pass
        return {"balance": balance, "plan": plan}

    def image(self, path):
        mime = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()

    def model(self, path):
        if path.stat().st_size > 100 * 1024 ** 2:
            raise CloudError(tr("the model is over {limit} MB, the most {service} takes: simplify it first", limit=100, service=self.title))
        return "data:model/gltf-binary;base64," + base64.b64encode(path.read_bytes()).decode()

    def animations(self, search: str = "", ids: list[int] | None = None) -> list[dict[str, Any]]:
        """The preset animations of the service (free)."""
        q = {k: v for k, v in {"search": search, "action_ids": ",".join(map(str, ids or []))}.items() if v}
        return self._get("/animations/library", q) or []


class Tripo(CloudClient):
    id, title = "tripo", "Tripo"
    base = "https://openapi.tripo3d.ai/v3"
    env = "TRIPO_API_KEY"
    key_url = "https://developers.tripo3d.ai/en/keys"
    key_prefix = "tsk_"
    _STATUS = {"queued": "pending", "running": "running", "success": "done", "failed": "failed", "cancelled": "cancelled",
               "banned": "failed", "expired": "failed"}

    def _is_error(self, data):
        return isinstance(data, dict) and data.get("code") not in (0, None)

    def _no_credits(self, status, code):
        return code == 2010

    def create(self, path, body):
        return str(self._post(path, body)["data"]["task_id"])

    def task(self, task_id):
        d = self._get(f"/tasks/{task_id}")["data"]
        status = self._STATUS.get(d.get("status"), "running")
        out = d.get("output") or {}
        error = d.get("error_message") or None
        if status == "done" and d.get("files_expired"):
            status, error = "failed", tr("the files of this task have expired")
        return CloudTask(task_id, status, float(d.get("progress") or 0) / 100, out, d.get("credits_consumed"), error)

    def account(self):
        return {"balance": self._get("/account/balance")["data"].get("balance"), "plan": None}

    def _upload(self, path: Path, mime: str, limit_mb: int) -> str:
        if path.stat().st_size > limit_mb * 1024 ** 2:
            raise CloudError(tr("the model is over {limit} MB, the most {service} takes: simplify it first", limit=limit_mb, service=self.title))
        # a neutral file name: the asset's own name is nobody else's business
        return self._post("/files", timeout=600, files={"file": (f"input{path.suffix.lower()}", path.read_bytes(), mime)})["data"]["file_token"]

    def image(self, path):
        return self._upload(path, "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png", 20)

    def model(self, path):
        return self._upload(path, "model/gltf-binary", 150)


PROVIDERS: dict[str, type[CloudClient]] = {"meshy": Meshy, "tripo": Tripo}
_transport: httpx.BaseTransport | None = None      # tests replace the network here


def saved_key(provider: str) -> str | None:
    return os.environ.get(PROVIDERS[provider].env) or user_settings.get(SECTION, f"{provider}_key") or None


def client(provider: str, key: str | None = None) -> CloudClient:
    return PROVIDERS[provider](key)


def describe(provider: str) -> dict[str, Any]:
    """What the Options screen shows. Says whether there is a key, never what it is."""
    cls = PROVIDERS[provider]
    out: dict[str, Any] = {"id": provider, "title": cls.title, "key_url": cls.key_url, "key_prefix": cls.key_prefix, "env": cls.env,
                           "key_saved": bool(user_settings.get(SECTION, f"{provider}_key")), "from_env": bool(os.environ.get(cls.env)),
                           "available": bool(saved_key(provider)), "balance": None, "plan": None, "error": None}
    if out["available"]:
        try:
            out.update(client(provider).account())
        except CloudError as e:
            out["error"] = str(e)
    return out
