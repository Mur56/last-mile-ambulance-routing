# Architecture documentation

This directory documents the **current reference prototype**, not an asserted production system.
The normative target remains the master specification. When documentation and executable behavior
disagree, record a deviation and update the traceability matrix; do not silently upgrade a status.

The current reference includes exactly five proposal-only agents with durable proposal/gate audit,
a real versioned role UI, manifest-only byte-exact synthetic audio with authored reference text,
server-side REST/WebSocket OIDC and scope enforcement, database-filtered scoped operational reads,
authorization-bound idempotency replay, an optional local OSRM adapter, executable participant-free
benchmarks, Alembic migrations, generated contracts, and CI. It does **not**
include a provisioned local speech/Ollama model, browser OIDC or WebSocket consumption/recovery, a
runtime-verified Docker/Keycloak stack, audited Mumbai OSRM/SUMO artifacts, participant
authorization/data, a live OpenAI verification, or production deployment hardening.

## Documents

- [`system-and-trust-boundaries.md`](system-and-trust-boundaries.md): executable components,
  proposal/commit flow, data ownership, and security boundaries.
- [`five-agent-contract.md`](five-agent-contract.md): exactly five decision agents, their typed
  inputs/proposals, human gates, and current integration status.
- [`reproducibility-status.md`](reproducibility-status.md): runtime profiles, deterministic smoke,
  provider provenance, infrastructure blockers, and evidence required before experiment freeze.
- [`persistence-invariants.md`](persistence-invariants.md): active-assignment partial uniqueness,
  aggregate event ordering/causation, fail-closed simulation seed state, and concurrency evidence.

## Status vocabulary

| Label | Meaning |
|---|---|
| `IMPLEMENTED` | Executable code and at least one relevant automated check exist in this repository. |
| `PARTIAL` | A meaningful slice exists, but at least one normative behavior or assurance gate is absent. |
| `SCAFFOLD` | Configuration/interface exists but does not demonstrate end-to-end behavior. |
| `GATED` | Work must not begin until an external approval or safety prerequisite is satisfied. |
| `PLANNED` | Described by the master specification but not implemented. |

These labels describe evidence, not perceived completion percentage.
