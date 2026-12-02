"""Single-use, short-lived tickets for WebSocket authentication.

Browsers cannot set an Authorization header on a WebSocket. Instead of putting
the long-lived API token in a URL (where it could end up in logs or history), an
authenticated client first fetches a ticket over HTTP and presents it once.
"""

from __future__ import annotations

import secrets
import time


class TicketStore:
    def __init__(self, ttl_s: float = 30.0):
        self.ttl_s = ttl_s
        self._tickets: dict[str, float] = {}

    def issue(self) -> str:
        self._purge()
        t = secrets.token_urlsafe(24)
        self._tickets[t] = time.monotonic() + self.ttl_s
        return t

    def redeem(self, ticket: str | None) -> bool:
        self._purge()
        if not ticket:
            return False
        return self._tickets.pop(ticket, None) is not None  # single use

    def _purge(self) -> None:
        now = time.monotonic()
        for k in [k for k, exp in self._tickets.items() if exp < now]:
            del self._tickets[k]
