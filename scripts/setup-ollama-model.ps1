[CmdletBinding()]
param(
    [string]$EnvFile = ".env.local",
    [switch]$VerifyOnly
)

$ErrorActionPreference = "Stop"
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$envPath = [System.IO.Path]::GetFullPath((Join-Path $projectRoot $EnvFile))
$projectPrefix = $projectRoot.TrimEnd([char[]]"\/") + [System.IO.Path]::DirectorySeparatorChar
if (-not $envPath.StartsWith($projectPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "The environment file must remain inside this project workspace."
}
if (-not (Test-Path -LiteralPath $envPath -PathType Leaf)) {
    throw "Environment file not found: $envPath"
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is unavailable."
}

$lockPath = Join-Path $projectRoot "config\models\ollama-qwen3.5-4b.json"
$lock = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json

Push-Location $projectRoot
try {
    & docker compose --env-file $envPath --profile ollama up -d ollama
    if ($LASTEXITCODE -ne 0) { throw "Ollama container startup failed." }

    if (-not $VerifyOnly) {
        & docker compose --env-file $envPath exec -T ollama ollama pull $lock.model
        if ($LASTEXITCODE -ne 0) { throw "Ollama model download failed." }
    }

    $listOutput = (& docker compose --env-file $envPath exec -T ollama ollama list) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "Unable to inspect installed Ollama models." }
    $modelLine = $listOutput -split "`n" | Where-Object {
        $_ -match ('^' + [regex]::Escape([string]$lock.model) + '\s+')
    } | Select-Object -First 1
    if (-not $modelLine) { throw "The locked Ollama model is not installed." }
    $columns = $modelLine -split '\s+'
    $modelId = [string]$columns[1]
    if (-not $modelId.StartsWith([string]$lock.model_manifest_digest_prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Installed Ollama model digest does not match the reviewed library artifact."
    }

    $licenseText = (& docker compose --env-file $envPath exec -T ollama ollama show --license $lock.model) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "Unable to inspect the installed model license." }
    if ($licenseText -notmatch 'Apache License' -or $licenseText -notmatch 'Version 2\.0') {
        throw "Installed model did not report the expected Apache-2.0 license."
    }
    $licenseBytes = [System.Text.Encoding]::UTF8.GetBytes($licenseText.Replace("`r`n", "`n"))
    $licenseHash = [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($licenseBytes)).ToLowerInvariant()

    $manifestRoot = Join-Path $projectRoot ".runtime\models\ollama"
    [System.IO.Directory]::CreateDirectory($manifestRoot) | Out-Null
    $manifestPath = Join-Path $manifestRoot "installed-model-manifest.json"
    $manifest = [ordered]@{
        schema_version = 1
        runtime_image = [string]$lock.runtime_image
        runtime_license_spdx = [string]$lock.runtime_license_spdx
        model = [string]$lock.model
        model_digest = $modelId
        model_license_spdx = [string]$lock.model_license_spdx
        model_license_sha256 = $licenseHash
        participant_data_approved = $false
    }
    $manifest | ConvertTo-Json | Set-Content -LiteralPath $manifestPath -Encoding utf8
    $manifest | ConvertTo-Json -Compress
} finally {
    Pop-Location
}
