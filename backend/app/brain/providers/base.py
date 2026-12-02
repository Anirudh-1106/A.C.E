"""LLM provider abstraction. Application logic depends only on this interface,
so models and vendors can change through configuration alone."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: Role
    content: str

    def as_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass(slots=True)
class ProviderHealth:
    provider: str
    model: str
    available: bool
    detail: str = ""
    models: list[str] = field(default_factory=list)


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model: str

    def stream_chat(self, messages: list[ChatMessage], *, temperature: float | None = None) -> AsyncIterator[str]:
        """Yield text deltas. Raises ProviderUnavailable / ProviderError on failure."""
        ...

    async def health(self) -> ProviderHealth: ...

    async def aclose(self) -> None: ...
