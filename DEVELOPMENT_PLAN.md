# A.C.E. Development Plan

Status legend: ✅ verified · 🟡 in progress · ⬜ not started · ⛔ blocked

## Environment baseline (measured 2026-12-02)

| Item | Value | Consequence |
|---|---|---|
| CPU | Ryzen 5 5600H (6c/12t) | faster-whisper `base.en` int8 on CPU is real-time capable |
| RAM | **7.3 GB** | Biggest constraint: one local LLM at a time, small STT model, lazy-loaded models |
| GPU | RTX 3050 Laptop, 4 GB | Reserved for Ollama (3B-class models fit); STT stays on CPU |
| Python | 3.12.7 | Backend in a dedicated venv (`backend/.venv`) |
| Node | 22.12 / npm 10.9 | Vite + Electron |
| Ollama | 0.40, `qwen2.5:3b` installed | Default local LLM (supports tool calling for Phase 2) |

## Phase 1 — Core Foundation ✅ (v0.1.0, 2026-12-02)

| # | Milestone | State | Evidence |
|---|---|---|---|
| 1.1 | Monorepo structure, README, architecture, security docs | ✅ | docs/ |
| 1.2 | Backend core: config, JSON logging + redaction, errors, token auth, trusted hosts | ✅ | `test_security.py` (8 tests), live 401/403 checks |
| 1.3 | LLM provider abstraction: Ollama + OpenAI-compatible, streaming, timeouts, health | ✅ | `test_ollama_live.py` against real `qwen2.5:3b` |
| 1.4 | Persistence: conversations, messages, memories (+FTS5), audit log | ✅ | `test_memory.py`, including persistence across restart |
| 1.5 | Orchestrator: persona, memory recall, history window, streaming, cancellation | ✅ | `test_chat.py` (9 tests) + browser end-to-end check |
| 1.6 | Voice: STT (faster-whisper) and TTS (Piper) endpoints | ✅ | Piper → Whisper round-trip test, word-perfect |
| 1.7 | Frontend: chat, streaming, push-to-talk with end-of-speech detection, spoken replies, interruption, memory manager, status | ✅ | vitest (5), browser end-to-end check, 0 console errors |
| 1.8 | Electron shell: managed backend, token injection, hardened window | ✅ | CDP probe: no Node in renderer, mic granted, camera denied, nav locked, no orphan on crash |
| 1.9 | Tests + setup scripts + verification report | ✅ | `scripts/test.ps1` all green |

**Measured performance (warm, Ryzen 5 5600H, CPU STT):** Whisper `base.en` about 1.3 s per 5 s utterance, Piper about 0.6 s per sentence, `qwen2.5:3b` starts streaming in under 1 s. Time from the end of speech until ACE starts speaking is about 3 s.

**Not verified automatically:** a live human microphone conversation in the desktop app. The pieces are verified individually (mic permission, recorder logic, STT and TTS on real audio), but someone needs to speak to it for the full loop to be exercised.

**Phase 1 acceptance:** text chat streams from a real local model; history persists across restarts; memories can be created, recalled in context, edited, exported and deleted; speech is transcribed and replies are spoken; speaking can be interrupted; all API calls require the token; and the tests pass.

**Explicitly deferred from Phase 1:** the "Hey ACE" wake word. OpenWakeWord has no stock model for this phrase, so it needs a custom model trained on synthetic data (planned for Phase 2). Phase 1 uses push-to-talk plus a hands-free *continuous conversation* mode.

## Phase 2 — Intelligence & Memory ✅ (v0.2.0, 2026-12-02)

| # | Milestone | State | Evidence |
|---|---|---|---|
| 2.1 | Versioned schema migrations (v1 → v2), idempotent, upgrade existing DBs | ✅ | `test_migrations_idempotent_and_upgrade_v1` |
| 2.2 | Semantic memory: `nomic-embed-text` vectors + FTS5, fused with RRF, keyword fallback, background backfill | ✅ | Live test: "what's my pet's name?" → "My dog is called Bruno"; "what foods should I avoid" → peanut allergy; unrelated → nothing |
| 2.3 | Tool registry (JSON-schema, validated args, timeouts, never crashes the loop) + 6 built-in tools | ✅ | `test_agent.py` |
| 2.4 | Permission manager: risk categories 1–4, per-tool revoke, pause (persisted), taint escalation | ✅ | Unit tests + permissions UI checked in the browser |
| 2.5 | Approvals: deny-by-default, timeout, emergency stop, audit of cancelled attempts | ✅ | 6 approval tests + browser end-to-end check |
| 2.6 | Agent loop: plan → act → verify, bounded steps, results wrapped and verified | ✅ | Live: qwen2.5:3b chose `calculate` and reported the exact product |
| 2.7 | Intent recognition + model routing (code model, provider failover, no-tools fallback) | ✅ | `test_code_intent…`, `test_failover…`, `test_tools_unsupported…` |
| 2.8 | WebSocket event bus with single-use tickets | ✅ | `test_ws_requires_ticket…`; connects in Electron; tickets redacted in logs |
| 2.9 | "Hey ACE" wake word (VAD clips → Whisper tiny.en + hotwords) | ✅* | Live: detected with command extraction; near-misses rejected |
| 2.10 | UI: tool steps, approval tray, STOP, pause, permissions, semantic search, wake toggle | ✅ | vitest (10) + browser and Electron end-to-end checks |

