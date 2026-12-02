"""Speech-to-text with faster-whisper (local).

* The model is lazy-loaded on first use, so no RAM is spent if voice is never used.
* Audio is decoded from memory (webm/opus, wav, ogg, mp3 through PyAV) and never written to disk.
* Runs in a worker thread, one transcription at a time (the RAM budget is tight).
"""

from __future__ import annotations

import io
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import anyio

from app.core.errors import ProviderError, ProviderUnavailable, ValidationFailed
from app.core.logging import get_logger

log = get_logger("voice.stt")


@dataclass
class Transcript:
    text: str
    language: str | None
    duration_s: float
    processing_ms: int


class SpeechToText:
    def __init__(
        self, model: str, device: str, compute_type: str, language: str | None, models_dir: Path, beam_size: int = 1
    ):
        self.model_name = model
        self.device = device
        self.compute_type = compute_type
        self.language = language
        self.beam_size = beam_size
        self.models_dir = models_dir
        self._model = None
        self._load_lock = threading.Lock()
        self._busy = anyio.Semaphore(1)
        self.last_error: str | None = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is None:
                try:
                    from faster_whisper import WhisperModel
                except ImportError as e:  # pragma: no cover
                    raise ProviderUnavailable("faster-whisper is not installed") from e
                t0 = time.perf_counter()
                try:
                    self._model = WhisperModel(
                        self.model_name,
                        device=self.device,
                        compute_type=self.compute_type,
                        download_root=str(self.models_dir),
                    )
                except Exception as e:  # noqa: BLE001 - surface any load failure clearly
                    self.last_error = f"{type(e).__name__}: {e}"
                    raise ProviderUnavailable(f"Could not load Whisper model '{self.model_name}': {e}") from e
                self.last_error = None
                log.info("whisper model loaded", extra={"ctx": {"model": self.model_name, "s": round(time.perf_counter() - t0, 2)}})
        return self._model

    def _transcribe_sync(self, audio: bytes, hotwords: str | None = None, vad: bool = True) -> Transcript:
        model = self._ensure_model()
        t0 = time.perf_counter()
        try:
            segments, info = model.transcribe(
                io.BytesIO(audio),
                language=self.language,
                beam_size=self.beam_size,
                vad_filter=vad,
                vad_parameters={"min_silence_duration_ms": 400} if vad else None,
                condition_on_previous_text=False,
                hotwords=hotwords,
                without_timestamps=True,
            )
            text = " ".join(s.text.strip() for s in segments).strip()
        except Exception as e:  # noqa: BLE001 - PyAV decode errors etc.
            raise ProviderError(f"Transcription failed: {type(e).__name__}") from e
        return Transcript(
            text=text,
            language=getattr(info, "language", None),
            duration_s=round(float(getattr(info, "duration", 0.0)), 2),
            processing_ms=int((time.perf_counter() - t0) * 1000),
        )

    async def transcribe(self, audio: bytes, *, hotwords: str | None = None, vad: bool = True) -> Transcript:
        if len(audio) < 256:
            raise ValidationFailed("Audio is empty or too short")
        async with self._busy:
            return await anyio.to_thread.run_sync(self._transcribe_sync, audio, hotwords, vad)

    @property
    def busy(self) -> bool:
        return self._busy.value == 0

    async def warmup(self) -> None:
        async with self._busy:
            await anyio.to_thread.run_sync(self._ensure_model)
