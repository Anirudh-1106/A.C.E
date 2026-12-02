"""Text-to-speech with Piper (local neural TTS).

Voices are ``<name>.onnx`` + ``<name>.onnx.json`` files in ``ACE_TTS_VOICES_DIR``
(scripts/setup.ps1 downloads the default). When no voice is installed, the API
reports ``provider_unavailable`` and the UI falls back to the browser's speech
synthesis.
"""

from __future__ import annotations

import io
import re
import threading
import time
import wave
from pathlib import Path

import anyio

from app.core.errors import ProviderError, ProviderUnavailable, ValidationFailed
from app.core.logging import get_logger

log = get_logger("voice.tts")

_VOICE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


class TextToSpeech:
    def __init__(self, voices_dir: Path, default_voice: str):
        self.voices_dir = voices_dir
        self.default_voice = default_voice
        self._voices: dict[str, object] = {}
        self._lock = threading.Lock()
        self._busy = anyio.Semaphore(1)

    def available_voices(self) -> list[str]:
        if not self.voices_dir.exists():
            return []
        return sorted(p.stem for p in self.voices_dir.glob("*.onnx") if p.with_suffix(".onnx.json").exists())

    def _voice_path(self, name: str) -> Path:
        # Voice names come from the client: validate them and make sure they stay in voices_dir.
        if not _VOICE_NAME.match(name):
            raise ValidationFailed("Invalid voice name")
        path = (self.voices_dir / f"{name}.onnx").resolve()
        if path.parent != self.voices_dir.resolve():
            raise ValidationFailed("Invalid voice name")
        if not path.exists():
            raise ProviderUnavailable(
                f"Piper voice '{name}' is not installed. Run: python -m piper.download_voices {name} --data-dir {self.voices_dir}"
            )
        return path

    def _load(self, name: str):
        if name in self._voices:
            return self._voices[name]
        path = self._voice_path(name)
        with self._lock:
            if name not in self._voices:
                from piper import PiperVoice

                t0 = time.perf_counter()
                # Keep only one voice resident to save RAM.
                self._voices.clear()
                self._voices[name] = PiperVoice.load(path)
                log.info("piper voice loaded", extra={"ctx": {"voice": name, "s": round(time.perf_counter() - t0, 2)}})
        return self._voices[name]

    def _synth_sync(self, text: str, voice: str, speed: float, volume: float) -> bytes:
        from piper import SynthesisConfig

        pv = self._load(voice)
        buf = io.BytesIO()
        try:
            with wave.open(buf, "wb") as wav:
                pv.synthesize_wav(  # type: ignore[attr-defined]
                    text, wav, syn_config=SynthesisConfig(length_scale=1.0 / speed, volume=volume)
                )
        except Exception as e:  # noqa: BLE001
            raise ProviderError(f"Speech synthesis failed: {type(e).__name__}") from e
        return buf.getvalue()

    async def synthesize(self, text: str, voice: str | None = None, speed: float = 1.0, volume: float = 1.0) -> bytes:
        text = " ".join(text.split())
        if not text:
            raise ValidationFailed("Nothing to speak")
        speed = min(max(speed, 0.5), 2.0)
        volume = min(max(volume, 0.0), 2.0)
        async with self._busy:
            return await anyio.to_thread.run_sync(self._synth_sync, text, voice or self.default_voice, speed, volume)
