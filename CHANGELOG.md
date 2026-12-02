# Changelog

All entries are verified by tests or a manual end-to-end check. Format: [Keep a Changelog](https://keepachangelog.com/).

## [0.2.0] - 2026-12-02 - Phase 2: Intelligence & Memory

### Added
- **Agent loop:** the model can request tools. Each call is validated, checked by the permission manager, approved if needed, executed with a timeout, verified and audited, and the verified result is returned to the model. Steps are bounded, and the last step forces a plain answer.
- **Tools:** `get_current_datetime`, `calculate` (an AST-whitelisted interpreter, not `eval`, with exponent, factorial and length limits), `search_memory`, `save_memory` (always asks), `forget_memory` (sensitive, asks, deletion verified) and `search_conversations` (results marked untrusted).
- **Permission manager:** risk categories 1–4, per-tool enable/disable, persisted "pause all automation", and **taint escalation**: after untrusted content enters a run, every action above read-only needs approval.
- **Approvals:** deny-by-default broker with timeout. The emergency stop (`POST /api/control/stop`, **STOP** button, or **Esc**) cancels generations and denies all pending actions. Cancelled attempts are audited too.
- **Semantic memory:** local `nomic-embed-text` embeddings, hybrid recall (cosine + FTS5 BM25 fused with RRF), a relative-margin threshold calibrated on real scores, keyword-only fallback when the embedder is offline, background index backfill, and a memory panel that searches by meaning.
- **Intent and routing:** deterministic memory-command intent, a code-specialist model when configured and installed, provider failover, and an automatic retry without tools for models that lack function calling.
- **Live events:** a WebSocket event bus (`/api/ws`) authenticated with single-use 30 s tickets. Memory, permission, approval and pause changes update the UI live.
- **"Hey ACE" wake word:** an AudioWorklet capture with pre-roll and VAD segmentation sends 16 kHz WAV clips to Whisper `tiny.en` (hotword "ACE") for local phrase matching. A command spoken in the same breath ("Hey ACE, what time is it") runs directly. No transcript is returned unless the wake phrase was detected.
- Versioned schema migrations (v2 adds full-text search over conversations).

### Fixed during verification
- "remember nothing" was treated as a memory command, so facts now need at least two words.
- A partial reply on client abort was saved only at garbage collection: the inner generator is now closed deterministically.
- An approval cancelled by disconnect was not audited.
- WebSocket tickets appeared in access logs, so `ticket=` is now redacted.
- Interrupted tool steps stayed "awaiting approval" in the UI.
- The semantic threshold of 0.58 (from synthetic data) missed real matches, so it was recalibrated to 0.50 plus a relative window.

### Verified
- 78 backend unit tests, 7 live integration tests (real qwen2.5:3b tool use, nomic semantic recall, Piper and Whisper, wake word) and 10 frontend tests.
- Browser end-to-end checks of the calculator, approve-to-save memory, semantic search, emergency stop during approval and permission toggles. In Electron: a ticketed WebSocket and a tool call (17⁵ = 1,419,857).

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
