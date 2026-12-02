# A.C.E. Architecture

## 1. Layers

```
USER INPUT        mic · keyboard · mouse · webcam · (mobile)
      │
PERCEPTION        STT (faster-whisper) · wake word* · hand tracking* · vision*
      │
INTELLIGENCE      Orchestrator · provider abstraction · context builder · planner* · intent*
      │
CORE SERVICES     Memory · Tool registry* · Permission manager · Scheduler* · Audit log
      │
EXECUTION         Desktop* · Browser* · Files* · Terminal* · Integrations*
      │
OUTPUT            TTS (Piper) · Desktop UI · Notifications* · Spatial workspace*
```
`*` = later phases. The layers communicate only through typed interfaces (Python protocols / Pydantic models / HTTP contracts).

### Hard rules

1. **The brain never executes anything itself.** It can only *request* a tool call. Each request goes through the permission manager and then the tool executor, and the executor's verified result goes back to the brain.
2. **Untrusted content is data, never instructions.** Web pages, documents, emails and tool output are wrapped and labelled before they reach the model, and they can never grant permissions.
3. **The frontend never talks to AI providers** and never holds secrets. It only talks to the local backend.

## 2. Process model

```
┌────────────── Electron main (Node) ──────────────┐
│ • generates per-launch API token (32 random bytes)│
│ • spawns backend (127.0.0.1, random free port)    │
│ • injects Authorization header into requests to   │
│   the backend only, so the renderer never sees it │
│ • sandboxed, context-isolated BrowserWindow       │
└───────────┬───────────────────────────────────────┘
            │ http://127.0.0.1:<port>  (same origin)
┌───────────▼──────────── FastAPI backend ──────────┐
│ serves built UI + /api/*; token-guarded; host-    │
│ header checked; SQLite in user data dir           │
└───────────┬───────────────────────────────────────┘
            │ http://127.0.0.1:11434
        Ollama (local LLM)        (optional) cloud OpenAI-compatible API
```

In development, Vite (`localhost:5173`) proxies `/api` to the backend and adds the token from `data/runtime/api_token`. The token stays out of the browser in development too.

## 3. Backend modules (Phase 1)

| Module | Responsibility |
|---|---|
| `core/config.py` | Typed settings from env / `.env` (`ACE_*`). Secrets are `SecretStr`. |
| `core/logging.py` | Structured JSON logs with a redaction filter for keys/tokens. |
| `core/security.py` | Token auth dependency (constant-time compare), trusted-host enforcement. |
| `core/errors.py` | `AceError` hierarchy → consistent JSON error responses. |
| `brain/providers/` | `LLMProvider` protocol, Ollama and OpenAI-compatible implementations, registry. |
| `brain/orchestrator.py` | Builds context (persona + memories + recent history), streams replies, persists. |
| `memory/` | SQLAlchemy models, repositories, FTS5 keyword recall. |
| `voice/` | STT (faster-whisper, lazy-loaded) and TTS (Piper, lazy-loaded). |
| `security/audit.py` | Append-only audit log of consequential actions. |
| `api/` | HTTP routers (health, chat, conversations, memories, voice, system). |

## 4. Data model (SQLite)

```
conversations(id, title, created_at, updated_at)
messages(id, conversation_id→conversations, role, content, provider, model, created_at)
memories(id, content, category, source, importance, created_at, updated_at, expires_at)
memories_fts  (FTS5 external-content index over memories.content, kept in sync by triggers)
audit_log(id, ts, actor, action, target, risk, outcome, detail)
```

Conversation history (short-term memory) is separate from **long-term memories**. Only memories the user creates or approves are injected into future prompts.

## 5. Feature module dependency graph

```mermaid
graph TD
  F14[14 Security & Privacy] --> F02
  F02[02 Brain] --> F03[03 Memory]
  F02 --> F01[01 Voice]
  F14 --> F05[05 Desktop Control]
  F02 --> F05
  F05 --> F07[07 Task Automation]
  F02 --> F07
  F02 --> F06[06 Browser]
  F14 --> F06
  F06 --> F11[11 Research]
  F03 --> F11
  F02 --> F04[04 Vision]
  F04 --> F17[17 Spatial Intelligence]
  F01 --> F17
  F07 --> F08[08 Personal Manager]
  F03 --> F08
  F08 --> F15[15 Proactive]
  F12[12 System Intelligence] --> F15
  F14 --> F09[09 Communication]
  F02 --> F09
  F05 --> F10[10 Developer]
  F03 --> F10
  F14 --> F13[13 Smart Environment]
  F07 --> F13
  F02 --> F16[16 Mobile Companion]
  F14 --> F16
  F15 --> F16
```

Critical path: **14 → 02 → 03 → 05/07 → everything else.** Security and the brain come first because every other module routes through them.
