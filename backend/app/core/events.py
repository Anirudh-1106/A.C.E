"""In-process async event bus. Services publish, and WebSocket clients subscribe.

Events are small JSON-serialisable dicts: ``{"type": "...", **data}``.
Slow subscribers never block publishers: each has a bounded queue, and the
oldest event is dropped when the queue is full.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.core.logging import get_logger

log = get_logger("events")


class EventBus:
    def __init__(self, queue_size: int = 200):
        self._subs: set[asyncio.Queue[dict[str, Any]]] = set()
        self._queue_size = queue_size

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(self._queue_size)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subs.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)

    def publish(self, type_: str, **data: Any) -> None:
        event = {"type": type_, "ts": datetime.now(UTC).isoformat(timespec="milliseconds"), **data}
        for q in list(self._subs):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(event)
