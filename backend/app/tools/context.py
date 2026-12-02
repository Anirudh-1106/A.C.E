"""Execution context handed to tools: services plus per-run state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings

if TYPE_CHECKING:
    from app.memory.service import MemoryService


@dataclass
class ToolContext:
    settings: Settings
    sessionmaker: async_sessionmaker
    memory: MemoryService
    conversation_id: int | None = None
    # Set once untrusted content has entered this run. From then on, every action
    # above read-only needs explicit approval (prompt-injection defence).
    tainted: bool = False
