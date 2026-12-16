[CmdletBinding()]
param(
    [string]$SecretsDirectory = ".secrets",
    [switch]$RotateOpenAIKey,
    [switch]$ForceInfrastructureSecrets,
    [switch]$SkipOpenAIKey
)

$ErrorActionPreference = "Stop"
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$secretRoot = if ([System.IO.Path]::IsPathRooted($SecretsDirectory)) {
    [System.IO.Path]::GetFullPath($SecretsDirectory)
} else {
    [System.IO.Path]::GetFullPath((Join-Path $projectRoot $SecretsDirectory))
}

$projectPrefix = $projectRoot.TrimEnd([char[]]"\/") + [System.IO.Path]::DirectorySeparatorChar
if (-not $secretRoot.StartsWith($projectPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "The secrets directory must remain inside this project workspace."
}

[System.IO.Directory]::CreateDirectory($secretRoot) | Out-Null
$utf8NoBom = [System.Text.UTF8Encoding]::new($false)

function New-RandomHex {
    param([int]$ByteCount = 32)
    $bytes = New-Object byte[] $ByteCount
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
        return ([System.BitConverter]::ToString($bytes)).Replace("-", "").ToLowerInvariant()
    } finally {
        $rng.Dispose()
        [Array]::Clear($bytes, 0, $bytes.Length)
    }
}

function Write-SecretFile {
    param(
        [string]$Name,
        [string]$Value,
        [switch]$Force
    )
    $path = Join-Path $secretRoot $Name
    if ((Test-Path -LiteralPath $path) -and -not $Force) {
        return $false
    }
    [System.IO.File]::WriteAllText($path, $Value, $utf8NoBom)
    return $true
}

$createdCount = 0
$generatedSecrets = @{
    postgres_password = 32
    keycloak_admin_password = 32
    keycloak_dispatcher_password = 24
    keycloak_hospital_password = 24
    keycloak_crew_password = 24
    keycloak_researcher_password = 24
    keycloak_auditor_password = 24
    session_secret = 32
    csrf_secret = 32
    ordinary_s3_access_key = 10
    ordinary_s3_secret_key = 32
    ordinary_s3_bootstrap_access_key = 10
    ordinary_s3_bootstrap_secret_key = 32
    sensitive_s3_access_key = 10
    sensitive_s3_secret_key = 32
}

foreach ($entry in $generatedSecrets.GetEnumerator()) {
    if (Write-SecretFile -Name $entry.Key -Value (New-RandomHex -ByteCount $entry.Value) -Force:$ForceInfrastructureSecrets) {
        $createdCount++
    }
}

$postgresPasswordPath = Join-Path $secretRoot "postgres_password"
$postgresPassword = [System.IO.File]::ReadAllText($postgresPasswordPath).Trim()
if ($postgresPassword -notmatch '^[a-f0-9]{64}$') {
    throw "postgres_password is not in the expected generated format. Rotate infrastructure secrets explicitly."
}

$databaseUrl = "postgresql+asyncpg://last_mile:${postgresPassword}@postgres:5432/last_mile"
$checkpointDatabaseUrl = "postgresql://last_mile:${postgresPassword}@postgres:5432/last_mile"
if (Write-SecretFile -Name "database_url" -Value $databaseUrl -Force:$ForceInfrastructureSecrets) { $createdCount++ }
if (Write-SecretFile -Name "checkpoint_database_url" -Value $checkpointDatabaseUrl -Force:$ForceInfrastructureSecrets) { $createdCount++ }
$databaseUrl = $null
$checkpointDatabaseUrl = $null
$postgresPassword = $null

$openAIKeyPath = Join-Path $secretRoot "openai_api_key"
if ($SkipOpenAIKey -and -not (Test-Path -LiteralPath $openAIKeyPath)) {
    # Compose requires the declared secret source to exist. The remote provider is disabled in
    # Ollama-only mode, so an empty, unreadable-by-Git mount is safer than a fake credential.
    if (Write-SecretFile -Name "openai_api_key" -Value "") { $createdCount++ }
} elseif (-not $SkipOpenAIKey -and ($RotateOpenAIKey -or -not (Test-Path -LiteralPath $openAIKeyPath))) {
    $secureKey = Read-Host "Enter the OpenAI API key (input is hidden)" -AsSecureString
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
    $plainKey = $null
    try {
        $plainKey = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        if ([string]::IsNullOrWhiteSpace($plainKey) -or $plainKey.Length -lt 20 -or $plainKey.Contains("`r") -or $plainKey.Contains("`n")) {
            throw "The supplied API key has an invalid format."
        }
        if (Write-SecretFile -Name "openai_api_key" -Value $plainKey -Force) { $createdCount++ }
    } finally {
        $plainKey = $null
        [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

if ($env:OS -eq "Windows_NT" -and (Get-Command icacls.exe -ErrorAction SilentlyContinue)) {
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    & icacls.exe $secretRoot /inheritance:r /grant:r "${identity}:(OI)(CI)F" | Out-Null
    Get-ChildItem -LiteralPath $secretRoot -File | ForEach-Object {
        & icacls.exe $_.FullName /inheritance:r /grant:r "${identity}:F" | Out-Null
    }
} elseif (Get-Command chmod -ErrorAction SilentlyContinue) {
    & chmod 700 $secretRoot
    Get-ChildItem -LiteralPath $secretRoot -File | ForEach-Object { & chmod 600 $_.FullName }
}

"Created or rotated {0} secret file(s). Secret values were not displayed." -f $createdCount
"Keep .secrets out of Git, screenshots, logs, and support bundles."
