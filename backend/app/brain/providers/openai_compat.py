"""OpenAI-compatible provider: works with the free tiers of Groq, OpenRouter and
Google Gemini (OpenAI-compatible endpoint), and with LM Studio / llama.cpp servers."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from app.brain.providers.base import ChatMessage, ProviderHealth
from app.core.errors import ProviderError, ProviderUnavailable


class OpenAICompatProvider:
    name = "openai_compat"

    def __init__(self, base_url: str, model: str, api_key: str | None, timeout_s: float = 120.0, temperature: float = 0.6):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self._has_key = bool(api_key)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=httpx.Timeout(connect=10.0, read=timeout_s, write=15.0, pool=5.0),
        )

    async def stream_chat(self, messages: list[ChatMessage], *, temperature: float | None = None) -> AsyncIterator[str]:
        payload = {
            "model": self.model,
            "messages": [m.as_dict() for m in messages],
            "stream": True,
            "temperature": self.temperature if temperature is None else temperature,
        }
        try:
            async with self._client.stream("POST", "/chat/completions", json=payload) as resp:
                if resp.status_code in (401, 403):
                    raise ProviderUnavailable("Cloud LLM rejected the API key (check ACE_OPENAI_API_KEY)")
                if resp.status_code == 429:
                    raise ProviderError("Cloud LLM rate limit reached (free tier). Try again shortly or switch to Ollama.")
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode(errors="replace")
                    raise ProviderError(f"Cloud LLM error {resp.status_code}: {body[:300]}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        return
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if err := chunk.get("error"):
                        raise ProviderError(f"Cloud LLM: {err.get('message', err) if isinstance(err, dict) else err}")
                    choices = chunk.get("choices") or []
                    if choices:
                        delta = (choices[0].get("delta") or {}).get("content") or ""
                        if delta:
                            yield delta
        except httpx.ConnectError as e:
            raise ProviderUnavailable(f"Cannot reach cloud LLM at {self.base_url}") from e
        except httpx.TimeoutException as e:
            raise ProviderError("Cloud LLM timed out") from e

    async def health(self) -> ProviderHealth:
        if not self._has_key:
            return ProviderHealth(self.name, self.model, False, "ACE_OPENAI_API_KEY not configured")
        try:
            r = await self._client.get("/models", timeout=5.0)
            if r.status_code in (401, 403):
                return ProviderHealth(self.name, self.model, False, "API key rejected")
            r.raise_for_status()
            models = [m.get("id", "") for m in r.json().get("data", [])][:200]
        except (httpx.HTTPError, ValueError) as e:
            return ProviderHealth(self.name, self.model, False, f"Endpoint not reachable: {type(e).__name__}")
        return ProviderHealth(self.name, self.model, True, "ready", models)

    async def aclose(self) -> None:
        await self._client.aclose()
