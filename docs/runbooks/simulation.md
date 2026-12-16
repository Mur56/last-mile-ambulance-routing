# Mumbai OSRM and SUMO simulation profile

This profile uses one dated BBBike/OpenStreetMap snapshot to build local OSRM, SUMO, and PMTiles
artifacts. It is participant-free and simulation-only. It is not a live-traffic feed, calibrated
Mumbai demand model, dispatch system, navigation product, or signal controller.

## Build or verify the artifacts

Docker Desktop must be running. The source URLs, byte sizes, SHA-256 values, licences, and pinned
OSRM/SUMO image digests are in `simulation/provenance/mumbai-source-lock.json`.

```powershell
# Fetch the three locked sources only when they are absent, then build everything.
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-simulation.ps1 -DownloadSources

# Verify an existing build without regenerating the demand.
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-simulation.ps1 -SkipDemand

# Regenerate only reachability selections and demand/routes, without rebuilding OSRM/SUMO.
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-simulation.ps1 -ForceDemand
```

`-ForceRebuild` rebuilds the large OSRM/SUMO networks and should be used only when the pinned input
or build settings change. The script fails on a missing source, hash mismatch, header-only route
file, missing route, changed endpoint, or route-count mismatch.

The intended generated evidence is:

- OSRM MLD sidecars under `simulation/network/mumbai.osrm.*`;
- `mumbai.net.xml`, `components.txt`, and `components-results.txt`;
- two directed-reachability selections, `demo.trips.xml`, and `demo.rou.xml`;
- `demand-manifest.json`, which records the exact selection and route checks; and
- `generated-manifest.json`, which hashes only intended outputs plus the source lock, configuration,
  PMTiles map, and demand generator. It deliberately does not hash itself, logs, router alternatives,
  or ad-hoc diagnostics.

## Demand method and directed-connectivity check

The 99.99% largest-component result is only a broad topology check; it does not imply that a road
edge is reachable in both directions. For example, the nearest pair around one inspected coordinate
contained a source-like direction that reached 213,043 passenger edges while only that edge could
reach it in reverse.

The reproducible topology scenario therefore uses passenger edge `1296291180#5` as a fixed pilot
anchor and computes both sets with SUMO `netcheck.py`:

1. passenger edges reachable *from* the anchor;
2. passenger edges that can reach *the anchor*; and
3. their intersection, which is mutually reachable through the anchor.

For the locked snapshot, the sets contain 213,041 and 213,077 edges; their intersection contains
185,443 non-anchor edges. `scripts/generate_sumo_demand.py` ranks this pool by
`SHA256("20260801:" + edge_id)`, selects 24 disjoint origin/destination pairs, and schedules one
vehicle every 25 seconds. This is deterministic topology-test demand, not a geographic,
population-weighted, time-of-day, or observed-traffic sample.

Sampling and routing run in separate pinned containers. `duarouter` deliberately uses one routing
workspace: four routing threads over this 240,788-edge graph repeatedly left header-only output
under the 8 GiB teaching-VM budget. `--remove-loops` is also omitted because it may trim declared trip
endpoints. The validator requires all 24 IDs, explicit paths with at least two edges, and exact
origin/destination preservation. The current paths contain 50 to 322 edges (median 149.5).

The current 600-second smoke loaded and inserted all 24 vehicles. One completed before the fixed
cutoff and 23 were still running; SUMO reported zero teleports, collisions, emergency stops, and
emergency-braking events. Those counts prove only that this artifact loads and advances. They are
not a mobility-performance result because the short cutoff censors 23 trips.

SUMO also reports one incompatible automatically imported traffic-light program at
`joinedS_6165302134_cluster_11045894710_1966835463` (mutual conflict between link indices 11 and
15). This warning is retained as evidence, not suppressed. Any traffic-signal experiment remains
blocked until the team audits and repairs or excludes that topology under a new network version.

## Runtime checks

Run SUMO to completion without TraCI:

```powershell
$network = (Resolve-Path .\simulation\network).Path
$config = (Resolve-Path .\simulation\config\demo.sumocfg).Path
$sumo = 'ghcr.io/eclipse-sumo/sumo:v1_27_1@sha256:87623396d3501ca8d0ac25154e202bc38baa55a31c724e4dfd6ae60f297c6bf2'
docker run --rm `
  --mount "type=bind,source=$network,target=/data,readonly" `
  --mount "type=bind,source=$(Split-Path $config),target=/config,readonly" `
  $sumo sumo --configuration-file /config/demo.sumocfg --route-steps 0
```

Start the local simulation profile:

```powershell
docker compose --env-file .env.local --profile simulation up -d osrm sumo
docker compose --env-file .env.local --profile simulation ps osrm sumo
```

The Compose SUMO process loads the verified network, configuration, and routes, opens the internal
TraCI port `8813`, and waits for a client. It does not use `--start`, so it remains available rather
than consuming the 600-second scenario before a controller connects. The current project has no
authorized TraCI signal-priority controller; the healthy waiting process is runtime evidence only.

Alternatively, `scripts/run-local.ps1 -WithSimulation` checks all required files before enabling the
profile. OSRM remains static snapshot routing, and all signal-priority claims stay blocked until the
separate controller, policy gates, topology audit, and safety experiments exist.
