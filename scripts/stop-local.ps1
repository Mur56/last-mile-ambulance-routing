[CmdletBinding()]
param(
    [string]$EnvFile = ".env.local"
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

if (-not (Test-Path -LiteralPath $envPath)) {
    throw "Environment file not found: $envPath"
}

Push-Location $projectRoot
try {
    & docker compose --env-file $envPath down --remove-orphans
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose shutdown failed."
    }
} finally {
    Pop-Location
}

"Services stopped. Named volumes and secret files were preserved."
