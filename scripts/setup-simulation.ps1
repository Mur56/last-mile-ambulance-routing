[CmdletBinding()]
param(
    [switch]$DownloadSources,
    [switch]$ForceRebuild,
    [switch]$ForceDemand,
    [switch]$SkipDemand
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ($ForceDemand -and $SkipDemand) {
    throw "-ForceDemand and -SkipDemand are mutually exclusive"
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$sourceDir = Join-Path $repoRoot ".runtime\simulation\source"
$extractDir = Join-Path $repoRoot ".runtime\simulation\maps"
$networkDir = Join-Path $repoRoot "simulation\network"
$mapDir = Join-Path $repoRoot "simulation\map"
$lockPath = Join-Path $repoRoot "simulation\provenance\mumbai-source-lock.json"
$sourceLock = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json
$demandSpecPath = Join-Path $repoRoot "simulation\provenance\sumo-demand-v1.json"
$demandSpec = Get-Content -LiteralPath $demandSpecPath -Raw | ConvertFrom-Json
$demandGenerator = Join-Path $repoRoot "scripts\generate_sumo_demand.py"
$demandAnchor = [string]$demandSpec.anchor.edge_id
$demandSeed = [int]$demandSpec.sampling.seed
$demandTripCount = [int]$demandSpec.sampling.trip_count
$demandBegin = [int]$demandSpec.sampling.begin_seconds
$demandEnd = [int]$demandSpec.sampling.end_seconds
$demandPeriod = [int]$demandSpec.sampling.period_seconds

New-Item -ItemType Directory -Force -Path $sourceDir, $extractDir, $networkDir, $mapDir | Out-Null

function Invoke-Checked {
    param([Parameter(Mandatory)][string]$FilePath, [Parameter(Mandatory)][string[]]$Arguments)
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$FilePath failed with exit code $LASTEXITCODE"
    }
}

function Assert-LockedFile {
    param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)]$Entry)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Required locked source is missing: $($Entry.filename)"
    }
    $item = Get-Item -LiteralPath $Path
    if ($item.Length -ne [long]$Entry.bytes) {
        throw "Locked source size mismatch: $($Entry.filename)"
    }
    $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne [string]$Entry.sha256) {
        throw "Locked source hash mismatch: $($Entry.filename)"
    }
}

foreach ($entry in $sourceLock.sources) {
    $target = Join-Path $sourceDir ([string]$entry.filename)
    if (-not (Test-Path -LiteralPath $target)) {
        if (-not $DownloadSources) {
            throw "Missing $($entry.filename). Re-run with -DownloadSources to fetch the reviewed snapshot."
        }
        $partial = "$target.partial"
        Invoke-WebRequest -UseBasicParsing -Uri ([string]$entry.url) -OutFile $partial
        Move-Item -LiteralPath $partial -Destination $target -Force
    }
    Assert-LockedFile -Path $target -Entry $entry
}

$pbf = Join-Path $sourceDir "Bombay.osm.pbf"
$osmGzip = Join-Path $sourceDir "Bombay.osm.gz"
$pmtilesZip = Join-Path $sourceDir "Bombay.osm.pmtiles-shortbread.zip"
$networkPbf = Join-Path $networkDir "mumbai.osm.pbf"
$networkOsmGzip = Join-Path $networkDir "mumbai.osm.gz"
$offlineMap = Join-Path $mapDir "mumbai.pmtiles"

Copy-Item -LiteralPath $pbf -Destination $networkPbf -Force
Copy-Item -LiteralPath $osmGzip -Destination $networkOsmGzip -Force

$expandedMap = Join-Path $extractDir "Bombay-pmtiles-shortbread\Bombay.pmtiles"
if ($ForceRebuild -or -not (Test-Path -LiteralPath $expandedMap)) {
    Expand-Archive -LiteralPath $pmtilesZip -DestinationPath $extractDir -Force
}
$expectedMapHash = [string]($sourceLock.sources | Where-Object purpose -eq "Offline Shortbread vector basemap").inner_pmtiles_sha256
$actualMapHash = (Get-FileHash -LiteralPath $expandedMap -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actualMapHash -ne $expectedMapHash) {
    throw "Inner PMTiles archive hash mismatch"
}
Copy-Item -LiteralPath $expandedMap -Destination $offlineMap -Force

