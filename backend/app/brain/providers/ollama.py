"""Ollama provider (local models, default)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from app.brain.providers.base import ChatMessage, ProviderHealth
from app.core.errors import ProviderError, ProviderUnavailable


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout_s: float = 120.0, temperature: float = 0.6):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(connect=5.0, read=timeout_s, write=15.0, pool=5.0),
        )

    async def stream_chat(self, messages: list[ChatMessage], *, temperature: float | None = None) -> AsyncIterator[str]:
        payload = {
            "model": self.model,
            "messages": [m.as_dict() for m in messages],
            "stream": True,
            "options": {"temperature": self.temperature if temperature is None else temperature},
            "keep_alive": "15m",
        }
        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as resp:
                if resp.status_code == 404:
                    body = (await resp.aread()).decode(errors="replace")
                    raise ProviderUnavailable(
                        f"Ollama model '{self.model}' not found. Run: ollama pull {self.model}"
                        if "not found" in body
                        else f"Ollama returned 404: {body[:200]}"
                    )
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode(errors="replace")
                    raise ProviderError(f"Ollama error {resp.status_code}: {body[:300]}")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if err := chunk.get("error"):
                        raise ProviderError(f"Ollama: {err}")
                    delta = chunk.get("message", {}).get("content", "")
                    if delta:
                        yield delta
                    if chunk.get("done"):
                        return
        except httpx.ConnectError as e:
            raise ProviderUnavailable(
                f"Cannot reach Ollama at {self.base_url}. Is Ollama running? (start the Ollama app or `ollama serve`)"
            ) from e
        except httpx.TimeoutException as e:
            raise ProviderError("Ollama timed out while generating a response") from e

    async def health(self) -> ProviderHealth:
        try:
            r = await self._client.get("/api/tags", timeout=3.0)
            r.raise_for_status()
            models = [m["name"] for m in r.json().get("models", [])]
        except (httpx.HTTPError, ValueError) as e:
            return ProviderHealth(self.name, self.model, False, f"Ollama not reachable: {type(e).__name__}")
        has_model = any(m == self.model or m.split(":")[0] == self.model for m in models)
        detail = "ready" if has_model else f"model not installed - run: ollama pull {self.model}"
        return ProviderHealth(self.name, self.model, has_model, detail, models)

    async def aclose(self) -> None:
        await self._client.aclose()
