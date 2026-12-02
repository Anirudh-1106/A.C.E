"""Service container and FastAPI dependency helpers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.brain.orchestrator import Orchestrator
from app.brain.providers.registry import ProviderRegistry
from app.core.config import Settings
from app.core.events import EventBus
from app.memory.database import Database
from app.memory.embeddings import Embedder
from app.memory.service import MemoryService
from app.security.approvals import ApprovalBroker
from app.security.permissions import PermissionManager
from app.security.tickets import TicketStore
from app.system.browser import BrowserController
from app.system.desktop import AppIndex
from app.system.files import FileService
from app.system.web import WebClient
from app.tools.registry import ToolRegistry
from app.voice.stt import SpeechToText
from app.voice.tts import TextToSpeech
from app.voice.wake import WakeWordDetector


@dataclass
class Services:
    settings: Settings
    db: Database
    events: EventBus
    providers: ProviderRegistry
    memory: MemoryService
    embedder: Embedder | None
    tools: ToolRegistry
    permissions: PermissionManager
    approvals: ApprovalBroker
    orchestrator: Orchestrator
    stt: SpeechToText
    tts: TextToSpeech
    wake: WakeWordDetector
    files: FileService
    web: WebClient
    browser: BrowserController
    apps: AppIndex
    tickets: TicketStore = field(default_factory=TicketStore)


def services(request: Request) -> Services:
    return request.app.state.services


async def db_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.services.db.sessionmaker() as s:
        yield s
