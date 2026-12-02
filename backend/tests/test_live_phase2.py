"""Live Phase 2 tests against real local models (Ollama qwen2.5:3b + nomic-embed-text,
Whisper tiny.en, Piper). Skipped automatically when Ollama is not running."""

import io
import wave

import httpx
import pytest

from app.brain.providers.ollama import OllamaProvider
from app.memory.embeddings import OllamaEmbedder
from app.memory.service import MemoryService

from .conftest import VOICES_DIR

pytestmark = pytest.mark.integration


@pytest.fixture
async def live(services):
    try:
        httpx.get("http://127.0.0.1:11434/api/tags", timeout=2).raise_for_status()
    except httpx.HTTPError:
        pytest.skip("Ollama not running")
    p = OllamaProvider("http://127.0.0.1:11434", "qwen2.5:3b")
    services.providers._providers["ollama"] = p
    services.providers.active_name = "ollama"
    emb = OllamaEmbedder("http://127.0.0.1:11434", "nomic-embed-text")
    services.memory.embedder = emb
    yield services
    await emb.aclose()


async def test_real_semantic_recall(live):
    mem: MemoryService = live.memory
    await mem.create("My dog is called Bruno", category="personal")
    await mem.create("I study electronics engineering at college", category="personal")
    await mem.create("I prefer dark mode in every app", category="preference")
    pet = await mem.recall("what's my pet's name?", 3)
    assert pet and pet[0].memory.content == "My dog is called Bruno" and not pet[0].keyword
    study = await mem.recall("what is my field of study?", 3)
    assert study and study[0].memory.content.startswith("I study electronics")
    assert await mem.recall("what is the capital of France?", 3) == []
    # calibration cases measured with nomic-embed-text (see MemoryService.recall)
    await mem.create("I'm allergic to peanuts", category="personal")
    foods = await mem.recall("what foods should I avoid", 3)
    assert foods and foods[0].memory.content == "I'm allergic to peanuts"
    assert await mem.recall("tell me a joke", 3) == []


async def test_real_model_uses_calculator(live):
    events = [e.as_dict() async for e in live.orchestrator.stream_reply("What is 48271 multiplied by 9137? Use your tools.")]
    calls = [e for e in events if e["type"] == "tool_call"]
    assert calls and calls[0]["tool"] == "calculate"
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["ok"] and result["data"]["value"] == str(48271 * 9137)
    reply = "".join(e["text"] for e in events if e["type"] == "delta").replace(",", "")
    assert str(48271 * 9137) in reply
    assert events[-1]["status"] == "complete"


async def test_real_model_chats_without_tools(live):
    events = [e.as_dict() async for e in live.orchestrator.stream_reply("Hi ACE, how are you today?")]
    assert not [e for e in events if e["type"] == "tool_call"]
    assert "".join(e["text"] for e in events if e["type"] == "delta").strip()


@pytest.mark.skipif(not (VOICES_DIR / "en_GB-alan-medium.onnx").exists(), reason="Piper voice missing")
async def test_real_wake_word(client, live):
    from piper import PiperVoice

    v = PiperVoice.load(VOICES_DIR / "en_GB-alan-medium.onnx")

    def say(text: str) -> bytes:
        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            v.synthesize_wav(text, w)
        return b.getvalue()

    r = await client.post("/api/voice/wake", files={"audio": ("c.wav", say("Hey ACE, what time is it?"), "audio/wav")})
    assert r.json()["detected"] is True and "time" in r.json()["command"].lower()
    r = await client.post("/api/voice/wake", files={"audio": ("c.wav", say("Hey, what's the case?"), "audio/wav")})
    assert r.json() == {"detected": False, "command": None}
