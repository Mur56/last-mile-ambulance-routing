[CmdletBinding()]
param(
    [ValidateSet("openai", "ollama")]
    [string]$Provider = "openai",
    [switch]$AllowProviderFallbackOnly,
    [switch]$ApiOnly
)

$ErrorActionPreference = "Stop"
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$pythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"
$runtimeRoot = Join-Path $projectRoot ".runtime"
$secretPath = Join-Path $projectRoot ".secrets\openai_api_key"

if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw "The project virtual environment is missing. Create .venv with Python 3.11.8 and sync the locked dependencies first."
}

$pythonVersion = (& $pythonPath --version 2>&1 | Out-String).Trim()
if ($pythonVersion -ne "Python 3.11.8") {
    throw "This launcher requires the user-selected Python 3.11.8 environment; found $pythonVersion."
}

if ($Provider -eq "openai" -and -not $AllowProviderFallbackOnly) {
    if (-not (Test-Path -LiteralPath $secretPath)) {
        throw "The OpenAI secret file is missing. Run scripts/setup-dev-secrets.ps1 and enter the key only in its hidden prompt."
    }
    $keyLength = ([System.IO.File]::ReadAllText($secretPath).Trim()).Length
    if ($keyLength -lt 20) {
        throw "The OpenAI secret file is empty or malformed. Rotate it through scripts/setup-dev-secrets.ps1 -RotateOpenAIKey."
    }
}

[System.IO.Directory]::CreateDirectory($runtimeRoot) | Out-Null
$databasePath = (Join-Path $runtimeRoot "last-mile-lite.db").Replace("\", "/")
$env:APP_ENV = "development"
$env:DATABASE_URL = "sqlite+aiosqlite:///$databasePath"
$env:DATABASE_URL_FILE = ""
$env:AUTO_CREATE_SCHEMA = "true"
$env:DEMO_AUTH_ENABLED = "true"
$env:ENFORCE_IDEMPOTENCY = "true"
$env:INTAKE_LLM_PROVIDER = $Provider
$env:INTAKE_LLM_ALLOWED_PROVIDERS = $Provider
$env:REMOTE_LLM_ALLOWED = if ($Provider -eq "openai") { "true" } else { "false" }
$env:OPENAI_API_KEY_FILE = $secretPath
$env:OPENAI_APP_MAX_RETRIES = "0"
$env:PUBLIC_ORIGIN = "http://127.0.0.1:5173"
$env:CORS_ORIGINS = "http://127.0.0.1:5173,http://localhost:5173"

if ($ApiOnly) {
    Push-Location $projectRoot
    try {
        & $pythonPath -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --ws-max-size 8192
        exit $LASTEXITCODE
    } finally {
        Pop-Location
    }
}

if (-not (Get-Command corepack.cmd -ErrorAction SilentlyContinue)) {
    throw "Node/Corepack is unavailable. Install the pinned frontend prerequisites before using the combined launcher."
}

$apiStdout = Join-Path $runtimeRoot "lite-api.stdout.log"
$apiStderr = Join-Path $runtimeRoot "lite-api.stderr.log"
$apiProcess = Start-Process `
    -FilePath $pythonPath `
    -ArgumentList @("-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "8000", "--ws-max-size", "8192") `
    -WorkingDirectory $projectRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput $apiStdout `
    -RedirectStandardError $apiStderr `
    -PassThru

try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if ($apiProcess.HasExited) {
            throw "The API exited during startup. Inspect .runtime/lite-api.stderr.log; secret values are never written there by the launcher."
        }
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8000/health/live" -TimeoutSec 1
            if ($response.StatusCode -eq 200) {
                $ready = $true
                break
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $ready) {
        throw "The API did not become ready within 15 seconds. Inspect .runtime/lite-api.stderr.log."
    }

    "API ready at http://127.0.0.1:8000 (PID {0})." -f $apiProcess.Id
    "Starting the frontend at http://127.0.0.1:5173. Press Ctrl+C to stop both processes."
    Push-Location (Join-Path $projectRoot "frontend")
    try {
        & corepack.cmd pnpm run dev -- --host 127.0.0.1
    } finally {
        Pop-Location
    }
} finally {
    if (-not $apiProcess.HasExited) {
        Stop-Process -Id $apiProcess.Id -Force
        $apiProcess.WaitForExit()
    }
}
