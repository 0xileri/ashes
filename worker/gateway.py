"""Minimal HTTP client for the Sprites connector gateway (stdlib only).

Calls go to https://api.sprites.dev/v1/gateway/<provider>/<connection_id>/<path>. The
gateway identifies the calling Sprite from Fly.io's request signature and attaches the
stored provider credential, so this client sends no Authorization header and never sees
a provider key. Only allowlisted (method, path) pairs can be requested; there is no
generic URL fetch. Gateway base URLs contain private connection IDs, so they are never
logged or emitted in events.
"""
from __future__ import annotations

import json
import re
import socket
import time
import urllib.error
import urllib.request
from typing import Callable, Iterable, Optional, Pattern, Tuple

GATEWAY_HOST = "https://api.sprites.dev"
GATEWAY_LIST_URL = GATEWAY_HOST + "/v1/gateway/list"
_BASE_RE = re.compile(r"^https://api\.sprites\.dev/v1/gateway/[a-z0-9_-]+/[A-Za-z0-9_-]+$")


class GatewayError(RuntimeError):
    """Infrastructure failure talking to a connector (classified INFRA_ERROR)."""

    def __init__(self, kind: str, status: Optional[int] = None, detail: str = ""):
        self.kind = kind          # rate_limited | timeout | network | http | denied | bad_response
        self.status = status
        self.detail = detail[:200]
        super().__init__(f"gateway {kind}" + (f" status={status}" if status else ""))


class RouteNotAllowed(GatewayError):
    def __init__(self, path: str):
        super().__init__("route_not_allowed", None, path[:80])


class GatewayClient:
    def __init__(self, base_url: str, allowed: Iterable[Tuple[str, Pattern]], timeout: float = 60.0,
                 max_response_bytes: int = 256 * 1024, opener: Optional[Callable] = None):
        base_url = base_url.rstrip("/")
        if not _BASE_RE.match(base_url):
            raise ValueError("gateway base URL must look like https://api.sprites.dev/v1/gateway/<provider>/<id>")
        self._base = base_url
        self._allowed = list(allowed)
        self.timeout = timeout
        self.max_response_bytes = max_response_bytes
        self._open = opener or urllib.request.urlopen

    def _check(self, method: str, path: str) -> None:
        if not path.startswith("/") or ".." in path or "//" in path or "\\" in path:
            raise RouteNotAllowed(path)
        route = path.split("?", 1)[0]
        for m, pat in self._allowed:
            if m == method and pat.fullmatch(route):
                return
        raise RouteNotAllowed(path)

    def request(self, method: str, path: str, body: Optional[dict] = None) -> Tuple[int, object]:
        self._check(method, path)
        data = None
        headers = {"Accept": "application/json", "User-Agent": "ashes-runner/1"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self._base + path, data=data, method=method, headers=headers)
        try:
            with self._open(req, timeout=self.timeout) as resp:
                raw = resp.read(self.max_response_bytes + 1)
                status = resp.status
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                raw = e.read(4096)
            except Exception:
                raw = b""
            kind = "rate_limited" if status == 429 else "denied" if status in (401, 403) else "http"
            raise GatewayError(kind, status, raw.decode("utf-8", "replace"))
        except (socket.timeout, TimeoutError):
            raise GatewayError("timeout")
        except urllib.error.URLError as e:
            if isinstance(getattr(e, "reason", None), (socket.timeout, TimeoutError)):
                raise GatewayError("timeout")
            raise GatewayError("network", None, type(e.reason).__name__ if hasattr(e, "reason") else "")
        except OSError as e:
            raise GatewayError("network", None, type(e).__name__)
        if len(raw) > self.max_response_bytes:
            raise GatewayError("bad_response", status, "response too large")
        if not raw:
            return status, None
        try:
            return status, json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise GatewayError("bad_response", status, "non-JSON response")


def with_retries(fn: Callable, attempts: int = 3, base_delay: float = 2.0,
                 on_attempt: Optional[Callable[[int], None]] = None, sleep=time.sleep):
    """Bounded retry for transient gateway failures (429, 5xx, timeout, network)."""
    last: Optional[GatewayError] = None
    for i in range(attempts):
        if on_attempt:
            on_attempt(i)
        try:
            return fn()
        except RouteNotAllowed:
            raise
        except GatewayError as e:
            last = e
            transient = e.kind in ("rate_limited", "timeout", "network") or (
                e.kind == "http" and e.status is not None and e.status >= 500)
            if not transient or i == attempts - 1:
                raise
            sleep(base_delay * (2 ** i))
    raise last  # pragma: no cover


def discover_connections(timeout: float = 20.0, opener=None) -> dict:
    """Ask the gateway which connectors this Sprite may use (only works inside a Sprite)."""
    opener = opener or urllib.request.urlopen
    req = urllib.request.Request(GATEWAY_LIST_URL, headers={"Accept": "application/json",
                                                            "User-Agent": "ashes-runner/1"})
    try:
        with opener(req, timeout=timeout) as resp:
            return json.loads(resp.read(512 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise GatewayError("denied" if e.code in (401, 403) else "http", e.code)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        raise GatewayError("network", None, type(e).__name__)
