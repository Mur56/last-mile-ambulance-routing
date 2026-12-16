# Infrastructure scaffold

This directory contains the reproducible local-development infrastructure for the project.

- `docker/`: Python 3.11.8 API and Node 24 frontend development images.
- `envoy/`: fixed-destination OpenAI CONNECT proxy for the pinned global/US official hosts; no host
  port is published.
- `keycloak/`: local realm, roles, and public browser client.
- `postgres/`: idempotent first-start database initialization.
- `seaweedfs/`: authenticated single-node development startup wrapper.
- `valkey/`: isolated durable-delivery and ephemeral-cache configurations.
- `simulation/`: boundary notes for the reproducible OSRM/SUMO topology profile.

The default runnable path is a local-development environment, not a production deployment. The
`research` profile remains unauthorized for participant data. The runnable `simulation` profile is
topology/runtime evidence only; signal experiments require the additional controls and topology
repair documented in the runbook.
