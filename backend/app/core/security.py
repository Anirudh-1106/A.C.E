"""Request authentication for the local API (pure ASGI middleware).

* Every ``/api`` request needs ``Authorization: Bearer <token>``.
* The token is random per launch and compared in constant time.
* The ``Host`` header must be a loopback name, which blocks DNS-rebinding attacks
  from web pages in other browsers.

Pure ASGI (instead of ``BaseHTTPMiddleware``) keeps streaming responses and client
disconnect detection intact, and cancellation depends on that.
"""

from __future__ import annotations

import hmac
import json
from collections.abc import Callable

from starlette.types import ASGIApp, Message, Receive, Scope, Send

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
PUBLIC_PATHS = {"/api/health"}  # liveness probe only, reveals nothing sensitive
WS_TICKET_PATHS = {"/api/ws"}

_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
    "font-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


def host_allowed(host_header: str | None) -> bool:
    if not host_header:
        return False
    if host_header.startswith("["):
        host = host_header.split("]")[0] + "]"
    else:
        host = host_header.rsplit(":", 1)[0]
    return host.lower() in ALLOWED_HOSTS


def token_matches(supplied: str, expected_token: str) -> bool:
    return hmac.compare_digest(supplied.encode(), ("Bearer " + expected_token).encode())


async def _reject(send: Send, status: int, code: str, message: str) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})


class SecurityMiddleware:
    def __init__(self, app: ASGIApp, token_getter: Callable[[], str]):
        self.app = app
        self._token_getter = token_getter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        path: str = scope.get("path", "")
        is_ws = scope["type"] == "websocket"

        if not host_allowed(headers.get("host")):
            if is_ws:
                await send({"type": "websocket.close", "code": 4403})
            else:
                await _reject(send, 403, "forbidden_host", "Invalid Host header")
            return

        # The event socket authenticates with a single-use ticket (see security/tickets.py).
        ticket_auth = is_ws and path in WS_TICKET_PATHS
        if path.startswith("/api") and path not in PUBLIC_PATHS and not ticket_auth:
            if not token_matches(headers.get("authorization", ""), self._token_getter()):
                if is_ws:
                    await send({"type": "websocket.close", "code": 4401})
                else:
                    await _reject(send, 401, "unauthorized", "Missing or invalid token")
                return

        is_api = path.startswith("/api")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                hdrs = list(message.get("headers", []))
                present = {k.lower() for k, _ in hdrs}
                extra = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                ]
                if not is_api:
                    extra.append((b"content-security-policy", _CSP.encode()))
                hdrs.extend((k, v) for k, v in extra if k not in present)
                message = {**message, "headers": hdrs}
            await send(message)

        await self.app(scope, receive, send_with_headers)
