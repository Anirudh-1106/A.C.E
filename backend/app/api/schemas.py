"""Pydantic request/response contracts for the HTTP API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MemoryCategory = Literal["preference", "personal", "project", "fact", "other"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- chat -------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    conversation_id: int | None = Field(default=None, ge=1)


class MessageOut(ORM):
    id: int
    role: str
    content: str
    provider: str | None
    model: str | None
    status: str
    created_at: datetime


class ConversationOut(ORM):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


# ---- memory -----------------------------------------------------------------
class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    category: MemoryCategory = "other"
    importance: int = Field(default=3, ge=1, le=5)
    expires_at: datetime | None = None


class MemoryUpdate(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    category: MemoryCategory | None = None
    importance: int | None = Field(default=None, ge=1, le=5)
    expires_at: datetime | None = None


class MemoryOut(ORM):
    id: int
    content: str
    category: str
    source: str
    importance: int
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None


# ---- providers / status -------------------------------------------------------
class ProviderOut(BaseModel):
    name: str
    model: str
    available: bool
    detail: str
    models: list[str] = []
    active: bool


class ProviderSelect(BaseModel):
    provider: Literal["ollama", "openai_compat"]
    model: str | None = Field(default=None, min_length=1, max_length=120, pattern=r"^[\w.:/@+-]+$")


class VoiceStatus(BaseModel):
    stt_model: str
    stt_loaded: bool
    stt_error: str | None
    tts_voices: list[str]
    tts_default: str
    tts_ready: bool


class MemoryIndexStatus(BaseModel):
    enabled: bool
    model: str | None
    indexed: int
    total: int
    error: str | None


class StatusOut(BaseModel):
    version: str
    provider: ProviderOut
    voice: VoiceStatus
    memory_count: int
    memory_index: MemoryIndexStatus
    paused: bool
    tools_enabled: bool
    wake_model: str
    wake_loaded: bool


# ---- voice --------------------------------------------------------------------
class TranscriptOut(BaseModel):
    text: str
    language: str | None
    duration_s: float
    processing_ms: int


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1)
    voice: str | None = Field(default=None, max_length=80)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    volume: float = Field(default=1.0, ge=0.0, le=2.0)


class AuditOut(ORM):
    id: int
    ts: datetime
    actor: str
    action: str
    target: str | None
    risk: int
    outcome: str
