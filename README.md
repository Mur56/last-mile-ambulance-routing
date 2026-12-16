# Last Mile Mumbai

Last Mile Mumbai is a **simulation-only academic reference prototype** for a five-agent,
human-supervised emergency-coordination digital twin. It explores multilingual intake, joint
fictional ambulance–hospital allocation, expiring hospital reservations, two-leg routing, and
bounded traffic-priority decisions without connecting to any real emergency service, hospital,
vehicle, patient record, or traffic signal.

> **Safety boundary:** this is not an emergency service, medical device, clinical decision system,
> dispatch authority, navigation product, or municipal signal controller. Do not use it for a real
> emergency, diagnosis, treatment, ambulance dispatch, hospital booking, or signal control. All
> operational resources and scenarios are fictional or synthetic.

The authoritative design and research protocol is
[`last_mile_mumbai_fyp_master_spec.md`](last_mile_mumbai_fyp_master_spec.md). This README describes
what the repository currently demonstrates; the specification describes the intended final-year
project and release gates. A requirement is not complete merely because it appears in the
specification or Compose file.

## Honest implementation status

| Area | Current status | What that means |
|---|---|---|
| Typed FastAPI/SQLite reference workflow | Implemented reference slice | Draft, typed or approved synthetic-audio intake, provider routing, human confirmation, allocation/manual assignment, dispatch, replacement destination, hospital readiness/handoff, crew transitions/telemetry, two route legs, release/cancellation/close, events, and participant-free experiment runs are executable. |
| Five decision agents and human gates | Durable safety-gated orchestration reference | Exactly five proposal-only agents create bounded SQL-persisted decisions. A deterministic kernel can deny them; role/version-bound human approval creates a durable command but never auto-executes it; a separate idempotent commit rechecks safety and records the orchestration-version/event/outbox result. Compact checkpoints plus gate-expiry/command-watchdog timers recover at startup, and one test takes all five agents through this contract. The commit is currently `ORCHESTRATION_STATE_ONLY`: normal operational aggregate handlers are not yet driven by it, and no autonomous distributed/LangGraph claim is made. |
| Synthetic audio and local speech | Constrained reference path plus unprovisioned adapter | The operational audio API admits only byte-exact chunks of a pre-approved project-authored non-speech waveform and attaches its authored reference script; this is not ASR. A fail-closed `faster-whisper` adapter and readiness tests exist, but no local model artifact/digest is supplied and the operational fixture path does not invoke it. Browser microphone and participant audio remain prohibited. |
| Structured extraction providers | OpenAI live path verified; Ollama adapter unprovisioned | OpenAI Responses and Ollama adapters share a typed schema. Selection is explicit; failure never calls the other provider automatically. Ollama is restricted to an allow-listed origin with redirects and environment proxies disabled. OpenAI has input/token/concurrency/budget fences and an exact official-host egress allow-list. A fully synthetic live smoke succeeded through the US regional endpoint with strict-schema output and persisted usage/cost; Ollama is not yet installed or model-verified. |
| Role web application | Operational reference UI | React dispatcher, hospital, crew, and research views call the real versioned API with idempotency keys, role/scope development headers, post-mutation refresh, and a fail-safe read-only fixture mode. This is not browser E2E, accessibility, clinical-usability, or production-auth evidence. |
| Persistence, migrations, contracts, and CI | PostgreSQL plus transactional event delivery verified | SQLAlchemy models, Alembic migrations, generated OpenAPI/AsyncAPI artifacts, and CI checks exist. The migration chain and live OpenAI invocation/attempt/budget persistence have run on Docker PostgreSQL/PostGIS. Domain events and content-minimal outbox rows commit atomically; a separate retrying relay has delivered a live event to Valkey Streams. Compact workflow checkpoints/commands/timers and startup recovery are implemented; target leased workers, LangGraph checkpointer, concurrent resource-admission load, and consumer rebuild/replay remain incomplete. |
| Compose infrastructure | Core plus opt-in observability profile running | Docker Desktop's WSL2 engine runs PostgreSQL/PostGIS, two Valkey instances, ordinary SeaweedFS, Keycloak, fixed OpenAI egress, API, frontend, and loopback-only host ingress with healthy checks. The digest-pinned Collector/Prometheus/Loki/Tempo/Grafana profile is wired and live-validated: 8/8 Prometheus targets were up, all 15 rules were healthy, Grafana provisioned three data sources and three dashboards, and one privacy-filtered W3C trace correlated across the API response, Tempo, and Loki. It remains local operational evidence, not production monitoring or full UI/route/simulation instrumentation. Sensitive research and unprovisioned model profiles retain their separate gates. |
| Authentication and authorization | OIDC PKCE and scoped WebSocket ticket boundary implemented | Development defaults to explicit demo identity headers and production forbids them. The browser supports Keycloak Authorization Code + PKCE, in-memory access tokens, refresh/logout, claim-derived roles/scopes, bearer REST calls, and 401 invalidation. OIDC event connections mint an origin/incident/sequence/principal/token-expiry-bound ticket over authenticated REST, store only its hash in isolated Valkey, atomically consume it once as the sole WebSocket subprotocol, and never place a bearer or ticket in a URL. The server echoes the protocol, rechecks database scope, bounds connection/message lifetime, and rejects replay or scope mismatch. The client validates envelopes, deduplicates, detects gaps, mints a fresh ticket on reconnect, and retains authoritative REST polling when transport is unavailable. A secret-safe loopback protocol smoke passed real Keycloak S256 PKCE, signed bearer API access, ticket mint, WebSocket handshake, and replay rejection. GUI browser automation, production TLS, and penetration evidence remain absent. |
| Routing and signal simulation | Pinned Mumbai OSRM plus topology-test SUMO verified; signal control gated | One dated BBBike/OpenStreetMap snapshot now produces hash-recorded OSRM MLD, PMTiles, and SUMO artifacts. A live local OSRM route passed, 24/24 deterministic directed-reachability trips routed, and a standalone 600-second SUMO smoke loaded/inserted all 24 with no teleport/collision/emergency event. This is not calibrated or live traffic. There is no TraCI priority controller, and one retained imported traffic-light conflict blocks signal experiments until it is audited under a new network version. |
| Participant speech research | **Not authorized / not implemented** | Sensitive storage network separation is scaffolded only. Consent, broker/gateway, withdrawal, retention, freeze, backup, and handoff controls plus ethics approval are mandatory before collecting any human datum. |
| Research evidence | Executable synthetic engineering benchmarks only | The API/CLI compute deterministic participant-free intake, allocation, mathematical routing-priority, and duplicate-delivery metrics; usability correctly reports not run. The Mumbai network/demand run is topology and runtime evidence only. These are not the pre-registered full baselines, calibrated traffic or participant research, clinical evidence, or achieved protocol targets. |

