"""Execution context handed to tools: services plus per-run state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings

if TYPE_CHECKING:
    from app.memory.service import MemoryService
    from app.system.browser import BrowserController
    from app.system.desktop import AppIndex
    from app.system.files import FileService
    from app.system.web import WebClient


@dataclass
class ToolContext:
    settings: Settings
    sessionmaker: async_sessionmaker
    memory: MemoryService
    files: FileService | None = None
    web: WebClient | None = None
    browser: BrowserController | None = None
    apps: AppIndex | None = None
    conversation_id: int | None = None
    # Set once untrusted content has entered this run. From then on, every action
    # above read-only needs explicit approval (prompt-injection defence).
    tainted: bool = False
