"""Health, status, provider selection and audit log."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.api.deps import Services, db_session, services
from app.api.schemas import AuditOut, ProviderOut, ProviderSelect, StatusOut, VoiceStatus
from app.memory.store import MemoryStore
from app.security import audit

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "ace-backend", "version": __version__}


async def _provider_out(svc: Services, name: str) -> ProviderOut:
    h = await svc.providers.get(name).health()
    return ProviderOut(
        name=h.provider, model=h.model, available=h.available, detail=h.detail, models=h.models,
        active=name == svc.providers.active_name,
    )


@router.get("/status", response_model=StatusOut)
async def status(svc: Services = Depends(services), s: AsyncSession = Depends(db_session)):
    voices = svc.tts.available_voices()
    return StatusOut(
        version=__version__,
        provider=await _provider_out(svc, svc.providers.active_name),
        voice=VoiceStatus(
            stt_model=svc.stt.model_name,
            stt_loaded=svc.stt.loaded,
            stt_error=svc.stt.last_error,
            tts_voices=voices,
            tts_default=svc.tts.default_voice,
            tts_ready=svc.tts.default_voice in voices,
        ),
        memory_count=await MemoryStore(s).count(),
        memory_index=await svc.memory.index_stats(),
        paused=svc.permissions.paused,
        tools_enabled=svc.settings.tools_enabled,
        wake_model=svc.wake.stt.model_name,
        wake_loaded=svc.wake.stt.loaded,
    )


@router.get("/providers", response_model=list[ProviderOut])
async def providers(svc: Services = Depends(services)):
    return [await _provider_out(svc, n) for n in svc.providers.names()]


@router.post("/providers/select", response_model=ProviderOut)
async def select_provider(body: ProviderSelect, svc: Services = Depends(services), s: AsyncSession = Depends(db_session)):
    svc.providers.select(body.provider, body.model)
    svc.events.publish("provider.changed", provider=body.provider, model=svc.providers.active.model)
    await audit.record(
        s, actor="user", action="provider.select", target=f"{body.provider}:{svc.providers.active.model}", outcome="success"
    )
    return await _provider_out(svc, body.provider)


@router.get("/audit", response_model=list[AuditOut])
async def audit_log(limit: int = 100, s: AsyncSession = Depends(db_session)):
    return await audit.recent(s, min(max(limit, 1), 1000))
