"""Approval broker: pauses an agent run until the user approves or denies an action.

Requests are published on the event bus, and the decision arrives through
POST /api/actions/{id}. Missing decisions time out as *denied*, and an emergency
stop denies everything pending. Deny is always the default."""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.core.events import EventBus


@dataclass
class PendingAction:
    id: str
    tool: str
    risk: int
    summary: str
    args: dict[str, Any]
    reason: str
    conversation_id: int | None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))
    future: asyncio.Future[bool] = field(default_factory=lambda: asyncio.get_running_loop().create_future(), repr=False)

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool": self.tool,
            "risk": self.risk,
            "summary": self.summary,
            "args": self.args,
            "reason": self.reason,
            "conversation_id": self.conversation_id,
            "created_at": self.created_at,
        }


@dataclass
class ApprovalOutcome:
    approved: bool
    reason: str  # approved | denied | timeout | emergency_stop | cancelled


class ApprovalBroker:
    def __init__(self, events: EventBus, timeout_s: float = 120.0):
        self.events = events
        self.timeout_s = timeout_s
        self._pending: dict[str, PendingAction] = {}

    def pending(self) -> list[dict[str, Any]]:
        return [p.public() for p in self._pending.values()]

    def create(self, **kw: Any) -> PendingAction:
        action = PendingAction(id=secrets.token_urlsafe(9), **kw)
        self._pending[action.id] = action
        self.events.publish("action.pending", action=action.public())
        return action

    async def wait(self, action: PendingAction) -> ApprovalOutcome:
        try:
            approved = await asyncio.wait_for(asyncio.shield(action.future), self.timeout_s)
            outcome = ApprovalOutcome(approved, "approved" if approved else "denied")
        except TimeoutError:
            outcome = ApprovalOutcome(False, "timeout")
        except asyncio.CancelledError:
            self._finish(action, ApprovalOutcome(False, "cancelled"))
            raise
        if action.future.done() and getattr(action, "_stop", False):
            outcome = ApprovalOutcome(False, "emergency_stop")
        self._finish(action, outcome)
        return outcome

    def _finish(self, action: PendingAction, outcome: ApprovalOutcome) -> None:
        if self._pending.pop(action.id, None) is not None:
            self.events.publish("action.resolved", id=action.id, approved=outcome.approved, reason=outcome.reason)

    def decide(self, action_id: str, approved: bool) -> bool:
        action = self._pending.get(action_id)
        if action is None or action.future.done():
            return False
        action.future.set_result(approved)
        return True

    def deny_all(self, *, emergency: bool = False) -> int:
        n = 0
        for action in list(self._pending.values()):
            if not action.future.done():
                if emergency:
                    action._stop = True  # type: ignore[attr-defined]
                action.future.set_result(False)
                n += 1
        return n
