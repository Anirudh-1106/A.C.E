# A.C.E. one-time setup (Windows PowerShell 5.1+).
# Creates the Python venv, installs backend + frontend + desktop dependencies,
# downloads the default Piper voice and builds the UI. Safe to re-run.

$ErrorActionPreference = 'Stop'
# Use an upper-case drive letter: Vitest on Windows loads modules twice when
# the cwd drive letter is lower-case.
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Root = $Root.Substring(0, 1).ToUpper() + $Root.Substring(1)
$Backend = Join-Path $Root 'backend'
$Py = Join-Path $Backend '.venv\Scripts\python.exe'

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }

Step 'Checking prerequisites'
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { throw 'Python 3.11+ is required (https://www.python.org/downloads/)' }
python -c "import sys; assert sys.version_info >= (3, 11), sys.version" ; if (-not $?) { throw 'Python 3.11+ required' }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { throw 'Node.js 20+ is required (https://nodejs.org/)' }
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
  Write-Warning 'Ollama not found. Install it from https://ollama.com for the local LLM (or configure a cloud provider in backend/.env).'
}

Step 'Backend virtual environment'
if (-not (Test-Path $Py)) { python -m venv (Join-Path $Backend '.venv') }
& $Py -m pip install --upgrade pip --quiet
& $Py -m pip install -r (Join-Path $Backend 'requirements-dev.txt') --quiet
if (-not $?) { throw 'pip install failed' }

Step 'Automation browser (Playwright Chromium)'
& $Py -m playwright install chromium
if (-not $?) { Write-Warning 'Chromium download failed; browser automation will be unavailable until it succeeds.' }

if (-not (Test-Path (Join-Path $Backend '.env'))) {
  Copy-Item (Join-Path $Backend '.env.example') (Join-Path $Backend '.env')
  Write-Host 'Created backend/.env from .env.example'
}

Step 'Piper voice (en_GB-alan-medium)'
$Voices = Join-Path $Root 'data\voices'
New-Item -ItemType Directory -Force $Voices | Out-Null
if (-not (Test-Path (Join-Path $Voices 'en_GB-alan-medium.onnx'))) {
  & $Py -m piper.download_voices en_GB-alan-medium --data-dir $Voices
} else { Write-Host 'already present' }

Step 'Frontend dependencies + build'
Push-Location (Join-Path $Root 'frontend')
npm install --no-fund --no-audit
npm run build
Pop-Location

Step 'Desktop shell dependencies'
Push-Location (Join-Path $Root 'desktop')
npm install --no-fund --no-audit
# Some npm configurations skip Electron's binary download, so make sure it is there.
if (-not (Test-Path 'node_modules\electron\dist\electron.exe')) { node node_modules\electron\install.js }
Pop-Location

if (Get-Command ollama -ErrorAction SilentlyContinue) {
  Step 'Local models (chat + embeddings)'
  $models = ollama list 2>$null
  if ($models -notmatch 'qwen2.5:3b') { ollama pull qwen2.5:3b } else { Write-Host 'qwen2.5:3b already installed' }
  if ($models -notmatch 'nomic-embed-text') { ollama pull nomic-embed-text } else { Write-Host 'nomic-embed-text already installed' }
}

Write-Host "`nSetup complete. Start ACE with:  cd desktop; npm start" -ForegroundColor Green
