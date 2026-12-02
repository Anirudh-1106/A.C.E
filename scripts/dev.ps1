# Development mode: backend (port 8765) + Vite dev server with hot reload (port 5173).
# Open http://127.0.0.1:5173. The Vite proxy injects the backend token from
# data/runtime/api_token, so the browser never handles it.

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Root = $Root.Substring(0, 1).ToUpper() + $Root.Substring(1)
$Py = Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $Py)) { throw 'Run scripts\setup.ps1 first.' }

$backend = Start-Process -FilePath $Py -ArgumentList '-m', 'app' -WorkingDirectory (Join-Path $Root 'backend') -PassThru -NoNewWindow
try {
  Write-Host 'Backend starting on http://127.0.0.1:8765 ...' -ForegroundColor Cyan
  Push-Location (Join-Path $Root 'frontend')
  npx vite
} finally {
  Pop-Location
  if (-not $backend.HasExited) { Stop-Process -Id $backend.Id -Force }
}
