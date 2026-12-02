# Runs every automated check. Pass -Integration to include real-model tests
# (Ollama must be running; the first run downloads the Whisper model, ~140 MB).
param([switch]$Integration)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Root = $Root.Substring(0, 1).ToUpper() + $Root.Substring(1)
$Py = Join-Path $Root 'backend\.venv\Scripts\python.exe'
$failed = $false

Write-Host '==> Backend tests' -ForegroundColor Cyan
Push-Location (Join-Path $Root 'backend')
if ($Integration) { & $Py -m pytest -q -p no:warnings } else { & $Py -m pytest -q -p no:warnings -m 'not integration' }
if ($LASTEXITCODE -ne 0) { $failed = $true }
Pop-Location

Write-Host '==> Frontend typecheck + unit tests' -ForegroundColor Cyan
Push-Location (Join-Path $Root 'frontend')
npx tsc --noEmit; if ($LASTEXITCODE -ne 0) { $failed = $true }
npx vitest run; if ($LASTEXITCODE -ne 0) { $failed = $true }
Pop-Location

if ($failed) { Write-Host 'SOME CHECKS FAILED' -ForegroundColor Red; exit 1 }
Write-Host 'All checks passed' -ForegroundColor Green
