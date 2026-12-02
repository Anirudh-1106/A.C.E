"""Speech-to-text and text-to-speech endpoints. Audio is handled in memory only."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, UploadFile
from fastapi.responses import Response

from app.api.deps import Services, services
from app.api.schemas import SpeakRequest, TranscriptOut
from app.core.errors import ValidationFailed

router = APIRouter(prefix="/voice", tags=["voice"])

_ALLOWED_AUDIO = ("audio/webm", "audio/ogg", "audio/wav", "audio/x-wav", "audio/wave", "audio/mpeg", "audio/mp4")


async def _read_limited(upload: UploadFile, limit: int) -> bytes:
    chunks, total = [], 0
    while chunk := await upload.read(64 * 1024):
        total += len(chunk)
        if total > limit:
            raise ValidationFailed(f"Audio exceeds {limit // (1024 * 1024)} MB limit")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/transcribe", response_model=TranscriptOut)
async def transcribe(request: Request, audio: UploadFile, svc: Services = Depends(services)):
    declared = int(request.headers.get("content-length") or 0)
    if declared > svc.settings.max_audio_bytes + 64 * 1024:
        raise ValidationFailed("Audio upload too large")
    ctype = (audio.content_type or "").split(";")[0].strip().lower()
    if ctype and ctype not in _ALLOWED_AUDIO:
        raise ValidationFailed(f"Unsupported audio type '{ctype}'")
    data = await _read_limited(audio, svc.settings.max_audio_bytes)
    t = await svc.stt.transcribe(data)
    return TranscriptOut(text=t.text, language=t.language, duration_s=t.duration_s, processing_ms=t.processing_ms)


_WAKE_MAX_BYTES = 512 * 1024  # a few seconds of 16 kHz PCM


@router.post("/wake")
async def wake(audio: UploadFile, svc: Services = Depends(services)) -> dict:
    """Check a short speech clip for "Hey ACE". The transcript is returned only on detection."""
    ctype = (audio.content_type or "").split(";")[0].strip().lower()
    if ctype and ctype not in _ALLOWED_AUDIO:
        raise ValidationFailed(f"Unsupported audio type '{ctype}'")
    data = await _read_limited(audio, _WAKE_MAX_BYTES)
    r = await svc.wake.detect(data)
    return {"detected": r.detected, "command": r.command if r.detected else None}


@router.post("/wake/warmup", status_code=202)
async def wake_warmup(svc: Services = Depends(services)) -> dict:
    await svc.wake.stt.warmup()
    return {"loaded": svc.wake.stt.loaded}


@router.post("/speak")
async def speak(body: SpeakRequest, svc: Services = Depends(services)) -> Response:
    if len(body.text) > svc.settings.max_tts_chars:
        raise ValidationFailed(f"Text too long for speech (max {svc.settings.max_tts_chars})")
    wav = await svc.tts.synthesize(body.text, body.voice, body.speed, body.volume)
    return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.get("/voices")
async def voices(svc: Services = Depends(services)) -> dict:
    return {"voices": svc.tts.available_voices(), "default": svc.tts.default_voice}


@router.post("/warmup", status_code=202)
async def warmup(svc: Services = Depends(services)) -> dict:
    """Preload the Whisper model, e.g. when the user first enables the microphone."""
    await svc.stt.warmup()
    return {"stt_loaded": svc.stt.loaded}
