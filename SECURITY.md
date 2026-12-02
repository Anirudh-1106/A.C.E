# A.C.E. Security & Privacy

## Threat model

| Threat | Mitigation |
|---|---|
| Other local processes or web pages calling the backend | Binds to `127.0.0.1` only. Every `/api` route requires a per-launch random bearer token, compared in constant time. The `Host` header is checked to block DNS rebinding. CORS is disabled because the UI is same-origin. |
| Token theft by renderer-side script injection | The token is never given to renderer JavaScript. Electron main injects it into backend-bound requests, and the Vite dev proxy does the same in development. |
| Script injection in the UI | Markdown renders without raw HTML, Content-Security-Policy is applied, and the Electron renderer runs sandboxed with `contextIsolation`, no `nodeIntegration`, navigation locked and external links opened only for `https:` after validation. |
| Secret leakage | API keys only live in `backend/.env` (gitignored) as `SecretStr`. The API reports only "configured: yes/no", and the log formatter redacts key- and token-like strings. |
| Prompt injection (web/docs/email) | Tool results marked `untrusted` are wrapped in `<untrusted_content>` with an instruction to treat them as data. They **taint the run**, and from then on every action above read-only needs explicit approval. Permission decisions use only trusted state (tool metadata, user settings, taint flag), never model or retrieved text. *(Implemented in v0.2.0; tested by `test_untrusted_result_taints_run_and_forces_confirmation`.)* |
| Model-initiated harmful actions | The brain cannot execute anything. Every call goes registry (schema validation) → permission manager → approval broker (deny-by-default, timeout) → executor (timeout, exceptions contained) → audit. Unknown tools and invalid arguments are rejected and reported to the model. *(v0.2.0)* |
| Runaway agent | Tool steps are bounded (`ACE_MAX_TOOL_STEPS`), and the last step must answer without tools. The emergency stop cancels every run and denies every pending action. "Pause all automation" persists across restarts. |
| Event socket abuse | `/api/ws` accepts only a single-use ticket (30 s TTL) issued to an authenticated client. The API token never appears in a URL, and tickets are redacted from logs. The Host check applies to sockets too. |
| Always-on microphone (wake word) | Off by default and never auto-enabled. While on, a visible **HEY ACE** indicator shows. Only VAD-detected speech clips (≤ 6 s) are checked, locally, and no transcript is returned or stored unless the wake phrase matched. |
| Abuse through oversized input | Pydantic length limits, plus caps on upload size and audio duration. |
| Unwanted recording | Microphone and camera start only on explicit user action, with a visible indicator. Audio is processed in memory and never written to disk. |

## Action risk categories

| Cat | Kind | Policy |
|---|---|---|
| 1 | Read-only (search files, read docs, system info) | Automatic when the scope is granted |
| 2 | Reversible (open app, create folder, staged moves) | Automatic within granted scope, logged, undoable |
| 3 | Sensitive (send email, submit form, install, change settings) | Explicit confirmation every time |
| 4 | Destructive/high-risk (delete, format, purchases, security settings, unrestricted shell) | Confirmation plus extra safeguard, or refused |

## Tool inventory (v0.2.0)

| Tool | Category | Policy |
|---|---|---|
| `get_current_datetime` | 1 read-only | automatic |
| `calculate` | 1 read-only | automatic (AST whitelist, no `eval`) |
| `search_memory` | 1 read-only | automatic |
| `search_conversations` | 1 read-only | automatic; results are **untrusted** (taint the run) |
| `save_memory` | 2 reversible | **always asks** (personal data is stored only with consent) |
| `forget_memory` | 3 sensitive | asks; deletion is verified |

## Data handling

- All data is stored in a single SQLite file in the user data directory.
- Long-term memories are created only explicitly (by the user, or by an ACE suggestion the user approves from Phase 2), and they can be exported and deleted.
- The audit log records actions (who, what, risk, outcome) but not message content.

## Reporting

This is a personal project. Record security issues in the repository's issue tracker or fix them directly, and add a CHANGELOG entry.
