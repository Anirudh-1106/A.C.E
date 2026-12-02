# Developing A.C.E.

## Requirements

| Tool | Version used | Notes |
|---|---|---|
| Windows | 10/11 | Primary platform |
| Python | 3.11+ (3.12.7 verified) | Backend venv in `backend/.venv` |
| Node.js | 20+ (22.12 verified) | Frontend + Electron |
| Ollama | 0.4+ | Local LLM runtime, https://ollama.com |
| RAM | 8 GB minimum | Whisper and Piper load lazily to stay within budget |

## Setup

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

This creates the venv, installs the pinned dependencies, copies `backend/.env.example` to `backend/.env`, downloads the Piper voice, builds the UI, installs Electron and pulls `qwen2.5:3b` if needed.

## Running

| Mode | Command | Notes |
|---|---|---|
| Desktop app | `cd desktop; npm start` | Spawns the backend on a random port with a fresh token |
| Desktop + devtools | `cd desktop; npm run dev` | Enables the menu and DevTools |
| Browser dev (hot reload) | `scripts\dev.ps1` → http://127.0.0.1:5173 | Backend on 8765. The Vite proxy injects the token |
| Backend only | `cd backend; .venv\Scripts\python -m app` | API docs at `/api/docs` (need the token) |

The first voice request loads Whisper (about 4 s, and the first run downloads about 140 MB). After that, transcription takes about 1.3 s for a 5 s utterance on the Ryzen 5 5600H.

## Tests

```powershell
scripts\test.ps1               # unit tests: backend (pytest) + frontend (tsc + vitest)
scripts\test.ps1 -Integration  # + real Ollama, Piper -> Whisper round-trip
```

## Testing voice end to end without a person

```powershell
# Dev-only: Electron uses the WAV file as the microphone (ignored unless ACE_DEV=1)
$env:ACE_DEV='1'; $env:ACE_FAKE_MIC_WAV='C:\temp\hey_ace.wav'; $env:ACE_WAKE_DEBUG='true'
cd desktop; npx electron .
```

Wake-word accuracy is measured with `cd backend; .venv\Scripts\python -m tools.wake_eval`. It needs extra Piper voices in `data/eval_voices` and caches transcripts per configuration in `data/eval_corpus`.

## Configuration

All settings are `ACE_*` environment variables, usually in `backend/.env`. See [`backend/.env.example`](../backend/.env.example).

**Free cloud LLM instead of Ollama:** set `ACE_LLM_PROVIDER=openai_compat`, then set `ACE_OPENAI_BASE_URL`, `ACE_OPENAI_MODEL` and `ACE_OPENAI_API_KEY` (Groq, OpenRouter `:free` models, or Gemini's OpenAI-compatible endpoint). You can also switch provider and model at runtime from the model picker.

**Another voice:** `backend\.venv\Scripts\python -m piper.download_voices <voice> --data-dir data\voices`, then pick it in System → Voice. The voice list is at https://huggingface.co/rhasspy/piper-voices.

## Known issues & decisions

| Issue | Resolution |
|---|---|
| `av>=16` breaks faster-whisper 1.2.1 (`TypeError: open() got an unexpected keyword argument 'metadata_errors'`) | `av` pinned to 15.1.0 in `requirements.txt` |
| Vitest fails with `Cannot read properties of undefined (reading 'config')` when the shell's cwd uses a lower-case drive letter (`e:\`) | Run from `E:\…`. `scripts\test.ps1` normalises this |
| npm sometimes skips Electron's binary download | `setup.ps1` runs `node node_modules\electron\install.js` |
| Windows 11 apps can take many seconds to start or close when RAM is low (measured: Notepad took 31 s to close with 0.8 GB free) | Tools wait for responsiveness and report "not confirmed" instead of claiming success |
| DuckDuckGo shows a bot challenge to browser-impersonating User-Agents | ACE identifies itself honestly (`compatible; ACE-Assistant`) |
| Whisper runs on the CPU, not the RTX 3050 | Deliberate: 4 GB VRAM is reserved for the LLM, and GPU Whisper on Windows needs extra cuDNN DLLs |

## Project layout

```
backend/app/
  core/       config, logging (redaction), errors, security middleware
  brain/      orchestrator, prompts, providers/ (ollama, openai_compat, registry)
  memory/     database (SQLite + FTS5), models, stores
  voice/      stt (faster-whisper), tts (piper)
  security/   audit log
  api/        schemas, deps, routes/ (system, chat, memories, voice)
frontend/src/
  services/   api client, NDJSON chat stream, recorder (VAD), speech chunking, speech queue
  store/      zustand store (conversation + voice loop)
  components/ CoreOrb, Sidebar, TopBar, ChatView, MemoryPanel, SystemPanel
desktop/
  main/       Electron main (window hardening, token injection) + backend process manager
  preload/    minimal read-only bridge
```
