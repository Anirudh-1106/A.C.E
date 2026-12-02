from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from app.brain.providers.base import ChatMessage, ProviderHealth
from app.core.config import Settings
from app.main import build_services, create_app

TOKEN = "test-token-0123456789abcdef"
VOICES_DIR = Path(__file__).resolve().parents[2] / "data" / "voices"


class FakeProvider:
    """Deterministic test double for the LLM provider. Used only in tests."""

    name = "fake"

    def __init__(self, chunks: list[str] | None = None, error: Exception | None = None):
        self.model = "fake-1"
        self.chunks = chunks or ["Hello", ", ", "I am ", "ACE."]
        self.error = error
        self.calls: list[list[ChatMessage]] = []

    async def stream_chat(self, messages, *, temperature=None) -> AsyncIterator[str]:
        self.calls.append(list(messages))
        for c in self.chunks:
            yield c
        if self.error:
            raise self.error

    async def health(self) -> ProviderHealth:
        return ProviderHealth(self.name, self.model, True, "ready")

    async def aclose(self) -> None:
        pass


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        api_token=SecretStr(TOKEN),
        frontend_dist=tmp_path / "no-ui",
        tts_voices_dir=VOICES_DIR,
        _env_file=None,  # don't read the developer's .env in tests
    )


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
async def services(settings: Settings, fake: FakeProvider):
    settings.ensure_dirs()
    svc = build_services(settings)
    svc.providers.register(fake)  # type: ignore[arg-type]
    svc.providers.active_name = "fake"
    await svc.db.init()
    yield svc
    await svc.providers.aclose()
    await svc.db.close()


@pytest.fixture
async def client(settings: Settings, services) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings, services)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"}
    ) as c:
        yield c
