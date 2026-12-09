# KnowledgeHub AI - one-shot local setup for Windows (PowerShell 5.1+). Linux/macOS: use setup.sh.
# Creates backend\.venv (Python 3.12), installs pinned deps, writes backend\.env,
# starts PostgreSQL + pgvector in Docker, caches the embedding model, installs the
# Next.js frontend, and runs the tests.
#
# Usage:  .\setup.ps1               full setup
#         .\setup.ps1 -NoDb         skip Docker/Postgres
#         .\setup.ps1 -NoModel      skip embedding model download
#         .\setup.ps1 -NoFrontend   skip the Next.js frontend
# If scripts are blocked: powershell -ExecutionPolicy Bypass -File .\setup.ps1
param([switch]$NoDb, [switch]$NoModel, [switch]$NoFrontend)

$ErrorActionPreference = 'Stop'

$PythonVersion = '3.12'
$NodeMajorMin  = 20
$RootDir     = $PSScriptRoot
$BackendDir  = Join-Path $RootDir 'backend'
$FrontendDir = Join-Path $RootDir 'frontend'
$VenvDir     = Join-Path $BackendDir '.venv'
$Py          = Join-Path $VenvDir 'Scripts\python.exe'
$EnvFile     = Join-Path $BackendDir '.env'

function Info($m) { Write-Host '==> ' -ForegroundColor Blue -NoNewline; Write-Host $m }
function Ok($m)   { Write-Host '[ok] ' -ForegroundColor Green -NoNewline; Write-Host $m }
function Fail($m) { Write-Host '[x] ' -ForegroundColor Red -NoNewline; Write-Host $m; exit 1 }

# Run a native command and stop on a non-zero exit code.
function Exec([scriptblock]$Cmd, [string]$ErrMsg = 'Command failed') {
  & $Cmd
  if ($LASTEXITCODE -ne 0) { Fail "$ErrMsg (exit code $LASTEXITCODE)" }
}

# Run a Python snippet with the venv interpreter from the backend directory.
function Invoke-PySnippet([string]$Code) {
  Push-Location $BackendDir
  try { $Code | & $Py -; return ($LASTEXITCODE -eq 0) } finally { Pop-Location }
}

