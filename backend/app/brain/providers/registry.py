"""Builds the configured LLM providers. New providers register here, and nothing
else in the app needs to change."""

from __future__ import annotations

from app.brain.providers.base import LLMProvider
from app.brain.providers.ollama import OllamaProvider
from app.brain.providers.openai_compat import OpenAICompatProvider
from app.core.config import Settings
from app.core.errors import ValidationFailed


class ProviderRegistry:
    def __init__(self, settings: Settings):
        key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
        self._providers: dict[str, LLMProvider] = {
            "ollama": OllamaProvider(
                settings.ollama_url, settings.ollama_model, settings.llm_timeout_s, settings.llm_temperature, settings.ollama_num_ctx
            ),
            "openai_compat": OpenAICompatProvider(
                settings.openai_base_url, settings.openai_model, key, settings.llm_timeout_s, settings.llm_temperature
            ),
        }
        self.active_name: str = settings.llm_provider

    @property
    def active(self) -> LLMProvider:
        return self._providers[self.active_name]

    def names(self) -> list[str]:
        return list(self._providers)

    def get(self, name: str) -> LLMProvider:
        if name not in self._providers:
            raise ValidationFailed(f"Unknown provider '{name}'")
        return self._providers[name]

    def select(self, name: str, model: str | None = None) -> LLMProvider:
        provider = self.get(name)
        if model:
            provider.model = model
        self.active_name = name
        return provider

    def register(self, provider: LLMProvider) -> None:
        self._providers[provider.name] = provider

    async def aclose(self) -> None:
        for p in self._providers.values():
            await p.aclose()
