[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$checks = [System.Collections.Generic.List[object]]::new()

function Add-Check {
    param(
        [string]$Name,
        [bool]$Passed,
        [string]$Detail,
        [bool]$Required = $true
    )

    $checks.Add([pscustomobject]@{
        Name = $Name
        Passed = $Passed
        Required = $Required
        Detail = $Detail
    })
}

function Test-CommandAvailable {
    param([string]$Name)
    return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

$isWindowsHost = $env:OS -eq "Windows_NT"
Add-Check -Name "Windows host" -Passed $isWindowsHost -Detail $(
    if ($isWindowsHost) { "Windows detected" } else { "Non-Windows host; use the commands as guidance" }
) -Required $false

$pythonCommand = if (Test-CommandAvailable "py") { "py" } elseif (Test-CommandAvailable "python") { "python" } else { $null }
if ($null -eq $pythonCommand) {
    Add-Check -Name "Python 3.11.8" -Passed $false -Detail "Neither py nor python is on PATH"
} else {
    try {
        $pythonVersion = if ($pythonCommand -eq "py") {
            (& py -3.11 --version 2>&1 | Out-String).Trim()
        } else {
            (& python --version 2>&1 | Out-String).Trim()
        }
        $pythonOk = $pythonVersion -match '^Python 3\.11\.'
        Add-Check -Name "Python 3.11.8" -Passed $pythonOk -Detail $pythonVersion
    } catch {
        Add-Check -Name "Python 3.11.8" -Passed $false -Detail "Python 3.11 could not be started"
    }
}

$dockerPresent = Test-CommandAvailable "docker"
Add-Check -Name "Docker CLI" -Passed $dockerPresent -Detail $(
    if ($dockerPresent) { "docker is on PATH" } else { "Docker Desktop/Engine is not installed or not on PATH" }
)

if ($dockerPresent) {
    try {
        $serverVersion = (& docker version --format '{{.Server.Version}}' 2>$null | Out-String).Trim()
        Add-Check -Name "Docker daemon" -Passed (-not [string]::IsNullOrWhiteSpace($serverVersion)) -Detail $(
            if ($serverVersion) { "Server $serverVersion" } else { "Docker daemon did not return a version" }
        )
    } catch {
        Add-Check -Name "Docker daemon" -Passed $false -Detail "Docker is installed but the daemon is unavailable"
    }

    try {
        $composeVersion = (& docker compose version 2>$null | Out-String).Trim()
        $composeVersionMatch = [regex]::Match(
            $composeVersion,
            'Docker Compose version v?(?<major>\d+)\.'
        )
        $composePluginOk = $composeVersionMatch.Success -and
            ([int]$composeVersionMatch.Groups['major'].Value -ge 2)
        Add-Check -Name "Docker Compose plugin (v2+)" -Passed $composePluginOk -Detail $composeVersion
    } catch {
        Add-Check -Name "Docker Compose plugin (v2+)" -Passed $false -Detail "docker compose is unavailable"
    }
} else {
    Add-Check -Name "Docker daemon" -Passed $false -Detail "Skipped because Docker CLI is absent"
    Add-Check -Name "Docker Compose plugin (v2+)" -Passed $false -Detail "Skipped because Docker CLI is absent"
}

if ($isWindowsHost -and (Test-CommandAvailable "wsl.exe")) {
    try {
        $wslStatus = (& wsl.exe --status 2>&1 | Out-String).Trim()
        Add-Check -Name "WSL 2" -Passed ($LASTEXITCODE -eq 0) -Detail $(
            if ($LASTEXITCODE -eq 0) { "WSL status available" } else { "WSL exists but is not initialized" }
        )
    } catch {
        Add-Check -Name "WSL 2" -Passed $false -Detail "WSL status failed"
    }
} elseif ($isWindowsHost) {
    Add-Check -Name "WSL 2" -Passed $false -Detail "wsl.exe is unavailable"
} else {
    Add-Check -Name "WSL 2" -Passed $true -Detail "Not required on this host" -Required $false
}

$checks | ForEach-Object {
    $status = if ($_.Passed) { "PASS" } elseif ($_.Required) { "FAIL" } else { "INFO" }
    "[{0}] {1}: {2}" -f $status, $_.Name, $_.Detail
}

$failedRequired = @($checks | Where-Object { $_.Required -and -not $_.Passed })
if ($failedRequired.Count -gt 0) {
    ""
    "Prerequisites are incomplete. Follow docs/runbooks/windows-setup.md; this script never installs software."
    exit 1
}

""
"Prerequisites are ready."