Residual authorization limits remain: same-claims idempotency replay depends on deliberately bumping
its authorization-policy fingerprint when permission semantics change; incident scope-check and
subsequent fetch are not one transaction; bearer revocation is bounded by JWT expiry; and Compose's
HTTP internal Keycloak JWKS URL is development-only and is rejected by `APP_ENV=production`.

The detailed, machine-readable current mapping is
[`docs/traceability-matrix.csv`](docs/traceability-matrix.csv). Known deviations are in
[`docs/deviations.md`](docs/deviations.md).

## Local verification with Python 3.11.8

The user-selected local runtime is Python **3.11.8**. This differs from the master specification's
original Python 3.12 reference and is recorded as `DEV-001`.

Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install "uv==0.12.1"
.\.venv\Scripts\uv.exe sync --frozen --extra dev --extra speech --extra research
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check backend scripts
.\.venv\Scripts\python.exe -m mypy backend/app
.\.venv\Scripts\python.exe scripts/generate_contracts.py --check
.\.venv\Scripts\python.exe scripts/smoke_backend.py
.\.venv\Scripts\python.exe scripts/smoke_agent_workflow.py
```

The smoke script intentionally points OpenAI at a missing key. It exercises a complete synthetic
text-to-handoff flow through the deterministic fallback and asserts `external_api_calls: 0`.
`smoke_agent_workflow.py` independently uses a temporary SQLite database and no network call. It
takes all five owners through safety, a role-correct gate, durable authorization, separate commit,
event/outbox persistence, timer cancellation, and duplicate-commit replay. Its reported effect scope
is explicitly `ORCHESTRATION_STATE_ONLY`, not ambulance dispatch or signal actuation.

Frontend verification:

```powershell
Set-Location frontend
corepack.cmd pnpm install --frozen-lockfile
corepack.cmd pnpm run typecheck
corepack.cmd pnpm test
corepack.cmd pnpm run build
```

See [`frontend/README.md`](frontend/README.md) for UI behavior and role headers.

## Runnable no-Docker laptop path

The verified Windows laptop launcher uses Python 3.11.8, SQLite, the FastAPI process, and the Vite
frontend without Docker or WSL:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local-lite.ps1 `
  -Provider openai -AllowProviderFallbackOnly
