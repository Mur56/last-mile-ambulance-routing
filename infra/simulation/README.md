# Simulation profile

The optional `simulation` Compose profile runs the pinned local OSRM and SUMO services. Its
generated inputs are intentionally excluded from Git and must be reproduced or verified from the
locked Mumbai source snapshot with `scripts/setup-simulation.ps1`:

- `simulation/network/mumbai.osrm.*` MLD sidecars;
- `simulation/network/mumbai.net.xml`, `demo.trips.xml`, and `demo.rou.xml`; and
- `simulation/config/demo.sumocfg` plus the hash/provenance manifests.

The profile is intentionally not part of default startup. Its 24-trip scenario is deterministic
directed-connectivity/runtime evidence, not calibrated Mumbai traffic. SUMO waits on its internal
TraCI port for a client, but this repository has no authorized priority controller. One imported
traffic-light conflict remains an explicit blocker for signal experiments. See
`docs/runbooks/simulation.md` for the frozen method, hashes, results, and claim limits.
