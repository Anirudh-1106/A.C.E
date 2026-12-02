"""Typed application settings loaded from environment variables / backend/.env.

All variables use the ``ACE_`` prefix. Secrets are ``SecretStr`` so they are never
printed by accident (repr shows ``**********``).
"""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ACE_",
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- server -----------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = 8765
    data_dir: Path = REPO_DIR / "data"
    # Per-launch token. Electron passes one in; standalone runs generate one and
    # write it to <data_dir>/runtime/api_token for the dev proxy.
    api_token: SecretStr | None = None
    # Built frontend served at "/" when present (Electron / production mode).
    frontend_dist: Path = REPO_DIR / "frontend" / "dist"
    log_level: str = "INFO"

    # --- LLM ----------------------------------------------------------------
    llm_provider: Literal["ollama", "openai_compat"] = "ollama"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"
    # Context window. Tool schemas + memories + history need more than Ollama's default.
    ollama_num_ctx: int = Field(default=8192, ge=2048, le=131072)
    # Any OpenAI-compatible endpoint: Groq, OpenRouter, Gemini (openai compat), LM Studio…
    openai_base_url: str = "https://api.groq.com/openai/v1"
    openai_model: str = "llama-3.1-8b-instant"
    openai_api_key: SecretStr | None = None
    llm_timeout_s: float = 120.0
    llm_temperature: float = 0.6
    history_window: int = Field(default=20, ge=2, le=200)
    memory_recall_limit: int = Field(default=6, ge=0, le=50)
    # Optional specialist model for coding requests (e.g. "qwen2.5-coder:3b"); used only if installed.
    code_model: str | None = None
    # Provider to fall back to when the active one is unreachable (e.g. "openai_compat").
    fallback_provider: Literal["ollama", "openai_compat"] | None = None

    # --- semantic memory ----------------------------------------------------
    embed_enabled: bool = True
    embed_model: str = "nomic-embed-text"
    # Calibrated on nomic-embed-text (see MemoryService.recall). Lower = more recall, more noise.
    memory_min_similarity: float = Field(default=0.50, ge=0.0, le=1.0)

    # --- tools / agent --------------------------------------------------------
    tools_enabled: bool = True
    max_tool_steps: int = Field(default=5, ge=1, le=10)
    approval_timeout_s: float = Field(default=120.0, ge=5.0, le=900.0)
    tool_timeout_s: float = Field(default=45.0, ge=1.0, le=300.0)
    allow_keyboard_control: bool = True  # type_text / press_keys (always need approval)
    browser_headless: bool = False  # visible by default so the user can watch and take over

    # --- voice --------------------------------------------------------------
    stt_model: str = "base.en"
    stt_device: Literal["cpu", "cuda", "auto"] = "cpu"
    stt_compute_type: str = "int8"
    stt_language: str | None = "en"
    stt_beam_size: int = Field(default=1, ge=1, le=10)  # 1 = greedy (fastest)
    # Wake word: VAD-gated clips -> small Whisper biased toward the name -> "addressed by name" match.
    # Triggers on "<name>" as the first word, optionally after a greeting (hey/hi/hello/okay…).
    wake_model: str = "tiny.en"
    wake_hotwords: str = "ACE"
    wake_names: list[str] = ["ace"]
    wake_debug: bool = False  # log wake transcripts (privacy: off by default)
    tts_voice: str = "en_GB-alan-medium"
    tts_voices_dir: Path = REPO_DIR / "data" / "voices"

    # --- limits -------------------------------------------------------------
    max_message_chars: int = 8000
    max_audio_bytes: int = 15 * 1024 * 1024  # ~ several minutes of opus
    max_tts_chars: int = 1200

    @field_validator("host")
    @classmethod
    def _local_only(cls, v: str) -> str:
        # Phase 1 is a local-only service. Remote access arrives with the mobile
        # companion (Phase 7) behind real device authentication.
        if v not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("ACE backend must bind to a loopback address")
        return v

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ace.db"

    @property
    def runtime_dir(self) -> Path:
        return self.data_dir / "runtime"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.tts_voices_dir.mkdir(parents=True, exist_ok=True)

    def resolve_api_token(self) -> str:
        """Return the active API token, generating and persisting one if needed."""
        if self.api_token is None or not self.api_token.get_secret_value():
            self.api_token = SecretStr(secrets.token_urlsafe(32))
            token_file = self.runtime_dir / "api_token"
            token_file.write_text(self.api_token.get_secret_value(), encoding="utf-8")
        return self.api_token.get_secret_value()


@lru_cache
def get_settings() -> Settings:
    return Settings()
