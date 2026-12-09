# Start KnowledgeHub AI locally on Windows (PowerShell 5.1+). Linux/macOS: use run.sh.
#   .\run.ps1          API (port from API_PORT in backend\.env, default 8001) + web app (port 3000)
#   .\run.ps1 api      API only
#   .\run.ps1 web      web app only (expects the API to be running)
#   .\run.ps1 docker   full stack in containers (Postgres + API + web)
param([ValidateSet('all', 'api', 'web', 'docker')][string]$Mode = 'all')

$ErrorActionPreference = 'Stop'

$RootDir     = $PSScriptRoot
$BackendDir  = Join-Path $RootDir 'backend'
$FrontendDir = Join-Path $RootDir 'frontend'
$Uvicorn     = Join-Path $BackendDir '.venv\Scripts\uvicorn.exe'
$WebPort     = if ($env:WEB_PORT) { $env:WEB_PORT } else { '3000' }

$ApiPort = '8001'
$envFile = Join-Path $BackendDir '.env'
if (Test-Path $envFile) {
  $line = Select-String -Path $envFile -Pattern '^API_PORT=(.*)$' | Select-Object -First 1
  if ($line -and $line.Matches[0].Groups[1].Value.Trim()) { $ApiPort = $line.Matches[0].Groups[1].Value.Trim() }
}
$ApiArgs = @('app.main:app', '--reload', '--reload-dir', 'app', '--host', '127.0.0.1', '--port', $ApiPort)

function Assert-Api {
  if (-not (Test-Path $Uvicorn)) { Write-Host 'No virtualenv found - run .\setup.ps1 first.'; exit 1 }
  Write-Host "API:  http://127.0.0.1:$ApiPort   Docs: http://127.0.0.1:$ApiPort/docs"
}

function Start-Web {
  if (-not (Test-Path (Join-Path $FrontendDir 'node_modules'))) { Write-Host 'Frontend not installed - run .\setup.ps1 first.'; exit 1 }
  Write-Host "App:  http://localhost:$WebPort  (talks to the API at http://127.0.0.1:$ApiPort)"
  $env:BACKEND_URL = "http://127.0.0.1:$ApiPort"
  Push-Location $FrontendDir
  # Call Next's JS entry with node directly, avoiding the .cmd shim's "Terminate batch job?" prompt on Ctrl+C.
  try { & node node_modules\next\dist\bin\next dev -p $WebPort } finally { Pop-Location }
}

switch ($Mode) {
  'api' {
    Assert-Api
    Push-Location $BackendDir
    try { & $Uvicorn @ApiArgs } finally { Pop-Location }
  }
  'web' { Start-Web }
  'all' {
    Assert-Api
    $api = Start-Process -FilePath $Uvicorn -ArgumentList $ApiArgs -WorkingDirectory $BackendDir -NoNewWindow -PassThru
    try { Start-Web; $code = $LASTEXITCODE }
    finally {
      # /T also stops uvicorn's reload worker.
      $ErrorActionPreference = 'Continue'
      if (-not $api.HasExited) { taskkill /PID $api.Id /T /F *> $null }
    }
    exit $code
  }
  'docker' {
    Push-Location $RootDir
    try { & docker compose --env-file backend/.env --profile app up --build } finally { Pop-Location }
  }
}
exit $LASTEXITCODE
