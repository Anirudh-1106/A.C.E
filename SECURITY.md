# A.C.E. Security & Privacy

## Threat model

| Threat | Mitigation |
|---|---|
| Other local processes or web pages calling the backend | Binds to `127.0.0.1` only. Every `/api` route requires a per-launch random bearer token, compared in constant time. The `Host` header is checked to block DNS rebinding. CORS is disabled because the UI is same-origin. |
| Token theft by renderer-side script injection | The token is never given to renderer JavaScript. Electron main injects it into backend-bound requests, and the Vite dev proxy does the same in development. |
| Script injection in the UI | Markdown renders without raw HTML, Content-Security-Policy is applied, and the Electron renderer runs sandboxed with `contextIsolation`, no `nodeIntegration`, navigation locked and external links opened only for `https:` after validation. |
| Secret leakage | API keys only live in `backend/.env` (gitignored) as `SecretStr`. The API reports only "configured: yes/no", and the log formatter redacts key- and token-like strings. |
| Prompt injection (web/docs/email) | Retrieved content is wrapped as untrusted data, cannot change permissions, and tool calls proposed while untrusted content is in context need confirmation from Category 2 upward (Phase 2+). |
| Model-initiated harmful actions | The brain cannot execute anything. Actions go through tool registry → permission manager → executor, and all of them are audited (Phase 2+). |
| Abuse through oversized input | Pydantic length limits, plus caps on upload size and audio duration. |
| Unwanted recording | Microphone and camera start only on explicit user action, with a visible indicator. Audio is processed in memory and never written to disk. |

## Action risk categories

| Cat | Kind | Policy |
|---|---|---|
| 1 | Read-only (search files, read docs, system info) | Automatic when the scope is granted |
| 2 | Reversible (open app, create folder, staged moves) | Automatic within granted scope, logged, undoable |
| 3 | Sensitive (send email, submit form, install, change settings) | Explicit confirmation every time |
| 4 | Destructive/high-risk (delete, format, purchases, security settings, unrestricted shell) | Confirmation plus extra safeguard, or refused |

## Data handling

- All data is stored in a single SQLite file in the user data directory.
- Long-term memories are created only explicitly (by the user, or by an ACE suggestion the user approves from Phase 2), and they can be exported and deleted.
- The audit log records actions (who, what, risk, outcome) but not message content.

## Reporting

This is a personal project. Record security issues in the repository's issue tracker or fix them directly, and add a CHANGELOG entry.
