# Changelog

All entries are verified by tests or a manual end-to-end check. Format: [Keep a Changelog](https://keepachangelog.com/).

## [0.3.0] - 2026-12-02 - Phase 3: Computer Control (+ wake word rework)

### Wake word: fixed after user testing ("Hey ACE failed about 8/10 times, no chime")
- **Say "Ace"**, or "Hey/Hi/Hello/Okay Ace". The name must be the first word (fillers like "um" allowed), so "they ace the test" never triggers. Commands can follow in the same breath.
- **The chime was silent:** it played through a new AudioContext created without a user gesture, which the browser can start suspended. It now plays through the listener's running context.
- **The capture node might not have been processed:** the worklet node now sits in the rendered graph (through a muted gain).
- **Lost first words after "Ace":** the follow-up request is now captured from the already-open stream. The segmenter keeps its noise calibration and pre-roll across mode switches, which previously wiped the first ~400 ms ("What is 12×35" was heard as "August 12 times 35").
- **Short "Ace" dropped by VAD:** lower minimum voiced time (140 ms) and energy threshold.
- **Measured, not guessed:** `backend/tools/wake_eval.py` builds a 696-clip corpus with 6 free Piper voices (clean and noisy), plus near-miss sentences and pure noise. The final config (`tiny.en` + hotword + new matcher) reaches **84.4% detection with 0 false triggers** across 384 near-miss sentences and 24 noise clips (77.4% before; 54.9% without the hotword). That matches `base.en` at half the latency.
- Commands in the same breath are re-transcribed with the accurate `base.en` model.
- Diagnostics: per-clip counts in System, and a backend log line per clip (transcripts only with `ACE_WAKE_DEBUG=1`).
- Verified **end to end in the real desktop app** by feeding WAV files as the microphone (dev-only `ACE_FAKE_MIC_WAV`): "Hey ACE, what time is it?" (2/2) and "Ace." + pause + "What is twelve times thirty five?" → exact transcription → 420 (2/2), with 0.6–0.8 s detection.

### Added: computer control
- **Scoped file system:** folders are granted explicitly (native picker in the desktop app, or a typed path), optionally read-only. The scope guard resolves `..`, symlinks and **junctions**, and blocks ADS, device/UNC paths, reserved names, ACE's data and `.env`. Drive roots, the whole profile and system folders cannot be granted.
- **File tools:** list, search, read text, create folder, move/rename (never overwrites; **batch rollback** on failure), copy, create text file, delete (**Recycle Bin only**, always asks), organise folder by type (plan, then apply with approval), open in Explorer, undo. Every change is journaled, and **undo** is available from chat or the Files activity list.
- **Risk escalation by arguments:** moving more than 3 items, or applying an organisation, needs approval.
- **Apps and windows:** launch from the Start Menu index only (shells, terminals, interpreters, installers and system tools are blocked). Window list, focus and close are verified, ghost windows from hung apps are ignored, and ACE waits for a window to respond before acting on it.
- **Keyboard:** type text / press shortcuts into a *named* window that is focused just before input. Always asks, refuses ACE's own window, blocks system combos and handles Unicode, including emoji.
- **Web:** search (DuckDuckGo HTML, no key, honest User-Agent) and page reading, with **SSRF protection** (DNS-resolved, every redirect re-checked).
- **Browser automation (Playwright, visible):** open/read with element refs, click and type (always ask, never password fields), every page request checked against local-network addresses.
- **Tool groups:** each request is offered only the relevant tools (files/apps/keyboard/web/browser + core), keeping a 3B model accurate with 32 tools. The Ollama context is raised to 8k.
- **Global emergency stop: Ctrl+Alt+Esc** (desktop), even when ACE isn't focused.
- UI: System → Files (grants, file activity with Undo). Windows paths render correctly in replies.

### Fixed during verification
- Notepad close was reported as failed while it was still closing. Close is now verified over a longer window, ghost windows are excluded, and ACE waits for responsiveness.
- Web search hit DuckDuckGo's bot challenge because the User-Agent claimed to be Chrome without matching headers. ACE now identifies itself honestly.
- Markdown ate backslashes in Windows paths.
- A test temp folder is correctly ungrantable (it's inside AppData), so the guard's blocklist is injectable for tests.

### Verified
- 172 backend tests (unit + live) and 14 frontend tests.
- Live: Notepad launch/focus/close, real web search and page reading, Playwright open and click, the local network refused, and the real model listing a folder and organising it with approval.
- Desktop end-to-end: grant via the UI → "Organise … apply" → approval card ("large or sensitive change") → 7 files sorted → **Undo** restored the folder exactly.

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
