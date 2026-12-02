"""Model selection: picks provider + model for a request and orders fallbacks.

* Coding requests go to ``ACE_CODE_MODEL`` when one is configured and installed.
* If the active provider is unreachable, ``ACE_FALLBACK_PROVIDER`` is tried next.
Routing never changes which tools or permissions apply.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from app.brain.intent import Intent
from app.brain.providers.base import LLMProvider
from app.brain.providers.ollama import OllamaProvider
from app.brain.providers.registry import ProviderRegistry
from app.core.config import Settings


@dataclass(frozen=True)
class Route:
    provider: LLMProvider
    model: str  # concrete model name
    reason: str

    @property
    def label(self) -> str:
        return f"{self.provider.name}:{self.model}"


class ModelRouter:
    def __init__(self, settings: Settings, providers: ProviderRegistry):
        self.settings = settings
        self.providers = providers
        self._installed: tuple[float, list[str]] = (0.0, [])

    async def _ollama_models(self, p: OllamaProvider) -> list[str]:
        ts, models = self._installed
        if time.monotonic() - ts > 60:
            models = await p.installed_models()
            self._installed = (time.monotonic(), models)
        return models

    async def routes(self, intent: Intent) -> list[Route]:
        primary = self.providers.active
        model, reason = primary.model, "default"
        code_model = self.settings.code_model
        if intent == Intent.CODE and code_model and isinstance(primary, OllamaProvider):
            installed = await self._ollama_models(primary)
            if any(m == code_model or m.split(":")[0] == code_model for m in installed):
                model, reason = code_model, "code specialist"
        out = [Route(primary, model, reason)]
        fb = self.settings.fallback_provider
        if fb and fb != primary.name:
            p = self.providers.get(fb)
            out.append(Route(p, p.model, "fallback"))
        return out
