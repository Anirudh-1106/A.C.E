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

## Phase 2 — Intelligence & Memory ⬜
Semantic memory (sqlite-vec + `nomic-embed-text` via Ollama), memory suggestions that require approval, tool registry with JSON-schema tools, permission manager (risk categories 1–4), intent recognition, planner/executor loop with verification, model routing, WebSocket event bus, custom "Hey ACE" wake word, Alembic migrations.

## Phase 3 — Computer Control ⬜
App launcher (allow-listed), file operations scoped to granted directories, with a staging and undo log for moves, window management, clipboard, screenshots, Playwright browser automation, an execution history UI, and an emergency stop (global hotkey).

## Phase 4 — Vision & Spatial ⬜
Webcam (explicit activation and visible indicator), MediaPipe Tasks (web) hand landmarks, One-Euro filter smoothing, gesture state machines (pinch with hysteresis, drag, two-hand scale, swipe, open-palm pause), calibration, debug overlay, R3F spatial workspace, OCR (Tesseract / RapidOCR), screen understanding with a local VLM (e.g. `moondream` / `qwen2.5vl` via Ollama).

## Phase 5 — Personal & Developer ⬜
Tasks and reminders (local), calendar (ICS / Google Calendar API through OAuth), email via the Gmail API with OAuth (drafts only, sending needs confirmation), research with citations, PDF analysis, Git assistant, sandboxed code execution.

## Phase 6 — System & Environment ⬜
psutil / NVML / LibreHardwareMonitor metrics, anomaly alerts, MQTT, Home Assistant REST/WebSocket, ESP32 examples.

## Phase 7 — Mobile & Expansion ⬜
Flutter companion over an authenticated LAN/tunnel API, push notifications (ntfy, which is free and self-hostable), AR abstraction for the spatial layer.