$osrmImage = [string]$sourceLock.tools.osrm
$sumoImage = [string]$sourceLock.tools.sumo
Invoke-Checked docker @("pull", $osrmImage)
Invoke-Checked docker @("pull", $sumoImage)

$mount = "type=bind,source=$networkDir,target=/data"
$scriptsMount = "type=bind,source=$(Join-Path $repoRoot 'scripts'),target=/workspace/scripts,readonly"
$osrmReadyFile = Join-Path $networkDir "mumbai.osrm.mldgr"
if ($ForceRebuild -or -not (Test-Path -LiteralPath $osrmReadyFile)) {
    Invoke-Checked docker @("run", "--rm", "--mount", $mount, $osrmImage, "osrm-extract", "-p", "/opt/car.lua", "/data/mumbai.osm.pbf")
    Invoke-Checked docker @("run", "--rm", "--mount", $mount, $osrmImage, "osrm-partition", "/data/mumbai.osrm")
    Invoke-Checked docker @("run", "--rm", "--mount", $mount, $osrmImage, "osrm-customize", "/data/mumbai.osrm")
}

$sumoNetwork = Join-Path $networkDir "mumbai.net.xml"
if ($ForceRebuild -or -not (Test-Path -LiteralPath $sumoNetwork)) {
    Invoke-Checked docker @(
        "run", "--rm", "--mount", $mount, $sumoImage, "netconvert",
        "--osm-files", "/data/mumbai.osm.gz",
        "--type-files", "/usr/share/sumo/data/typemap/osmNetconvert.typ.xml",
        "--output-file", "/data/mumbai.net.xml",
        "--lefthand", "--geometry.remove", "--roundabouts.guess", "--ramps.guess",
        "--junctions.join", "--tls.guess-signals", "--tls.discard-simple", "--tls.join",
        "--keep-edges.by-vclass", "passenger", "--keep-edges.components", "1",
        "--remove-edges.isolated",
        "--output.street-names", "--no-turnarounds", "--log", "/data/netconvert.log"
    )
}

$componentFile = Join-Path $networkDir "components.txt"
$componentResultsFile = Join-Path $networkDir "components-results.txt"
if ($ForceRebuild -or
    -not (Test-Path -LiteralPath $componentFile -PathType Leaf) -or
    -not (Test-Path -LiteralPath $componentResultsFile -PathType Leaf)) {
    Invoke-Checked docker @(
        "run", "--rm", "--mount", $mount, $sumoImage,
        "python", "/usr/share/sumo/tools/net/netcheck.py", "/data/mumbai.net.xml",
        "--vclass", "passenger",
        "--component-output", "/data/components.txt",
        "--results-output", "/data/components-results.txt"
    )
}

$reachableFromFile = Join-Path $networkDir "demand-reachable-from-anchor.sel.txt"
$canReachFile = Join-Path $networkDir "demand-can-reach-anchor.sel.txt"
$tripFile = Join-Path $networkDir "demo.trips.xml"
$routeFile = Join-Path $networkDir "demo.rou.xml"
$demandManifest = Join-Path $networkDir "demand-manifest.json"
$routeReady = (Test-Path -LiteralPath $tripFile -PathType Leaf) -and
    (Test-Path -LiteralPath $routeFile -PathType Leaf) -and
    (Test-Path -LiteralPath $demandManifest -PathType Leaf)
