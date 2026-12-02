"""LLM provider abstraction. Application logic depends only on this interface,
so models and vendors can change through configuration alone."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from app.core.errors import ProviderError

Role = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] | str  # dict (Ollama) or JSON text (OpenAI); validated later


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: Role
    content: str
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None  # role == "tool"
    name: str | None = None  # tool name for role == "tool"

    def as_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


def args_as_dict(arguments: dict[str, Any] | str) -> dict[str, Any]:
    if isinstance(arguments, dict):
        return arguments
    try:
        parsed = json.loads(arguments or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


StreamItem = str | ToolCall  # text delta or a complete tool call


class ToolsUnsupported(ProviderError):
    """The selected model cannot do function calling. The caller retries without tools."""

    code = "tools_unsupported"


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

    def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
    ) -> AsyncIterator[StreamItem]:
        """Yield text deltas and complete ToolCalls.
        Raises ProviderUnavailable / ProviderError / ToolsUnsupported."""
        ...

    async def health(self) -> ProviderHealth: ...

    async def aclose(self) -> None: ...
