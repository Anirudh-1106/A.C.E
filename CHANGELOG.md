# Changelog

All entries are verified by tests or a manual end-to-end check. Format: [Keep a Changelog](https://keepachangelog.com/).

## [0.1.0] - 2026-12-02 - Phase 1: Core Foundation

### Added
- **Backend (FastAPI):** typed `ACE_*` settings, JSON logging with secret redaction, a central error model and a local-only bind.
- **Security:** per-launch bearer token (constant-time check), Host-header allow-list against DNS rebinding, security headers and CSP, an audit log with risk categories, input size limits, and a confirmation token for delete-all.
- **LLM provider abstraction:** Ollama (default `qwen2.5:3b`) and any OpenAI-compatible endpoint (free Groq, OpenRouter or Gemini tiers), with streaming, timeouts, health checks and runtime switching.
- **Orchestrator:** persona prompt with honest capability limits, history window, memory recall, NDJSON streaming, cancellation that saves partial replies as `interrupted`, and failures saved as `error`.
- **Memory:** SQLite (WAL) conversations and messages. Long-term memories use an FTS5 BM25 recall that is safe from query injection, plus importance ranking, expiry and purge, CRUD, export and delete-all. A deterministic "remember that …" command is verified before it is confirmed.
- **Voice:** faster-whisper STT (lazy-loaded, in-memory audio) and Piper neural TTS (`en_GB-alan-medium`), with browser speech as a fallback.
- **Frontend (React/TS/Tailwind):** animated core orb, streaming chat with Markdown, push-to-talk with automatic end-of-speech detection, sentence-by-sentence spoken replies, interruption (mic press or Esc), hands-free continuous conversation, a live MIC indicator, model picker, memory manager and system panel with audit log.
- **Desktop (Electron):** managed backend on a random port, token injection from the main process (the renderer never sees it), sandboxed and context-isolated renderer, microphone-only permission, navigation lock, external links only over https, single instance, and a stdin watchdog so the backend never outlives the shell.
- Scripts: `setup.ps1`, `dev.ps1`, `test.ps1`. Docs: architecture, API, development, security, plan.

### Fixed during verification
- FTS recall missed possessives ("dog's"): the tokenizer now matches FTS5 `unicode61`.
- Expiry comparison in raw SQL used a mismatched datetime format: it now goes through the ORM.
- `av` 19 broke faster-whisper transcription: pinned to 15.1.0.
- Unhandled `AbortError`s in the speech queue on interruption.
- Electron microphone permission check compared non-normalised origins.

### Verified
- 31 backend tests (28 unit + 3 integration with real Ollama, Piper and Whisper) and 5 frontend tests.
- Manual end-to-end runs in the browser and the Electron app: chat streaming, memory save and recall, honest refusal of unavailable actions, interruption persistence, mic permission granted, camera denied, external navigation blocked, and backend shutdown after Electron was force-killed.
