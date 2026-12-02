"""Append-only audit log of consequential actions.

The audit log records *what* happened (actor, action, target, risk, outcome).
It never records message content or secrets.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.memory.models import AuditEntry

log = get_logger("audit")

Actor = Literal["user", "ace", "system"]
Outcome = Literal["success", "failure", "denied"]


async def record(
    session: AsyncSession,
    *,
    actor: Actor,
    action: str,
    outcome: Outcome,
    target: str | None = None,
    risk: int = 1,
    detail: str | None = None,
) -> None:
    entry = AuditEntry(actor=actor, action=action, target=target, risk=risk, outcome=outcome, detail=detail)
    session.add(entry)
    await session.commit()
    log.info("audit %s %s -> %s", actor, action, outcome, extra={"ctx": {"target": target, "risk": risk}})


async def recent(session: AsyncSession, limit: int = 100) -> list[AuditEntry]:
    res = await session.execute(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(limit))
    return list(res.scalars())
