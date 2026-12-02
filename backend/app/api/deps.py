"""Service container and FastAPI dependency helpers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.brain.orchestrator import Orchestrator
from app.brain.providers.registry import ProviderRegistry
from app.core.config import Settings
from app.memory.database import Database
from app.voice.stt import SpeechToText
from app.voice.tts import TextToSpeech


@dataclass
class Services:
    settings: Settings
    db: Database
    providers: ProviderRegistry
    orchestrator: Orchestrator
    stt: SpeechToText
    tts: TextToSpeech


def services(request: Request) -> Services:
    return request.app.state.services


async def db_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.services.db.sessionmaker() as s:
        yield s
