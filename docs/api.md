# A.C.E. HTTP API (v0.3.0)

Base URL: `http://127.0.0.1:<port>/api` (desktop: random port, dev: `8765`).
Interactive schema: `GET /api/docs` (requires the token, like every route except health).

## Authentication

Every route except `GET /api/health` requires:

```
Authorization: Bearer <per-launch token>
```

The `Host` header must be `127.0.0.1`, `localhost` or `[::1]`, otherwise the response is `403 forbidden_host`.

## Errors

All errors share one shape:

```json
{ "error": { "code": "provider_unavailable", "message": "Cannot reach Ollama at ..." } }
```

| HTTP | code | Meaning |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong token |
| 403 | `forbidden_host` | Host header is not loopback |
| 404 | `not_found` | Unknown conversation/memory |
| 422 | `validation_failed` | Bad input (limits, types, missing confirmation) |
| 502 | `provider_error` | Model or voice engine failed mid-request |
| 503 | `provider_unavailable` | Model/voice engine not running or not installed |

## System

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness: `{"status":"ok","version":"0.1.0"}` (public) |
| GET | `/status` | Active provider health, voice engine state, memory count |
| GET | `/providers` | All providers with availability and installed models |
| POST | `/providers/select` | `{"provider":"ollama"\|"openai_compat","model":"qwen2.5:3b"}` (audited) |
| GET | `/audit?limit=100` | Recent audit entries (no message content) |

## Chat

### `POST /chat/stream`

Request: `{"message": "string (1..8000)", "conversation_id": 12}`. Omit `conversation_id` to start a new conversation.

Response: `application/x-ndjson`, one JSON event per line:

| Event | Fields | When |
|---|---|---|
| `memory_saved` | `memory{id,content,category}` | The message was an explicit "remember that …" command and the write was verified |
| `start` | `conversation_id, user_message_id, provider, model, intent, route, recalled_memory_ids[], tools[], tool_groups[]` | Before generation (only the tools for the detected groups are offered) |
| `notice` | `message` | Failover to another provider, or the model can't use tools |
| `delta` | `text` | Each streamed text fragment |
| `tool_call` | `call_id, tool, args, risk, risk_label, summary` | The model requested a tool (validated) |
| `approval_required` | `call_id, tool, action{id,summary,risk,reason,…}` | The run is paused until `POST /actions/{id}` |
| `approval_resolved` | `call_id, action_id, approved, reason` | `approved`, `denied`, `timeout`, `emergency_stop` |
| `tool_result` | `call_id, tool, ok, outcome, summary, data?` | `outcome`: `executed`, `denied`, `invalid_args`, `unknown_tool` |
| `done` | `message_id, status, conversation_id` | Generation completed |
| `error` | `code, message, message_id` | The provider failed. The reply is saved with `status:"error"` |

**Cancellation:** abort the HTTP request. The partial reply is saved with `status:"interrupted"`.

### Conversations

| Method | Path | Description |
|---|---|---|
| GET | `/conversations?limit=50&offset=0` | Most recently updated first |
| GET | `/conversations/{id}` | Conversation with all messages |
| PATCH | `/conversations/{id}` | `{"title": "..."}` |
| DELETE | `/conversations/{id}` | Deletes the conversation and its messages (audited, risk 2) |

Message `status`: `complete` · `interrupted` · `error`. Tool records are stored as `role: "tool"` messages (JSON content) and are never sent back to the model as history.

## Agent control

| Method | Path | Description |
|---|---|---|
| GET | `/actions/pending` | Actions awaiting the user's decision |
| POST | `/actions/{id}` | `{"approve": true\|false}` (audited). 404 if expired or already decided |
| GET | `/tools` | Tools with risk category, `always_confirm`, `enabled` |
| PUT | `/tools/{name}` | `{"enabled": bool}`: grant or revoke a tool (audited, persisted) |
| GET | `/control` | `{paused, active_runs, pending_actions, tools_enabled}` |
| POST | `/control/pause` | `{"paused": bool}`: pause all automation (persisted). Pausing also denies pending actions |
| POST | `/control/stop` | **Emergency stop**: cancel all generations and deny all pending actions |

## Files (Phase 3)

| Method | Path | Description |
|---|---|---|
| GET | `/files/grants` | Granted folders `{id, path, writable, exists}` |
| POST | `/files/grants` | `{"path", "writable"}`. Validated: no drive roots, system folders, user-profile root or ACE data (422 `out_of_scope`) |
| DELETE | `/files/grants/{id}` | Revoke (audited) |
| GET | `/files/history?limit=` | File-change batches `{batch, at, status, undoable, ops[]}` |
| POST | `/files/history/{batch}/undo` | Reverse a batch (moves back, created items to the Recycle Bin, empty folders removed) |
| GET | `/files/apps` | Applications ACE may launch (Start Menu minus blocked categories) |

## Live events (WebSocket)

1. `POST /ws-ticket` (authenticated) → `{"ticket", "expires_in": 30}`
2. Connect `ws://127.0.0.1:<port>/api/ws?ticket=<ticket>`. The ticket is single-use; a bad ticket or Host gets close code 4401 or 4403.
3. The first message is `{"type":"hello","paused","pending":[…]}`, followed by events:

| Event | Fields |
|---|---|
| `action.pending` / `action.resolved` | `action` / `id, approved, reason` |
| `memory.changed` | `action` (`create`, `update`, `delete`, `delete_all`), `id` |
| `permissions.changed` | `tool, enabled` |
| `automation.paused` | `paused` |
| `control.stopped` | `cancelled, denied` |
| `provider.changed` | `provider, model` |

## Memory

| Method | Path | Description |
|---|---|---|
| GET | `/memories?category=&q=` | List non-expired memories |
| POST | `/memories` | `{"content","category","importance":1-5,"expires_at"?}` → 201 |
| PATCH | `/memories/{id}` | Partial update. `expires_at: null` clears expiry |
| DELETE | `/memories/{id}` | 204 |
| DELETE | `/memories?confirm=DELETE_ALL` | Deletes everything. The confirm token is required (risk 4) |
| GET | `/memories/export` | JSON download, format `ace-memories/v1` |
| GET | `/memories/search?q=&limit=` | Hybrid semantic + keyword recall, with `score`, `similarity` and `keyword` |
| GET | `/memories/index` | Semantic index status `{enabled, model, indexed, total, error}` |
| POST | `/memories/index/rebuild` | Embed memories that have no vector yet |

Categories: `preference`, `personal`, `project`, `fact`, `other`. Importance 5 memories are always included in context. Other memories are recalled by relevance.

## Voice

| Method | Path | Description |
|---|---|---|
| POST | `/voice/transcribe` | multipart `audio` (webm/ogg/wav/mp3, ≤ 15 MB) → `{text, language, duration_s, processing_ms}` |
| POST | `/voice/speak` | `{"text" (≤1200), "voice"?, "speed" 0.5-2, "volume" 0-2}` → `audio/wav` |
| GET | `/voice/voices` | Installed Piper voices |
| POST | `/voice/warmup` | Preload the Whisper model |
| POST | `/voice/wake` | multipart `audio` (≤ 512 KB WAV clip) → `{detected, command}`. Never returns a transcript unless the wake phrase was detected |
| POST | `/voice/wake/warmup` | Preload the wake-word model |

Audio is processed in memory and never written to disk.
