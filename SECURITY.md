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

## Computer control (v0.3.0)

| Threat | Mitigation |
|---|---|
| File access beyond what the user intended | File tools work **only inside folders the user granted** (System → Files, with a native folder picker in the desktop app). Every path is fully resolved (`..`, symlinks and **junctions** followed) and then checked against the grants. NTFS alternate data streams, `\\?\`, `\\.\` and UNC (`\\server\share`) paths and reserved device names are rejected. Drive roots, the whole user profile, Windows/Program Files/ProgramData/AppData and ACE's own data folder **cannot be granted**. Grants can be read-only. *(Junction escape and traversal tested in `test_phase3.py`.)* |
| Data loss | Nothing is ever overwritten. Multi-file moves are validated up front, and if one fails midway the completed moves are **rolled back**. Deletion goes to the **Recycle Bin** only (there is no permanent delete) and always asks. Every change is journaled in batches and can be **undone** from System → Files or by asking ACE. |
| Bulk changes by a confused model | Risk escalates with the arguments: moving more than 3 items, or applying a folder organisation, needs approval even though a single move doesn't. |
| Launching dangerous programs | Apps launch only from the Start Menu index plus a few built-ins, through ShellExecute (no command strings). Shells, terminals, interpreters, installers, uninstallers and registry/policy/disk tools are excluded by name and can never be launched. |
| Keyboard/window takeover | `type_text`/`press_keys` always ask, target a **named window that is focused immediately before input**, and refuse ACE's own window. System shortcuts (Ctrl+Alt+Del, Win+R, Win+L, Alt+F4, Shift+Del…) are blocked. Closing windows asks first, since there could be unsaved work. Keyboard tools can be removed entirely with `ACE_ALLOW_KEYBOARD_CONTROL=false`. |
| SSRF / local network pivot | Web tools and the automation browser resolve every host and refuse loopback, private, link-local (including `169.254.169.254` cloud metadata), multicast and reserved addresses, `.local`/`.internal` names and URLs with embedded credentials. Redirects are re-checked at every hop. The browser checks **every request a page makes**, not just the first URL. |
| Web content attacking the agent | Search results, pages, browser text, file contents, folder listings and window titles are **untrusted**, so reading them taints the run and every later change needs approval. ACE never types into password fields and never bypasses CAPTCHAs or logins: the browser is visible so the user can do those steps. |
| Runaway automation | **Global emergency stop: Ctrl+Alt+Esc** works even when ACE isn't focused (desktop app), alongside the STOP button and Esc. |

## Tool inventory (v0.3.0)

| Tool | Category | Policy |
|---|---|---|
| `get_current_datetime` | 1 read-only | automatic |
| `calculate` | 1 read-only | automatic (AST whitelist, no `eval`) |
| `search_memory` | 1 read-only | automatic |
| `search_conversations` | 1 read-only | automatic; results are **untrusted** (taint the run) |
| `save_memory` | 2 reversible | **always asks** (personal data is stored only with consent) |
| `forget_memory` | 3 sensitive | asks; deletion is verified |
| `list_granted_folders`, `list_folder`, `search_files`, `read_text_file` | 1 | automatic inside grants; contents **untrusted** |
| `create_folder`, `copy_file`, `create_text_file`, `move_files` (≤3), `open_folder`, `undo_last_file_change` | 2 | automatic within grants (asks when tainted) |
| `move_files` (>3 items), `organize_folder` (apply) | 2→3 | **asks** (risk escalation) |
| `delete_files` | 3 | **asks**; Recycle Bin only |
| `open_application`, `focus_window`, `open_url` | 2 | automatic (asks when tainted) |
| `list_windows` | 1 | automatic; titles untrusted |
| `close_window`, `type_text`, `press_keys` | 3 | **asks** |
| `web_search`, `read_webpage`, `browser_read` | 1 | automatic; content **untrusted** |
| `browser_open` | 2 | visible browser; SSRF-guarded |
| `browser_click`, `browser_type` | 3 | **asks**; never password fields |

## Data handling

- All data is stored in a single SQLite file in the user data directory.
- Long-term memories are created only explicitly (by the user, or by an ACE suggestion the user approves from Phase 2), and they can be exported and deleted.
- The audit log records actions (who, what, risk, outcome) but not message content.

## Reporting

This is a personal project. Record security issues in the repository's issue tracker or fix them directly, and add a CHANGELOG entry.