if (-not $SkipDemand -and ($ForceRebuild -or $ForceDemand -or -not $routeReady)) {
    Invoke-Checked docker @(
        "run", "--rm", "--mount", $mount, $sumoImage,
        "python", "/usr/share/sumo/tools/net/netcheck.py", "/data/mumbai.net.xml",
        "--vclass", "passenger", "--source", $demandAnchor,
        "--selection-output", "/data/demand-reachable-from-anchor.sel.txt"
    )
    Invoke-Checked docker @(
        "run", "--rm", "--mount", $mount, $sumoImage,
        "python", "/usr/share/sumo/tools/net/netcheck.py", "/data/mumbai.net.xml",
        "--vclass", "passenger", "--destination", $demandAnchor,
        "--selection-output", "/data/demand-can-reach-anchor.sel.txt"
    )
    Invoke-Checked docker @(
        "run", "--rm", "--mount", $mount, "--mount", $scriptsMount, $sumoImage,
        "python", "/workspace/scripts/generate_sumo_demand.py", "create",
        "--reachable-from", "/data/demand-reachable-from-anchor.sel.txt",
        "--can-reach", "/data/demand-can-reach-anchor.sel.txt",
        "--anchor", $demandAnchor, "--seed", ([string]$demandSeed),
        "--count", ([string]$demandTripCount), "--begin", ([string]$demandBegin),
        "--end", ([string]$demandEnd), "--period", ([string]$demandPeriod),
        "--output", "/data/demo.trips.xml",
        "--metadata", "/data/demand-manifest.json"
    )
    # One routing workspace is intentional. Four workspaces repeatedly left a header-only route
    # file under the 8 GiB teaching-VM budget; sampling and routing run in separate containers.
    Invoke-Checked docker @(
        "run", "--rm", "--mount", $mount, $sumoImage, "duarouter",
        "--net-file", "/data/mumbai.net.xml", "--route-files", "/data/demo.trips.xml",
        "--output-file", "/data/demo.rou.xml", "--alternatives-output", "NUL",
        "--begin", ([string]$demandBegin), "--end", ([string]$demandEnd), "--no-step-log",
        "--error-log", "/data/demand-routing.errors.log"
    )
}
if (-not $routeReady -and $SkipDemand) {
    throw "-SkipDemand requires existing demo.trips.xml, demo.rou.xml, and demand-manifest.json"
}

Invoke-Checked docker @(
    "run", "--rm", "--mount", $mount, "--mount", $scriptsMount, $sumoImage,
    "python", "/workspace/scripts/generate_sumo_demand.py", "validate",
    "--trips", "/data/demo.trips.xml", "--routes", "/data/demo.rou.xml",
    "--metadata", "/data/demand-manifest.json",
    "--reachable-from", "/data/demand-reachable-from-anchor.sel.txt",
    "--can-reach", "/data/demand-can-reach-anchor.sel.txt",
    "--expected-count", ([string]$demandTripCount)
)

$artifactPaths = @(
    $networkPbf,
    $networkOsmGzip,
    $sumoNetwork,
    $componentFile,
    $componentResultsFile,
    $reachableFromFile,
    $canReachFile,
    $tripFile,
    $routeFile,
    $demandManifest,
    (Join-Path $repoRoot "simulation\config\demo.sumocfg"),
    $offlineMap,
    $demandGenerator,
    $demandSpecPath,
    $PSCommandPath,
    (Join-Path $repoRoot "compose.yaml")
)
$artifactPaths += @(Get-ChildItem -LiteralPath $networkDir -File -Filter "mumbai.osrm.*" |
    ForEach-Object { $_.FullName })
$hashes = $artifactPaths |
    Sort-Object -Unique |
    ForEach-Object {
        $item = Get-Item -LiteralPath $_
        $repoPrefix = $repoRoot.TrimEnd([char[]]"\/") + [IO.Path]::DirectorySeparatorChar
        if (-not $item.FullName.StartsWith($repoPrefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Manifest artifact is outside the repository: $($item.FullName)"
        }
        [ordered]@{
            path = $item.FullName.Substring($repoPrefix.Length).Replace("\", "/")
            bytes = $item.Length
            sha256 = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }
$manifest = [ordered]@{
    schema_version = 2
    source_lock = "simulation/provenance/mumbai-source-lock.json"
    source_lock_sha256 = (Get-FileHash -LiteralPath $lockPath -Algorithm SHA256).Hash.ToLowerInvariant()
    seed = $demandSeed
    demand_anchor_edge = $demandAnchor
    routed_vehicle_count = $demandTripCount
    generated_at_utc = [DateTime]::UtcNow.ToString("o")
    files = @($hashes)
    excluded = "generated-manifest.json, logs, router alternatives, and ad-hoc diagnostics"
    safety_label = "SUMO SIMULATION - NO REAL SIGNAL CONTROL"
}
$manifest | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $networkDir "generated-manifest.json") -Encoding utf8

Write-Host "Mumbai OSRM, SUMO, offline PMTiles, and $demandTripCount directed routes are hash-checked."
