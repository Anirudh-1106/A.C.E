# A.C.E. HTTP API (v0.1.0)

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
| `start` | `conversation_id, user_message_id, provider, model, recalled_memory_ids[]` | Before generation |
| `delta` | `text` | Each streamed text fragment |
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

Message `status`: `complete` · `interrupted` · `error`.

## Memory

| Method | Path | Description |
|---|---|---|
| GET | `/memories?category=&q=` | List non-expired memories |
| POST | `/memories` | `{"content","category","importance":1-5,"expires_at"?}` → 201 |
| PATCH | `/memories/{id}` | Partial update. `expires_at: null` clears expiry |
| DELETE | `/memories/{id}` | 204 |
| DELETE | `/memories?confirm=DELETE_ALL` | Deletes everything. The confirm token is required (risk 4) |
| GET | `/memories/export` | JSON download, format `ace-memories/v1` |

Categories: `preference`, `personal`, `project`, `fact`, `other`. Importance 5 memories are always included in context. Other memories are recalled by relevance.

## Voice

| Method | Path | Description |
|---|---|---|
| POST | `/voice/transcribe` | multipart `audio` (webm/ogg/wav/mp3, ≤ 15 MB) → `{text, language, duration_s, processing_ms}` |
| POST | `/voice/speak` | `{"text" (≤1200), "voice"?, "speed" 0.5-2, "volume" 0-2}` → `audio/wav` |
| GET | `/voice/voices` | Installed Piper voices |
| POST | `/voice/warmup` | Preload the Whisper model |

Audio is processed in memory and never written to disk.
