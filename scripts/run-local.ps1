[CmdletBinding()]
param(
    [string]$EnvFile = ".env.local",
    [switch]$WithOllama,
    [switch]$OllamaOnly,
    [switch]$WithResearchStorage,
    [switch]$WithSimulation,
    [switch]$WithObservability,
    [switch]$SkipBuild,
    [switch]$Foreground
)

$ErrorActionPreference = "Stop"
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$envPath = if ([System.IO.Path]::IsPathRooted($EnvFile)) {
    [System.IO.Path]::GetFullPath($EnvFile)
} else {
    [System.IO.Path]::GetFullPath((Join-Path $projectRoot $EnvFile))
}

$projectPrefix = $projectRoot.TrimEnd([char[]]"\/") + [System.IO.Path]::DirectorySeparatorChar
if (-not $envPath.StartsWith($projectPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "The environment file must remain inside this project workspace."
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is unavailable. Follow docs/runbooks/windows-setup.md; no installer is run automatically."
}

& docker compose version *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Compose v2 is unavailable."
}

if (-not (Test-Path -LiteralPath $envPath)) {
    Copy-Item -LiteralPath (Join-Path $projectRoot ".env.example") -Destination $envPath
    "Created {0} from .env.example." -f ([System.IO.Path]::GetFileName($envPath))
}

$secretRoot = Join-Path $projectRoot ".secrets"
$requiredSecrets = @(
    "postgres_password",
    "database_url",
    "checkpoint_database_url",
    "keycloak_admin_password",
    "keycloak_dispatcher_password",
    "keycloak_hospital_password",
    "keycloak_crew_password",
    "keycloak_researcher_password",
    "keycloak_auditor_password",
    "session_secret",
    "csrf_secret",
    "ordinary_s3_access_key",
    "ordinary_s3_secret_key",
    "ordinary_s3_bootstrap_access_key",
    "ordinary_s3_bootstrap_secret_key",
    "sensitive_s3_access_key",
    "sensitive_s3_secret_key"
)

if (-not $OllamaOnly) {
    $requiredSecrets += "openai_api_key"
}

$missingSecrets = @($requiredSecrets | Where-Object { -not (Test-Path -LiteralPath (Join-Path $secretRoot $_)) })
if ($missingSecrets.Count -gt 0) {
    throw "Required secret files are missing. Run scripts/setup-dev-secrets.ps1; values will be entered or generated without being printed."
}

if (-not $OllamaOnly) {
    $openAIKeyPath = Join-Path $secretRoot "openai_api_key"
    $keyLength = ([System.IO.File]::ReadAllText($openAIKeyPath).Trim()).Length
    if ($keyLength -lt 20) {
        throw "The OpenAI secret file is empty or malformed. Rotate it with scripts/setup-dev-secrets.ps1 -RotateOpenAIKey."
    }
}

if ($OllamaOnly) {
    $WithOllama = $true
    $env:INTAKE_LLM_PROVIDER = "ollama"
    $env:INTAKE_LLM_ALLOWED_PROVIDERS = "ollama"
    $env:REMOTE_LLM_ALLOWED = "false"
} elseif ($WithOllama) {
    $env:INTAKE_LLM_PROVIDER = "openai"
    $env:INTAKE_LLM_ALLOWED_PROVIDERS = "openai,ollama"
    $env:REMOTE_LLM_ALLOWED = "true"
}

if ($WithOllama) {
    $ollamaManifestPath = Join-Path $projectRoot ".runtime\models\ollama\installed-model-manifest.json"
    if (-not (Test-Path -LiteralPath $ollamaManifestPath -PathType Leaf)) {
        throw "The pinned Ollama model is not verified. Run scripts/setup-ollama-model.ps1 first."
    }
    $ollamaManifest = Get-Content -LiteralPath $ollamaManifestPath -Raw | ConvertFrom-Json
    if (
        [string]$ollamaManifest.model -ne "qwen3.5:4b" -or
        [string]$ollamaManifest.model_license_spdx -ne "Apache-2.0" -or
        [string]$ollamaManifest.model_digest -notmatch '^[0-9a-f]{12,64}$' -or
        [string]$ollamaManifest.model_license_sha256 -notmatch '^[0-9a-f]{64}$'
    ) {
        throw "The installed Ollama model manifest does not match the reviewed model policy."
    }
    $env:OLLAMA_MODEL = [string]$ollamaManifest.model
    $env:OLLAMA_MODEL_DIGEST = [string]$ollamaManifest.model_digest
    $env:OLLAMA_MODEL_LICENSE_SHA256 = [string]$ollamaManifest.model_license_sha256
}

if ($WithSimulation) {
    $networkRoot = Join-Path $projectRoot "simulation\network"
    $requiredSimulationPaths = @(
        (Join-Path $networkRoot "mumbai.osrm.mldgr"),
        (Join-Path $networkRoot "mumbai.osrm.partition"),
        (Join-Path $networkRoot "mumbai.osrm.cells"),
        (Join-Path $networkRoot "mumbai.net.xml"),
        (Join-Path $networkRoot "demo.rou.xml"),
        (Join-Path $projectRoot "simulation\config\demo.sumocfg"),
        (Join-Path $projectRoot "simulation\map\mumbai.pmtiles")
    )
    $missingSimulation = @($requiredSimulationPaths | Where-Object { -not (Test-Path -LiteralPath $_ -PathType Leaf) })
    if ($missingSimulation.Count -gt 0) {
        throw "Simulation artifacts are absent. Run scripts/setup-simulation.ps1 before enabling the profile."
    }
    $env:OSRM_URL = "http://osrm:5000"
    $env:OSRM_NETWORK_HASH = "bbbike-bombay-2026-07-24-osrm-v5.27.1"
}

if ($WithObservability) {
    $env:OBSERVABILITY_ENABLED = "true"
}

$composeArgs = @("compose", "--env-file", $envPath, "--profile", "app")
if ($WithOllama) { $composeArgs += @("--profile", "ollama") }
if ($WithResearchStorage) { $composeArgs += @("--profile", "research") }
if ($WithSimulation) { $composeArgs += @("--profile", "simulation") }
if ($WithObservability) { $composeArgs += @("--profile", "observability") }
$composeArgs += "up"
if (-not $SkipBuild) { $composeArgs += "--build" }
if (-not $Foreground) { $composeArgs += "--detach" }

Push-Location $projectRoot
try {
    & docker @composeArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose startup failed."
    }
} finally {
    Pop-Location
}

if (-not $Foreground) {
    "Local services started."
    "Frontend: http://localhost:5173"
    "API:      http://localhost:8000"
    "Keycloak: http://localhost:8081"
    if ($WithObservability) {
        "Grafana:  http://localhost:3000"
    }
    if ($WithResearchStorage) {
        "Sensitive research storage is internal-only; this scaffold alone is not authorization to collect participant data."
    }
}
