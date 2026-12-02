# A.C.E. Architecture

## 1. Layers

```
USER INPUT        mic · keyboard · mouse · webcam · (mobile)
      │
PERCEPTION        STT (faster-whisper) · wake word (whisper tiny) · hand tracking* · vision*
      │
INTELLIGENCE      Orchestrator (agent loop) · intent · model router · provider abstraction · context builder
      │
CORE SERVICES     Memory (hybrid) · Tool registry · Permission manager · Approvals · Event bus · Audit · Scheduler*
      │
EXECUTION         Files (scoped, journaled) · Apps/windows · Keyboard · Web · Browser (Playwright) · Integrations*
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

## 3b. Agent loop (Phase 2)

```
user text ─► intent (deterministic) ─► memory command? ─► MemoryService (verified write)
                    │
                    ▼
     context: persona + core/recalled memories (hybrid) + history
                    │
                    ▼
        ┌─► router picks provider/model ─► stream ─► text deltas ─► UI / TTS
        │                                    │
        │                               tool calls
        │                                    ▼
        │   registry.parse_args ─► PermissionManager.evaluate(tool, tainted)
        │          │ ALLOW            │ CONFIRM                 │ DENY
        │          │                  ▼                         │
        │          │      ApprovalBroker (deny by default,      │
        │          │      timeout, emergency stop)              │
        │          ▼                  ▼                         ▼
        │      registry.execute (timeout, contained) ─► audit ─► verified result
        │                                    │  (untrusted ⇒ taint run)
        └──────── tool message back to model ◄┘   (≤ ACE_MAX_TOOL_STEPS; last step: no tools)
```

| Module | Responsibility |
|---|---|
| `brain/intent.py` | Deterministic intent: memory commands, code vs general |
| `brain/router.py` | Model choice (code specialist), failover order |
| `tools/` | `Tool` contract, registry, built-ins |
| `security/permissions.py` | Policy over risk categories, revocation, pause, taint |
| `security/approvals.py` | Human-in-the-loop approvals |
| `security/tickets.py` | Single-use WebSocket tickets |
| `memory/service.py` | Single write path for memories, hybrid recall, index |
| `memory/embeddings.py` | Local embeddings (Ollama) |
| `core/events.py` | In-process pub/sub → `/api/ws` |
| `voice/wake.py` | Name-based wake matching ("Ace", greeting-gated variants) over Whisper tiny transcripts |
| `system/paths.py` | Filesystem scope guard (grants, traversal/junction/ADS/device defences) |
| `system/files.py` | File operations, journal, rollback, undo, organise plan |
| `system/desktop.py` | Start Menu app index + blocklist, windows (user32), keyboard (SendInput) |
| `system/web.py` | Search, page reading, SSRF guard |
| `system/browser.py` | Playwright in a dedicated thread, element refs, request guard |
| `tools/builtin/computer.py` | The 26 Phase 3 tools (groups: files, apps, keyboard, web, browser) |

## 4. Data model (SQLite)

```
conversations(id, title, created_at, updated_at)
messages(id, conversation_id→conversations, role, content, provider, model, created_at)
memories(id, content, category, source, importance, created_at, updated_at, expires_at)
memories_fts  (FTS5 external-content index over memories.content, kept in sync by triggers)
audit_log(id, ts, actor, action, target, risk, outcome, detail)
memory_vectors(memory_id→memories, model, dim, vector BLOB float32, updated_at)     -- v0.2
messages_fts  (FTS5 over messages.content)                                         -- migration v2
tool_permissions(tool, enabled, updated_at)                                        -- v0.2
app_state(key, value)            -- e.g. automation_paused                         -- v0.2
granted_folders(id, path, writable, created_at)                                    -- v0.3
file_ops(id, batch, op, src, dst, status, created_at)    -- undo journal         -- v0.3
schema_meta(key='version', value)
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
