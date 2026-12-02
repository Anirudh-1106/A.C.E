# A.C.E. — Advanced Cognitive Entity

> **Understand. Think. Execute. Verify.**
> Activation phrase: *"Hey ACE."*

## Abstract

A.C.E. (Advanced Cognitive Entity) is a modular, privacy-first personal AI assistant for the Windows desktop. It is designed as a central intelligence layer for the user's digital environment rather than a conventional chatbot. ACE understands natural language through voice and text, keeps persistent memory that the user controls, and plans multi-step tasks. It carries out those tasks only through a permission-checked tool layer and verifies each result before reporting success.

The system is built entirely on free and open-source technology. Local models are the default: Ollama for language reasoning, faster-whisper for speech recognition and Piper for neural speech synthesis. Free cloud tiers are optional. Personal data stays on the user's machine unless the user explicitly configures otherwise.

ACE follows a layered architecture of **Perception → Central Intelligence → Core Services → Execution → Output**. Every consequential action passes through a permission manager and is recorded in an audit log. Actions fall into four risk categories (read-only, reversible, sensitive and destructive). Sensitive and destructive actions always require explicit human confirmation, and content retrieved from the web or from documents is treated as untrusted input that can never raise its own privileges.

The long-term roadmap has 17 feature modules: voice intelligence, a central reasoning engine, memory, computer vision, desktop and browser control, task automation, personal and communication management, developer and research assistance, system monitoring, smart-home integration, security and privacy, proactive intelligence, a mobile companion, and **Spatial Intelligence**. Spatial Intelligence is a webcam-driven, gesture-controlled holographic-style workspace that uses MediaPipe hand tracking with smoothed landmarks, hysteresis-based gesture state machines and user calibration. ACE is developed incrementally, one verified phase at a time. A feature is marked complete only when it works and is tested.

---

## Status

| Phase | Scope | State |
|---|---|---|
| 1 — Core Foundation | Backend, frontend, desktop shell, LLM provider abstraction, text + voice conversation, basic persistent memory | **✅ Complete (v0.1.0)** |
| 2 — Intelligence & Memory | Semantic memory, tools + permission manager, approvals, routing, events, "Hey ACE" | **✅ Complete (v0.2.0)** |
| 3 — Computer Control | Scoped files with undo, apps/windows, keyboard, web, Playwright browser, global stop | **✅ Complete (v0.3.0)** |
| 4 — Vision & Spatial | Screen understanding, OCR, webcam, MediaPipe hand tracking, gestures, 3D workspace | **Next** |
| 5 — Personal & Developer | Calendar, reminders, email, research, coding assistant | Planned |
| 6 — System & Environment | Hardware monitoring, MQTT, Home Assistant | Planned |
| 7 — Mobile & Expansion | Flutter companion, AR groundwork | Planned |

See [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) for the detailed milestone plan and [CHANGELOG.md](CHANGELOG.md) for verified progress.

## Technology (free and open source)

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy (async) + SQLite |
| LLM | Ollama (local, default `qwen2.5:3b`) · any OpenAI-compatible endpoint (Groq / OpenRouter / Gemini free tiers) |
| Speech-to-text | faster-whisper (local, CPU int8); wake word via Whisper tiny.en |
| Semantic memory | nomic-embed-text (Ollama) + SQLite FTS5, hybrid recall |
| Text-to-speech | Piper (local neural TTS), browser speech synthesis as fallback |
| Frontend | React, TypeScript, Vite, Tailwind CSS |
| Desktop shell | Electron (context-isolated, sandboxed renderer) |
| Future | MediaPipe, Three.js / React Three Fiber, Playwright, sqlite-vec, MQTT, Flutter |

## Repository layout

```
A.C.E/
├── backend/     FastAPI service (brain, memory, voice, security, api)
├── frontend/    React + TypeScript UI
├── desktop/     Electron shell that manages the backend process
├── docs/        Architecture, API, security, development docs
└── scripts/     Setup and developer scripts
```

## Quick start

Full instructions are in [docs/development.md](docs/development.md).

```powershell
# 1. One-time setup (venv, Python + Node deps, Piper voice)
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

# 2. Make sure Ollama is running and has a model
ollama pull qwen2.5:3b

# 3a. Run as a desktop app
cd desktop; npm start

# 3b. …or run backend + frontend separately for development
powershell -File scripts\dev.ps1

# Run all checks
powershell -File scripts\test.ps1 -Integration
```

### Using ACE

| Action | How |
|---|---|
| Talk | Click the core orb or mic (or press **Ctrl+Space**), speak, then pause. ACE detects the end of speech |
| Interrupt | Click the orb while ACE is speaking or thinking, or press **Esc** (stops mic, speech and generation) |
| Hands-free | Turn on **HANDS-FREE**: ACE listens again after every spoken reply |
| Remember something | Say or type "remember that …", or use the **Memory** panel |
| Switch model | Click **MODEL** in the top bar (local Ollama or a configured cloud endpoint) |
| Wake word | Turn on **WAKE**, say **"Ace"** (or "Hey/Hi/Hello Ace"), wait for the chime, then ask. Or say it in one breath: "Ace, what time is it?" |
| Let ACE use your files | **System → Files → Grant a folder…** ACE can't see anything you haven't granted. Every change can be undone there |
| Computer tasks | "Organise my Downloads folder", "Open Spotify", "Search the web for …", "Type 'hello' into Notepad" (asks first) |
| Approve actions | Changes to your data appear as an **Approval required** card. Nothing runs until you approve |
| Emergency stop | **STOP** button, **Esc**, or **Ctrl+Alt+Esc from anywhere**: cancels generation, speech, microphone and every pending action |
| Permissions | **System → Permissions**: turn individual tools off, or pause all automation |

## Documentation

- [ARCHITECTURE.md](docs/architecture.md): layers, modules, data flow and the 17-module dependency graph
- [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md): milestones and acceptance criteria
- [API_DOCUMENTATION.md](docs/api.md): HTTP API contracts
- [SECURITY.md](SECURITY.md): threat model and execution policy
- [CHANGELOG.md](CHANGELOG.md): verified changes

## Privacy principles

1. Microphone and camera are activated only by explicit user action and are always visibly indicated.
2. ACE does not store every conversation as long-term memory. Long-term memories are created explicitly and can be viewed, edited, exported and deleted.
3. API keys live only in the backend's environment and are never sent to the UI or written to logs.
4. Local processing is the default. Cloud providers are opt-in.
