"""Ollama provider (local models, default). Supports streaming tool calls."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.brain.providers.base import ChatMessage, ProviderHealth, StreamItem, ToolCall, ToolsUnsupported, args_as_dict
from app.core.errors import ProviderError, ProviderUnavailable


def _to_ollama(m: ChatMessage) -> dict[str, Any]:
    d: dict[str, Any] = {"role": m.role, "content": m.content}
    if m.tool_calls:
        d["tool_calls"] = [{"function": {"name": c.name, "arguments": args_as_dict(c.arguments)}} for c in m.tool_calls]
    if m.role == "tool" and m.name:
        d["tool_name"] = m.name
    return d


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout_s: float = 120.0, temperature: float = 0.6, num_ctx: int = 8192):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.num_ctx = num_ctx
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(connect=5.0, read=timeout_s, write=15.0, pool=5.0),
        )

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
    ) -> AsyncIterator[StreamItem]:
        use_model = model or self.model
        payload: dict[str, Any] = {
            "model": use_model,
            "messages": [_to_ollama(m) for m in messages],
            "stream": True,
            "options": {"temperature": self.temperature if temperature is None else temperature, "num_ctx": self.num_ctx},
            "keep_alive": "15m",
        }
        if tools:
            payload["tools"] = tools
        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode(errors="replace")
                    if resp.status_code == 404 and "not found" in body:
                        raise ProviderUnavailable(f"Ollama model '{use_model}' not found. Run: ollama pull {use_model}")
                    if "does not support tools" in body:
                        raise ToolsUnsupported(f"Model '{use_model}' does not support tools")
                    raise ProviderError(f"Ollama error {resp.status_code}: {body[:300]}")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if err := chunk.get("error"):
                        if "does not support tools" in str(err):
                            raise ToolsUnsupported(f"Model '{use_model}' does not support tools")
                        raise ProviderError(f"Ollama: {err}")
                    msg = chunk.get("message", {})
                    if delta := msg.get("content", ""):
                        yield delta
                    for tc in msg.get("tool_calls") or []:
                        fn = tc.get("function", {})
                        if fn.get("name"):
                            yield ToolCall(
                                id=tc.get("id") or f"call_{uuid.uuid4().hex[:8]}",
                                name=fn["name"],
                                arguments=fn.get("arguments") or {},
                            )
                    if chunk.get("done"):
                        return
        except httpx.ConnectError as e:
            raise ProviderUnavailable(
                f"Cannot reach Ollama at {self.base_url}. Is Ollama running? (start the Ollama app or `ollama serve`)"
            ) from e
        except httpx.TimeoutException as e:
            raise ProviderError("Ollama timed out while generating a response") from e

    async def installed_models(self) -> list[str]:
        try:
            r = await self._client.get("/api/tags", timeout=3.0)
            r.raise_for_status()
            return [m["name"] for m in r.json().get("models", [])]
        except (httpx.HTTPError, ValueError):
            return []

    async def health(self) -> ProviderHealth:
        try:
            r = await self._client.get("/api/tags", timeout=3.0)
            r.raise_for_status()
            models = [m["name"] for m in r.json().get("models", [])]
        except (httpx.HTTPError, ValueError) as e:
            return ProviderHealth(self.name, self.model, False, f"Ollama not reachable: {type(e).__name__}")
        has_model = any(m == self.model or m.split(":")[0] == self.model for m in models)
        detail = "ready" if has_model else f"model not installed - run: ollama pull {self.model}"
        chat_models = [m for m in models if "embed" not in m]
        return ProviderHealth(self.name, self.model, has_model, detail, chat_models)

    async def aclose(self) -> None:
        await self._client.aclose()
