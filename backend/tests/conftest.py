from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import numpy as np
import pytest
from pydantic import SecretStr

from app.brain.providers.base import ChatMessage, ProviderHealth, StreamItem
from app.core.config import Settings
from app.main import build_services, create_app
from app.memory.embeddings import normalise

TOKEN = "test-token-0123456789abcdef"
VOICES_DIR = Path(__file__).resolve().parents[2] / "data" / "voices"


class FakeProvider:
    """Deterministic LLM test double, used only in tests.

    ``script`` is a list of turns. Each call to stream_chat consumes one turn
    (a list of text deltas and/or ToolCalls). Without a script, it replies with ``chunks``.
    """

    name = "fake"

    def __init__(self, chunks: list[str] | None = None, error: Exception | None = None):
        self.model = "fake-1"
        self.chunks = chunks if chunks is not None else ["Hello", ", ", "I am ", "ACE."]
        self.error = error
        self.script: list[list[StreamItem]] = []
        self.calls: list[list[ChatMessage]] = []
        self.tools_seen: list[list[dict] | None] = []
        self.models_seen: list[str | None] = []

    async def stream_chat(self, messages, *, temperature=None, tools=None, model=None) -> AsyncIterator[StreamItem]:
        self.calls.append(list(messages))
        self.tools_seen.append(tools)
        self.models_seen.append(model)
        turn = self.script.pop(0) if self.script else self.chunks
        for c in turn:
            yield c
        if self.error:
            raise self.error

    async def health(self) -> ProviderHealth:
        return ProviderHealth(self.name, self.model, True, "ready")

    async def aclose(self) -> None:
        pass


class FakeEmbedder:
    """Concept-bag embedder: paraphrases that share a concept land close together."""

    model = "fake-embed"
    CONCEPTS = [
        {"dog", "dogs", "pet", "pets", "puppy", "bruno"},
        {"study", "studying", "student", "engineering", "electronics", "college"},
        {"theme", "dark", "mode", "colour", "color"},
        {"exam", "test", "march", "deadline"},
    ]

    def __init__(self) -> None:
        self.fail = False

    async def embed(self, texts: list[str], kind: str) -> np.ndarray:
        if self.fail:
            from app.core.errors import ProviderUnavailable

            raise ProviderUnavailable("fake embedder down")
        out = []
        for t in texts:
            words = {w.strip(".,?!'s").lower() for w in t.split()}
            v = [float(len(words & c)) for c in self.CONCEPTS] + [0.05]
            out.append(v)
        return normalise(np.array(out))

    async def aclose(self) -> None:
        pass


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        api_token=SecretStr(TOKEN),
        frontend_dist=tmp_path / "no-ui",
        tts_voices_dir=VOICES_DIR,
        embed_enabled=False,
        approval_timeout_s=10,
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
    await svc.permissions.load()
    yield svc
    svc.approvals.deny_all()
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