```

`-AllowProviderFallbackOnly` is an explicit opt-in to start without an OpenAI secret; readiness then
keeps OpenAI unavailable while the backend's deterministic fallback remains available. Alternatively
select `-Provider ollama` after provisioning the local service/model, or use `-ApiOnly`. The launcher
binds to loopback, enforces
idempotency, stores development SQLite/log files under `.runtime`, keeps any OpenAI key in the
ignored secret file, and starts the API in a hidden process. Startup itself makes no provider call;
an OpenAI request can occur only after an operator selects analysis and supplies the UI's fresh
REMOTE acknowledgement. Stop the frontend with Ctrl+C so the launcher also stops its API process.

## Full local infrastructure

The full Compose profile requires Docker Engine/Compose (or a suitable Docker Desktop educational
installation on Windows). It is not required for the offline SQLite smoke.

Docker Desktop and its WSL2 engine are installed on the current Windows machine. A separate Ubuntu
distribution is not required. The core profile, PostgreSQL migrations, observability stack, and
optional pinned OSRM/SUMO topology profile are verified. Ollama remains unprovisioned, and the
research-sensitive profile is not authorized for participant data.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check-prerequisites.ps1
Copy-Item .env.example .env.local
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-dev-secrets.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1
```

The secrets prompt is hidden; never paste an API key into chat, source code, `.env.local`, logs, or
screenshots. The optional OpenAI mode is proprietary and metered. Ollama remains the intended
offline/open-source path, but its model artifact, digest, and licence must be installed and verified
before claiming a reproducible offline run. Provider modes and safe startup are documented in
[`docs/runbooks/local-development.md`](docs/runbooks/local-development.md).

Do not start `research` as if infrastructure were ethics authorization. The `simulation` profile is
runnable only as a participant-free topology/runtime test; it is not permission for real routing or
signal control. The exact boundaries are documented in
[`docs/runbooks/research-profiles.md`](docs/runbooks/research-profiles.md) and
[`docs/runbooks/simulation.md`](docs/runbooks/simulation.md).

The optional local observability stack is documented in
[`docs/runbooks/observability.md`](docs/runbooks/observability.md). Start it with
`scripts/run-local.ps1 -WithObservability`; normal startup leaves OTLP export disabled.

## Repository guide

| Path | Purpose |
|---|---|
| `backend/app/agents/` | Exactly five proposal-only decision agents |
| `config/agent-prompts/`, `backend/app/agent_prompts/` | Five versioned reviewed prompt/policy cards plus their integrity-checking loader |
| `config/extraction-prompts/` | Shared hash-pinned intake tool prompt actually used by OpenAI and Ollama |
| `backend/app/domain/` | Deterministic incident/resource/reservation/routing/signal rules |
| `backend/app/workflow/` | Human gates, safety verdicts, command intents, cancellation coordination |
| `backend/app/adapters/extraction/` | Shared extraction contract, deterministic baseline, Ollama/OpenAI adapters, rate card |
| `backend/app/adapters/speech/`, `backend/app/audio/` | Unprovisioned local ASR adapter and manifest-only synthetic audio boundary |
| `backend/app/agent_runtime/` | Exactly-five registry, durable proposals, and audited human gates without auto-execution |
| `backend/app/research/`, `data/synthetic/` | Executable participant-free benchmark code and small frozen authored fixture |
| `backend/app/api/` | Typed REST contracts and role/scope checks |
| `backend/migrations/` | Committed Alembic chain, verified at `e4b2c7d9a610` on local PostgreSQL/PostGIS |
| `frontend/` | React/TypeScript role console |
| `contracts/` | Generated OpenAPI and AsyncAPI reference artifacts |
| `.github/workflows/ci.yml` | Locked backend/frontend/contract/Compose-model checks |
| `infra/`, `compose.yaml` | Local-development infrastructure scaffold |
| `docs/architecture/` | Current architecture, trust boundaries, and reproducibility status |
| `docs/research/` | Literature protocol, research plan, dataset/annotation, ethics, statistics, schedule, risks, and claim limits |
| `docs/traceability-matrix.csv` | Requirement-to-code/test/evidence status |

## Academic use and reproducibility

Start with [`docs/research/README.md`](docs/research/README.md). It separates:

- pre-registered confirmatory questions from exploratory questions;
- frozen targets from observed results;
- synthetic engineering evidence from future ethics-gated participant research; and
- implemented artifacts from planned release evidence.

Never edit a result to fit a target. Preserve failures, timeouts, negative findings, protocol
deviations, exact seeds, lockfile hashes, provider attempts, and immutable raw exports. OpenAI
outputs used in an approved experiment must be captured as replay artifacts so reproduction does
not require another paid or potentially changed external call.

## Licence and contribution

Repository-authored application and documentation code is offered under Apache-2.0; see
[`LICENSE`](LICENSE). Dependencies, containers, models, map data, fonts, noise, and other artifacts
retain their own licences. The current notice inventory is preliminary and is **not** a release-grade
licence audit; see [`LICENSE_POLICY.md`](LICENSE_POLICY.md) and
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

Security reporting and safe-development rules are in [`SECURITY.md`](SECURITY.md). Contribution,
testing, research-freeze, and claim-review rules are in [`CONTRIBUTING.md`](CONTRIBUTING.md).