function Has($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

# ---------------------------------------------------------------- uv + Python
Info 'Checking uv'
if (-not (Has 'uv')) {
  Info 'Installing uv'
  Exec { powershell -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex' } 'uv install failed'
  $env:Path = "$HOME\.local\bin;$env:Path"
  if (-not (Has 'uv')) { Fail 'uv installed but not on PATH - open a new terminal and rerun.' }
}
Ok "uv $((uv --version).Split(' ')[1])"

Info "Ensuring Python $PythonVersion"
Exec { uv python install $PythonVersion | Out-Null } "Could not install Python $PythonVersion"
Ok "Python $PythonVersion available"

# ---------------------------------------------------------------- venv + deps
if (Test-Path $VenvDir) {
  $valid = $false
  if (Test-Path $Py) {
    & $Py -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'
    $valid = ($LASTEXITCODE -eq 0)
  }
  if (-not $valid) {
    Info "Existing .venv is not a Python $PythonVersion Windows venv - recreating"
    Remove-Item -Recurse -Force $VenvDir
  }
}
if (-not (Test-Path $VenvDir)) {
  Info 'Creating virtual environment at backend\.venv'
  Exec { uv venv --python $PythonVersion --seed $VenvDir } 'venv creation failed'
}
Ok 'Virtual environment ready'

Info 'Installing dependencies from backend\requirements-dev.txt'
Exec { uv pip install --python $Py --index-strategy unsafe-best-match -r (Join-Path $BackendDir 'requirements-dev.txt') } 'Dependency install failed'
Ok 'Dependencies installed'

# ---------------------------------------------------------------- .env
if (-not (Test-Path $EnvFile)) {
  Info 'Creating backend\.env with generated secrets'
  $jwt    = & $Py -c 'import secrets; print(secrets.token_urlsafe(48))'
  $fernet = & $Py -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
  if (-not $jwt -or -not $fernet) { Fail 'Could not generate secrets' }
  $content = (Get-Content (Join-Path $BackendDir '.env.example') -Raw) `
    -replace '(?m)^JWT_SECRET_KEY=.*$', "JWT_SECRET_KEY=$jwt" `
    -replace '(?m)^ENCRYPTION_KEY=.*$', "ENCRYPTION_KEY=$fernet"
  # UTF-8 without BOM, so dotenv parsers read the first line correctly.
  [IO.File]::WriteAllText($EnvFile, $content, (New-Object Text.UTF8Encoding $false))
  Ok '.env created'
} else {
  Ok 'backend\.env already exists - left untouched'
}

# ---------------------------------------------------------------- Postgres + pgvector
if (-not $NoDb) {
  Info 'Starting PostgreSQL + pgvector (Docker)'
  if (-not (Has 'docker')) { Fail 'Docker not found. Install Docker Desktop or rerun with -NoDb.' }
  $ErrorActionPreference = 'Continue'; docker info *> $null; $ErrorActionPreference = 'Stop'
  if ($LASTEXITCODE -ne 0) { Fail 'Docker daemon not reachable (is Docker Desktop running?).' }
  $line = Select-String -Path $EnvFile -Pattern '^POSTGRES_PORT=(.*)$' | Select-Object -First 1
  $env:POSTGRES_PORT = if ($line) { $line.Matches[0].Groups[1].Value.Trim() } else { '5433' }
  Push-Location $RootDir
  try { Exec { docker compose up -d --wait db } 'Could not start the database' } finally { Pop-Location }
  Exec { docker exec knowledgehub-db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -qc ''CREATE EXTENSION IF NOT EXISTS vector;''' | Out-Null } 'Could not enable pgvector'
  Ok "Database running on localhost:$($env:POSTGRES_PORT) with pgvector enabled"

  Info 'Applying database migrations'
  Push-Location $BackendDir
  try { Exec { & (Join-Path $VenvDir 'Scripts\alembic.exe') upgrade head } 'Migrations failed' } finally { Pop-Location }
  Ok 'Database schema up to date'
}

# ---------------------------------------------------------------- embedding model
if (-not $NoModel) {
  Info 'Downloading / caching embedding model (first run only)'
  $ok = Invoke-PySnippet @'
from sentence_transformers import SentenceTransformer
from app.core.config import get_settings

model = SentenceTransformer(get_settings().embedding_model)
print("embedding shape:", model.encode("Company revenue increased by 20%.").shape)
'@
  if (-not $ok) { Fail 'Embedding model download failed' }
  Ok 'Embedding model ready'
}

# ---------------------------------------------------------------- verify
Info 'Verifying imports'
Exec { & $Py -c "import fastapi, sqlalchemy, psycopg, pgvector, pymupdf, docx, pandas, torch, sentence_transformers, rapidocr, openai, anthropic, google.genai, jwt, pwdlib, cryptography; print('all imports OK')" } 'Import check failed'

Info 'Checking OCR (RapidOCR)'
$ok = Invoke-PySnippet @'
import pymupdf
from app.ingestion.ocr import ocr_page

doc = pymupdf.open()
page = doc.new_page()
page.insert_textbox(pymupdf.Rect(50, 50, 550, 200), "Scanned invoice total 4500", fontsize=20)
scan = pymupdf.open()
scan.new_page().insert_image(scan[0].rect, stream=page.get_pixmap(dpi=150).tobytes("png"))
text = ocr_page(scan[0], dpi=150)
assert "invoice" in text.lower(), f"unexpected OCR output: {text!r}"
'@
if (-not $ok) { Fail 'OCR self-check failed. Install the latest Microsoft Visual C++ Redistributable (x64) and rerun.' }
Ok 'OCR working'

if (-not $NoDb) {
  Info 'Running tests'
  Push-Location $BackendDir
  try { Exec { & $Py -m pytest -q } 'Tests failed' } finally { Pop-Location }
}

# ---------------------------------------------------------------- frontend
if (-not $NoFrontend) {
  Info 'Setting up the Next.js frontend'
  if (-not (Has 'node')) { Fail "Node.js not found. Install Node $NodeMajorMin+ or rerun with -NoFrontend." }
  $nodeMajor = [int](node -p 'process.versions.node.split(".")[0]')
  if ($nodeMajor -lt $NodeMajorMin) { Fail "Node $nodeMajor found; Node $NodeMajorMin+ is required." }
  Push-Location $FrontendDir
  try {
    Exec { npm.cmd ci --no-audit --no-fund } 'npm ci failed'
    if (-not (Test-Path '.env.local')) { Copy-Item '.env.example' '.env.local' }
    Info 'Type-checking and building the frontend'
    Exec { npx.cmd next typegen | Out-Null } 'next typegen failed'
    Exec { npx.cmd tsc --noEmit } 'Type check failed'
    Exec { npx.cmd next build | Out-Null } 'Frontend build failed'
  } finally { Pop-Location }
  Ok "Frontend ready (Node $(node --version))"
}

Write-Host ''
Ok 'Setup complete!'
Write-Host @'

Next steps:
  .\run.ps1                    # API on port 8001 + web app on port 3000

  App:   http://localhost:3000
  API:   http://127.0.0.1:8001/docs
'@
