"""Local session authentication, implemented as pure ASGI middleware.

Defences:
* A bearer token is required on every request, compared in constant time.
* The Host header must be a loopback name, which mitigates DNS rebinding.
* Any request carrying an ``Origin`` header is rejected. Legitimate traffic
  comes only from the Electron main process, and Node's fetch sends no Origin.
  This blocks browser pages on the same machine from reaching the API.
"""

from __future__ import annotations

import hmac
import json
from typing import Any, Awaitable, Callable

Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]


def _hostname(host: str) -> str:
    if host.startswith("["):  # IPv6 literal, e.g. [::1]:8000
        return host.split("]", 1)[0] + "]"
    return host.rsplit(":", 1)[0]


class LocalAuthMiddleware:
    def __init__(self, app: Any, *, token: str, allowed_hosts: tuple[str, ...]) -> None:
        self.app = app
        self._token = token.encode()
        self._allowed_hosts = allowed_hosts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers", [])}

        if "origin" in headers:
            await _reject(send, 403, "origin_rejected", "Cross-origin requests are not permitted")
            return
        if _hostname(headers.get("host", "")) not in self._allowed_hosts:
            await _reject(send, 403, "host_rejected", "Host header not permitted")
            return
        scheme, _, supplied = headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(supplied.encode(), self._token):
            await _reject(send, 401, "unauthorized", "Missing or invalid session token")
            return
        await self.app(scope, receive, send)


async def _reject(send: Send, status: int, code: str, message: str) -> None:
    body = json.dumps({"error": {"code": code, "message": message, "details": None}}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})
