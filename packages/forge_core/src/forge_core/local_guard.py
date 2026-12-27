"""Keeps other websites from driving the local API through the user's browser.

The API has no login, so any page open in the browser could try to use it:
- DNS rebinding: a domain that resolves to 127.0.0.1 makes the page "same origin" as the API. The Host header still has the
  domain's name, so only known names (and IP addresses, when listening on every interface) are accepted.
- CSRF: a page can send POSTs and open websockets to localhost. The browser says where they come from (Origin,
  Sec-Fetch-Site), so requests that change something and websockets must come from this same address.
Programs (CLI, MCP, curl) send neither header and keep working.
"""
from __future__ import annotations

import ipaddress
import json
import os
import platform
from typing import Any
from urllib.parse import urlsplit

from .i18n import tr

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
WILDCARD = {"0.0.0.0", "::", ""}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
ENV = "FORGE_ALLOWED_HOSTS"


def _hostname(netloc: str) -> str:
    """"[::1]:8765" -> "::1"; "Example.com:80" -> "example.com"; "" if malformed."""
    if set(netloc) & set("@/\\?#"):
        return ""
    try:
        return (urlsplit(f"//{netloc}").hostname or "").rstrip(".").lower()
    except ValueError:
        return ""


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


class LocalGuard:
    """ASGI middleware. `bind_host` is the address the server listens on; `origins`, other origins allowed (dev server)."""

    def __init__(self, app: Any, bind_host: str, origins: tuple[str, ...] = ()):
        self.app = app
        self.extra = {h for h in (_hostname(x.strip()) for x in os.environ.get(ENV, "").split(",")) if h}
        self.any_ip = bind_host in WILDCARD
        self.hosts = LOOPBACK | self.extra
        if self.any_ip:    # reachable from the network: its addresses and the computer's own name
            name = platform.node().lower()
            self.hosts |= {name, f"{name}.local"} - {"", ".local"}
        else:
            self.hosts |= {bind_host.strip("[]").lower()}
        self.origins = set(origins)

    def host_ok(self, netloc: str) -> bool:
        host = _hostname(netloc)
        return host in self.hosts or (self.any_ip and _is_ip(host))

    def origin_ok(self, origin: str, netloc: str) -> bool:
        if origin in self.origins:
            return True
        try:
            o = urlsplit(origin)
            default = {"http": 80, "https": 443}[o.scheme]
            same = (o.hostname or "", o.port or default) == (_hostname(netloc), urlsplit(f"//{netloc}").port or default)
        except (KeyError, ValueError):    # "null" and other schemes
            return False
        return same or (o.hostname or "") in self.extra    # behind a proxy that changes the Host

    def refusal(self, scope: dict[str, Any]) -> str | None:
        headers = {k.lower(): v.decode("latin-1") for k, v in scope["headers"]}
        netloc = headers.get(b"host", "")
        if not self.host_ok(netloc):
            return tr("Host not allowed: {host}. If this address is yours, add it to {env}.", host=netloc or "-", env=ENV)
        if scope["type"] == "http" and scope["method"] in SAFE_METHODS:
            return None
        origin = headers.get(b"origin")
        if origin is not None:
            allowed = self.origin_ok(origin, netloc)
        else:
            allowed = headers.get(b"sec-fetch-site") not in ("cross-site", "same-site")
        return None if allowed else tr("Request from another site refused: {origin}", origin=origin or "?")

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        why = self.refusal(scope) if scope["type"] in ("http", "websocket") else None
        if why is None:
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008, "reason": ""})
        else:
            body = json.dumps({"detail": why}, ensure_ascii=False).encode()
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
