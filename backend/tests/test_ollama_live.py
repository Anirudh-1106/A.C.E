"""Live test against the real local Ollama model. Skipped when Ollama is not running."""

import pytest

from app.brain.providers.base import ChatMessage
from app.brain.providers.ollama import OllamaProvider
from app.core.errors import ProviderUnavailable


@pytest.fixture
async def ollama():
    p = OllamaProvider("http://127.0.0.1:11434", "qwen2.5:3b", timeout_s=120)
    h = await p.health()
    if not h.available:
        await p.aclose()
        pytest.skip(f"Ollama not available: {h.detail}")
    yield p
    await p.aclose()


@pytest.mark.integration
async def test_real_model_streams(ollama: OllamaProvider):
    out = []
    async for d in ollama.stream_chat(
        [ChatMessage("system", "Reply with exactly one word."), ChatMessage("user", "Say the word: ready")],
        temperature=0,
    ):
        out.append(d)
    assert len(out) >= 1
    assert "ready" in "".join(out).lower()


@pytest.mark.integration
async def test_missing_model_is_reported():
    p = OllamaProvider("http://127.0.0.1:11434", "definitely-not-a-model:1b")
    if not (await p.health()).models:
        await p.aclose()
        pytest.skip("Ollama not running")
    with pytest.raises(ProviderUnavailable):
        async for _ in p.stream_chat([ChatMessage("user", "hi")]):
            pass
    await p.aclose()


async def test_unreachable_ollama_reported():
    p = OllamaProvider("http://127.0.0.1:1", "x")
    h = await p.health()
    assert not h.available
    with pytest.raises(ProviderUnavailable):
        async for _ in p.stream_chat([ChatMessage("user", "hi")]):
            pass
    await p.aclose()
