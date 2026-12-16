# Contributing

Contributions are welcome for the academic simulation, subject to its safety, research, and licence
boundaries.

## Non-negotiable boundaries

- Use only fictional/synthetic operational data. Never add a real emergency call, patient record,
  exact private address, hospital feed, ambulance credential, or signal credential.
- Do not collect participant data without written ethics approval and every sensitive-lifecycle gate.
- Exactly five decision agents propose. Their proposals and human-gate decisions are durable audit
  records, but even an approved proposal never auto-executes; only version-checking application
  handlers commit operational state.
- No code may call a second model provider automatically after failure.
- Never weaken a safety/privacy rule, test, or claim to meet a deadline.
- Thresholds are targets until immutable empirical evidence exists. Preserve negative results.
- Do not add an external/billable call to ordinary tests. External synthetic smoke requires explicit
  approval, a marked test, hard budget, and recorded attempts.
- Do not add unreviewed dependencies, models, binaries, datasets, maps, fonts, icons, noise, or media.
- Do not turn the manifest-only synthetic-audio conformance route into arbitrary upload or
  microphone capture. Its authored reference text is not ASR output. A local ASR change must remain
  fail closed when the reviewed model artifact/digest is absent.

## Setup

Windows with the user-selected Python 3.11.8:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install "uv==0.12.1"
.\.venv\Scripts\uv.exe sync --frozen --extra dev --extra speech --extra research
Set-Location frontend
corepack.cmd pnpm install --frozen-lockfile
```

See `README.md` and `docs/runbooks/local-development.md` for offline smoke and optional Compose
profiles. Secret values belong only in ignored files created by `scripts/setup-dev-secrets.ps1`.
On a Windows machine without Docker/WSL, use `scripts/run-local-lite.ps1`; choose the provider
explicitly and use `-AllowProviderFallbackOnly` only when deliberately starting the OpenAI route
without a key. The launcher makes no provider request at startup.

## Change workflow

1. Link an issue/work item to one or more FR/NFR/RQ/risk IDs and a milestone.
2. State the current behavior, intended behavior, safety/privacy impact, and acceptance evidence.
3. For architecture decisions, add/update an ADR or deviation. For an experiment change after
   protocol freeze, add a dated amendment; never overwrite the frozen protocol.
4. Add the smallest typed implementation and positive/negative tests.
5. Update `docs/traceability-matrix.csv`, relevant runbooks/cards, and licence/provenance inventory.
6. Request a cross-role reviewer. T5 plus the domain lead reviews safety/security/policy changes;
   T5 cannot self-approve a release gate.
7. Keep branches/changes small and integrate continuously.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check backend scripts
.\.venv\Scripts\python.exe -m mypy backend/app
.\.venv\Scripts\python.exe scripts/generate_contracts.py --check
.\.venv\Scripts\python.exe scripts/smoke_backend.py
Set-Location frontend
corepack.cmd pnpm run typecheck
corepack.cmd pnpm test
corepack.cmd pnpm run build
```

The offline smoke must continue to report zero external API calls. Add PostgreSQL, concurrency,
Compose, browser E2E, fault, security, accessibility, performance, or simulation evidence when the
change touches those claims. Do not convert a skipped/infrastructure-absent test into a pass.
GitHub CI runs the locked backend checks with a coverage gate, contract-drift verification,
frontend checks/build, and Compose model validation; do not describe those jobs as proof that the
full container stack or target database ran.

## Code and contract rules

- Maintain Python 3.11 compatibility until `DEV-001` is deliberately closed with a new lock/test
  run. Keep strict types, explicit schemas, reason codes, versions, idempotency, and fail-closed
  defaults.
- Do not expose sessions/credentials/tools in agent proposal types or persist hidden chain-of-thought.
- Mutations recheck authorization/object scope, expected version, policy/config version, and
  idempotency at commit time.
- Domain truth belongs in PostgreSQL for target experiments; Valkey/cache/client state is
  reconstructible.
- Events use stable schema/sequence/provenance. Consumers tolerate at-least-once delivery.
- External effects require durable intent, bounded retry, attempt-level evidence, and reconciliation.
- UI labels simulation/degraded/stale/provider state without relying on colour alone.
- Keep development demo headers confined to development. Production-like server paths use bearer
  validation, and the WebSocket authenticates and applies origin/object-scope bounds. Do not claim
  production auth until the browser obtains/refreshes/attaches tokens for REST and WebSocket use,
  consumes the scoped stream safely, and the real Keycloak/TLS profile has been exercised.
- Update SQLAlchemy models, the Alembic migration chain, generated OpenAPI/AsyncAPI artifacts, and
  traceability together when a persistent/API/event contract changes.

## Research rules

Before final test access, freeze dataset/split, methods/baselines, code/config/model/prompt/schema,
thresholds/margins, seeds, endpoints, failure scoring, and statistics. Pilot/validation data may tune;
test data may not. Record every run with `docs/research/templates/run-manifest.yaml`, retain failures,
and generate results through code—not manual spreadsheet editing.

RQ6 and RQ7 are exploratory. OpenAI receives only the frozen approved synthetic partition; a
provider failure remains a result and cannot be silently replaced. Do not infer clinical benefit,
real-world savings, causal provider superiority, or fairness certification.

## Documentation and claims

Use the claim register in `docs/research/limitations-and-claim-register.md`. Identify each statement
as design intent, engineering target, measured result, or inference. Cite the immutable run/report
for every number. A reviewer who did not author the paragraph verifies its source and limitation.

## Licence

Contributions are submitted under Apache-2.0 unless a vendored file clearly carries its own
compatible terms. Record source, exact version/digest, SPDX expression, notice/attribution,
redistribution decision, and reviewer for every artifact. See `LICENSE_POLICY.md`. Do not paste code
or generated content whose licence/provenance is unknown.

## Pull-request checklist

- [ ] Linked FR/NFR/RQ/risk and acceptance evidence.
- [ ] No real/participant data, secret, or unapproved remote payload.
- [ ] Tests include failure/authorization/stale-version behavior where relevant.
- [ ] Offline smoke makes zero external calls.
- [ ] Traceability/runbook/ADR/deviation updated.
- [ ] Dependency/artifact provenance and licence reviewed.
- [ ] No target presented as achieved and no simulation result presented as clinical/real-world.
- [ ] Cross-role reviewer assigned; required safety/security reviewers approved.