**Design decisions that differ from the original plan:**
- *sqlite-vec → numpy cosine over SQLite BLOBs.* Loading a SQLite extension through aiosqlite is fragile on Windows. At personal scale (thousands of memories) brute force takes milliseconds and needs no native extension.
- *Alembic → a small built-in migration runner.* The schema is tiny and mostly raw SQL (FTS5 and triggers). Migrations are ordered and append-only in `memory/database.py`.
- *Custom OpenWakeWord model → Whisper keyword spotting.* Training a custom OpenWakeWord model needs hours of compute and gigabytes of negative data. Whisper tiny.en with hotwords reached 12/12 detection and 0/16 false positives on synthetic speech and runs entirely locally.

**\* Known limitations:**
- The wake word is validated on synthetic (Piper) speech, not yet on a human voice and room noise. The phrases are configurable (`ACE_WAKE_PHRASES`).
- Semantic recall thresholds were calibrated on a small set of measured cases with `nomic-embed-text`. Inference-style questions (allergy → "what foods should I avoid") sit near the threshold.
- The 3B local model sometimes phrases memories in the third person ("user is allergic…"). The approval card shows the exact text before anything is saved.

## Phase 3 — Computer Control ✅ (v0.3.0, 2026-12-02)

| # | Milestone | State | Evidence |
|---|---|---|---|
| 3.0 | Wake word rework after user feedback ("Ace", Hi/Hello/Hey Ace, chime, follow-up capture) | ✅ | Eval harness 84.4% / 0 false triggers; desktop end-to-end with WAV-as-microphone |
| 3.1 | Scope guard + folder grants (picker, read-only) | ✅ | Traversal, junction, ADS, device-path tests |
| 3.2 | File tools with journal, rollback, Recycle Bin, undo | ✅ | `test_phase3.py` + desktop end-to-end organise → undo |
| 3.3 | Argument-based risk escalation | ✅ | Bulk move / organise apply require approval |
| 3.4 | App launcher (Start Menu, blocklist), windows (list/focus/close) | ✅ | Live Notepad test |
| 3.5 | Keyboard (named window, always asks, blocked combos, Unicode) | ✅ | Unit tests (surrogate pairs, blocked combos) |
| 3.6 | Web search + page reading with SSRF guard | ✅ | 11 SSRF cases blocked; live search and fetch |
| 3.7 | Playwright browser (visible, refs, asks for click/type, request guard) | ✅ | Live open/click; local network refused |
| 3.8 | Tool groups per request; 8k context | ✅ | `test_groups_limit_offered_tools` |
| 3.9 | Global emergency stop hotkey, Files/Activity UI with Undo | ✅ | Desktop end-to-end |

**Not done in Phase 3 (moved later):** clipboard tools and screenshots go with Vision (Phase 4), where screen understanding needs them. Mouse-coordinate automation is deliberately omitted: it's unreliable without screen understanding, and keyboard + window + browser-element control covers the safer cases.

**Known limitations:**
- Wake-word accuracy is measured on synthetic voices. A bare "Ace" from two of the six voices was often misheard ("Peace", "Yes"); "Hey/Hi Ace" is more robust. Real-voice numbers still need the user's feedback (System → Wake diagnostics).
- On this 8 GB laptop, apps can be slow to start or close under memory pressure. ACE reports "not confirmed" instead of claiming success.
- DuckDuckGo may rate-limit; ACE reports it and never works around it.
- A 3B model sometimes picks a suboptimal tool. Approvals and verification catch the consequential cases.

## Phase 4 — Vision & Spatial ⬜
Webcam (explicit activation and visible indicator), MediaPipe Tasks (web) hand landmarks, One-Euro filter smoothing, gesture state machines (pinch with hysteresis, drag, two-hand scale, swipe, open-palm pause), calibration, debug overlay, R3F spatial workspace, OCR (Tesseract / RapidOCR), screen understanding with a local VLM (e.g. `moondream` / `qwen2.5vl` via Ollama).

## Phase 5 — Personal & Developer ⬜
Tasks and reminders (local), calendar (ICS / Google Calendar API through OAuth), email via the Gmail API with OAuth (drafts only, sending needs confirmation), research with citations, PDF analysis, Git assistant, sandboxed code execution.

## Phase 6 — System & Environment ⬜
psutil / NVML / LibreHardwareMonitor metrics, anomaly alerts, MQTT, Home Assistant REST/WebSocket, ESP32 examples.

## Phase 7 — Mobile & Expansion ⬜
Flutter companion over an authenticated LAN/tunnel API, push notifications (ntfy, which is free and self-hostable), AR abstraction for the spatial layer.
