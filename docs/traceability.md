# Requirement traceability

[`traceability-matrix.csv`](traceability-matrix.csv) is the machine-readable implementation-status
matrix for every `FR-*` and `NFR-*` in the master specification. It is an audit of the current
reference repository, not a declaration that all requirements are done.

## Status meanings

- `IMPLEMENTED_REFERENCE`: executable reference behavior plus relevant automated evidence exists;
  target-infrastructure assurance may still appear in `remaining_gap`.
- `PARTIAL`: a real slice exists, but one or more normative behaviors/evidence gates are missing.
- `SCAFFOLD`: configuration or interface exists without complete executable assurance.
- `GATED_NOT_IMPLEMENTED`: intentionally unavailable until ethics/safety prerequisites exist.
- `PLANNED`: no meaningful implementation evidence yet.

`BACKLOG-*` values are local stable tracking keys, not links to a hosted issue tracker. When the team
creates its shared issue board, replace each key with the real issue URL/ID while retaining the
requirement ID. Evidence paths point to source/tests/templates; a template or Compose declaration is
not a passing result. Update `last_reviewed` and preserve status history at every milestone.

## Current reconciliation highlights

- Exactly five proposal-only agents now persist deterministic safety verdicts, role/version-bound
  human gates, authorized commands, separate idempotent commits, checkpoints, timers, recovery,
  events, and outbox rows. The commit effect is explicitly `ORCHESTRATION_STATE_ONLY`; it does not
  invoke a normal business aggregate or external actuator.
- The operational React views call the real versioned API and refresh authoritative state; permitted
  fixture fallback is whole-dashboard and read-only. Browser PKCE/bearer plus scoped WebSocket
  transport are implemented and pass a loopback protocol smoke. GUI browser E2E, accessibility,
  production TLS, and penetration assurance remain unproven.
- Synthetic audio is an implemented byte-exact manifest-only conformance path. Its current waveform
  is non-speech and its text is authored reference data, not ASR. A hash-checking local-model
  installer exists, but the optional speech artifact is not installed.
- Server-side REST/WebSocket bearer and scope enforcement includes database-filtered hospital/crew
  incident lists, scoped snapshot/event/route reads, researcher/auditor research reads,
  authorization-bound idempotency replay without cached 401/403 outcomes, periodically revalidated
  WebSocket identity/scope, and strict production JWKS configuration. Browser PKCE, signed bearer
  API access, ticket mint, WebSocket handshake, and replay rejection passed against local Keycloak
  and Valkey. PostgreSQL migrations, transactional outbox delivery, one minimized live synthetic
  OpenAI call, observability, and pinned Mumbai OSRM/SUMO topology/runtime artifacts also have local
  evidence. None substitutes for production TLS/HA, calibrated traffic or controller safety,
  participant authorization, registered full experiments, or production hardening.
- Residual server-auth limits remain recorded rather than hidden: same-claims idempotency requires
  authorization-policy version discipline, scope-check/fetch has a narrow TOCTOU window, JWT
  revocation is bounded by expiry, and Compose's HTTP internal JWKS transport is development-only.
- `scripts/run-local-lite.ps1` remains the no-Docker loopback SQLite/API/frontend path and makes no
  provider call at startup. The current Windows machine also runs Docker Desktop on its internal
  `docker-desktop` WSL2 distribution without Ubuntu; the app, PostgreSQL/Valkey/SeaweedFS/Keycloak,
  observability, OSRM, and SUMO topology profiles have bounded runtime evidence.

No automated-test total is part of a requirement status; totals change as coverage grows. Evidence
identifies suites and enforced gates instead.

## Closure rule

A row becomes complete only when its normative behavior works on the intended profile, positive and
negative tests pass, evidence is stored, licence/security/privacy gates pass, and an independent
reviewer signs it. “The code exists,” “the UI shows it,” and “the container started” are insufficient
for concurrency, fault recovery, research, or safety claims.
