"""Voice tests. The ``integration`` ones run the real Piper and Whisper models
(the Whisper model downloads on first run, about 140 MB)."""

import httpx
import pytest

from .conftest import VOICES_DIR

HAS_VOICE = (VOICES_DIR / "en_GB-alan-medium.onnx").exists()


async def test_transcribe_rejects_empty_audio(client: httpx.AsyncClient):
    r = await client.post("/api/voice/transcribe", files={"audio": ("a.webm", b"\x00" * 10, "audio/webm")})
    assert r.status_code == 422


async def test_transcribe_rejects_wrong_type(client: httpx.AsyncClient):
    r = await client.post("/api/voice/transcribe", files={"audio": ("a.exe", b"MZ" * 500, "application/x-msdownload")})
    assert r.status_code == 422


async def test_speak_rejects_path_traversal(client: httpx.AsyncClient):
    r = await client.post("/api/voice/speak", json={"text": "hi", "voice": "../../secrets"})
    assert r.status_code == 422


async def test_speak_missing_voice_is_unavailable(client: httpx.AsyncClient):
    r = await client.post("/api/voice/speak", json={"text": "hi", "voice": "xx_XX-nobody-low"})
    assert r.status_code == 503
    assert "not installed" in r.json()["error"]["message"]


@pytest.mark.integration
@pytest.mark.skipif(not HAS_VOICE, reason="Piper voice not downloaded (run scripts/setup.ps1)")
async def test_tts_then_stt_roundtrip(client: httpx.AsyncClient):
    phrase = "Good morning. All systems are operational."
    r = await client.post("/api/voice/speak", json={"text": phrase})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    wav = r.content
    assert wav[:4] == b"RIFF" and len(wav) > 20_000

    r = await client.post("/api/voice/transcribe", files={"audio": ("speech.wav", wav, "audio/wav")})
    assert r.status_code == 200, r.text
    text = r.json()["text"].lower()
    assert "good morning" in text and "operational" in text
