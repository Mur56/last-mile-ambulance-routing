# Reproducibility status

## Reproducible today

- Python dependency resolution is captured in `uv.lock`; Python 3.11.8 is the user-confirmed local
  runtime.
- Frontend dependency resolution is captured in `frontend/pnpm-lock.yaml` and the package manager
  version is declared in `frontend/package.json`.
- The offline smoke creates a temporary SQLite database, uses one synthetic scenario, deliberately
  supplies no OpenAI key, follows deterministic fallback, and asserts zero external calls.
- Unit/contract/integration tests cover domain invariants, agent proposals, provider policy,
  exact-hash rate-card loading, HTTP workflow, stale versions, idempotency, offer expiry, OIDC token
  validation, production/JWKS-configuration guards, database-filtered operational read scope,
  authorization-bound replay, WebSocket origin/scope/size/revalidation/disconnect behavior, the
  OSRM adapter, synthetic audio, and deterministic research metrics.
- The OpenAI rate card is a dated local JSON file loaded only with an expected SHA-256.
- A synthetic-only live OpenAI Responses request has completed through the fixed-destination egress
  proxy using the configured US endpoint. The attempt persisted strict-schema outcome, prompt and
  rate-card provenance, token usage, latency, and a committed micro-USD budget entry; no participant
  data was used or authorized.
- Exactly five proposal-only agents are registered. Their bounded proposals, deterministic safety
  verdicts, role/version-bound human gates, authorized commands, separate idempotent commits,
  checkpoints, timers, events, and outbox rows are persisted and recovery-tested. Commit effects are
  explicitly `ORCHESTRATION_STATE_ONLY`; no external actuator or normal business aggregate is
  invoked by the agent runtime.
- The synthetic-audio test asset, chunk plan, authored reference script, generator configuration,
  and licence statement have stable hashes. Finalization accepts only the byte-exact approved
  non-speech waveform; it does not claim ASR.
- Participant-free benchmark runners compute intake, allocation, mathematical routing-priority,
  and duplicate-delivery outputs from code and seeds. The small English fixture has a committed
  manifest/hash. These are engineering benchmarks, not the full registered experiments.
- The repository contains an Alembic migration chain, generated OpenAPI/AsyncAPI artifacts with a
  drift check, and CI definitions for locked backend/frontend checks and Compose-model validation.
- Server-side reference security includes fail-closed production configuration validation,
  database-filtered scoped REST reads, and origin/incident/sequence/principal/token-expiry-bound
  WebSocket tickets stored only by hash and atomically consumed once from isolated Valkey. The
  browser implements Keycloak PKCE, bearer REST, validated event ordering/gap recovery, fresh-ticket
  reconnects, and REST polling fallback without placing credentials in URLs. Idempotency replay is
  bound to the current role/resource authorization fingerprint without cached 401/403 outcomes. It
  also includes bounded idempotency bodies/pending rows, an allow-listed
  proxy-independent Ollama origin, a deny-by-default Docker build context, and owned container
  audio paths. A secret-safe loopback protocol smoke passed real Keycloak S256 PKCE, signed bearer
  API access, Valkey ticket mint, WebSocket handshake, and replay rejection. This remains local HTTP
  development evidence, not GUI-browser, production-TLS, revocation, or penetration assurance.
- The Compose SUMO image is pinned to the official `v1_27_1` digest. A dated ODbL Mumbai source lock
  now generates hash-recorded OSRM MLD, PMTiles, and SUMO artifacts. A directed-connectivity audit,
  24/24 deterministic route validation, standalone SUMO load/run, live OSRM query, and combined
  profile health check passed. Demand is not calibrated, no controller exists, and one retained
  imported traffic-light conflict blocks signal experiments; other mutable image references remain
  freeze work.
- The opt-in observability profile uses tag-plus-digest pinned OpenTelemetry Collector, Prometheus,
  Loki, Tempo, and Grafana images. A local smoke correlated one W3C trace across the API response,
  a privacy-filtered Tempo span, and a fixed-body Loki metadata record; Prometheus reported all
  eight targets up and all 15 rules healthy; Grafana provisioned three data sources and three
  dashboards. The smoke also audits span/log/metric label allow-lists. This is local operational
  evidence, not production alert delivery or full UI/route/simulation instrumentation.

These facts support a local reference-build claim. They do not support a clean-clone/full-infra,
performance, fault-recovery, or research-result claim until the corresponding evidence is captured.

## Runtime profiles

| Profile | Dependencies | Permitted claim |
|---|---|---|
| Offline smoke | Python 3.11.8 and locked dependencies | Executable synthetic reference workflow with deterministic fallback and no external call |
| Windows lite launcher | Python 3.11.8, SQLite, Node 24, Corepack/pnpm | Currently runnable API plus operational role UI on loopback; explicit provider choice and optional deterministic-fallback-only startup; startup makes no provider call |
| Local frontend/API | Python, Node 24, Corepack/pnpm | Operational versioned role UI against the development API, or fail-safe read-only fixtures; demo identity only |
| Production-like browser/server auth | Configured issuer/audience/JWKS, Keycloak browser client, and isolated ephemeral Valkey | PKCE login, signed bearer REST, and hashed single-use WebSocket tickets with origin/incident/sequence/lifetime bounds and reconnect recovery passed a loopback protocol smoke. Production JWKS must be HTTPS, allow-listed, issuer-path-matching, and free of credentials/query/fragment. Same-claims replay still needs policy-version discipline, scope-check/fetch is not transactional, revocation is expiry-bounded, and Compose's HTTP realm is development-only; GUI browser automation, production TLS, and penetration evidence remain absent. |
| Compose app/OpenAI | Docker/Compose, secret files, network, paid API authorization | Synthetic-only remote adapter demonstration with recorded cost/provenance; never participant data |
| Compose observability | Docker/Compose and `-WithObservability` | Digest-pinned, internal Collector/Prometheus/Loki/Tempo plus loopback Grafana; correlated privacy-safe API trace/log and aggregate metrics are live-validated. No production alerting, multi-user access, or full frontend/route/simulation coverage is claimed. |
| Compose Ollama/local ASR | Docker/Compose plus separately verified model artifacts | Reproducible installers and fail-closed digest/licence checks exist, but both optional model artifacts remain intentionally unprovisioned on this machine. OpenAI operation does not require them. |
| Local OSRM | Self-hosted allow-listed OSRM plus hash-recorded Mumbai MLD artifact | Live local Mumbai route queries are reproducible; the application still falls visibly to `GEODESIC_DEMO_FALLBACK` when OSRM is absent or invalid. This is static snapshot routing, not live navigation. |
| Simulation | Hash-recorded OSRM/SUMO/PMTiles artifacts and deterministic topology demand | The 24-trip topology/runtime profile is runnable and verified. It is not calibrated traffic. No TraCI priority controller exists, and one imported signal conflict blocks signal experiments. |
| Participant research | Ethics approval and complete sensitive lifecycle controls | Currently prohibited; sensitive storage alone is insufficient |

On the current Windows verification machine, Docker Desktop 4.84.0 is running Docker Engine 29.6.2
on its internal `docker-desktop` WSL2 distribution. No separate Ubuntu distribution is installed or
required. The core Compose services (PostgreSQL/PostGIS, both Valkey instances, SeaweedFS, Keycloak,
the fixed-destination OpenAI egress proxy, API, frontend, and host ingress) have passed their health
checks, and the committed PostgreSQL migrations have executed through `e4b2c7d9a610`. The optional
observability and OSRM/SUMO topology profiles have also passed the bounded evidence described above.
This runtime evidence does not extend to Ollama/local-ASR, signal-priority safety, or ethics-gated
participant research.

The lite path is `scripts/run-local-lite.ps1`. It verifies the selected Python version, uses an
ignored local secret file, starts the API as a hidden loopback process, and tears it down with the
frontend. `-AllowProviderFallbackOnly` is required to choose the OpenAI route without a key. This
proves neither live OpenAI nor local-model readiness: provider calls happen only after an explicit
analysis action, and no call is made at launcher startup.

## Required frozen-run evidence

Every empirical run must bind its outputs to:

- full Git commit and clean/dirty state;
- Python/frontend lockfile hashes and container image digests;
- dataset version, split hash, scenario IDs, and all random seeds;
- network/tool/config/policy/prompt/schema hashes;
- provider, adapter/SDK, requested and resolved model/digest, parameters, and retry plan;
- remote data-policy version, rate-card hash/date/currency, attempt-level usage and cost ledger;
- reference hardware and cold/warm execution conditions;
- start/end timestamps, failures/censoring, immutable raw output hash, and analysis code hash; and
- protocol version and dated deviations.

Use [`../research/templates/run-manifest.yaml`](../research/templates/run-manifest.yaml). A field may
be `not_applicable` with a reason; it must not be omitted because it is inconvenient.

## Before experiment freeze

1. Replace the remaining mutable container tags with reviewed digests and generate source/image
   SBOMs; retain and independently verify the existing SUMO tag-plus-digest pin.
2. Run licence/provenance review for dependencies, models, OSM/map assets, fonts, noises, and binaries.
3. Preserve the completed PostgreSQL upgrade/downgrade evidence, then add the remaining target-DB
   concurrency and clean-machine reproduction runs.
4. Extend the implemented transactional outbox, compact checkpoints, authorized-command commits,
   browser OIDC, and scoped WebSocket recovery with leased tool workers, Valkey loss/rebuild,
   business-aggregate command effects, browser E2E, and fault/load evidence.
5. Preserve the completed common OSRM/SUMO hashes and topology run; repair the retained signal
   conflict and pass controller safety/fault tests before any priority experiment.
6. Provision and hash any selected local ASR/Ollama artifacts, then complete the selected dataset
   path: approved participant collection or a documented synthetic fallback. Never blur authored
   reference text, model transcription, and participant speech.
7. Freeze protocol, baselines, primary endpoints, margins, thresholds, seeds, splits, and statistics
   before opening final test labels.
8. Perform an independent clean-machine build and representative result reproduction.

External model output is not expected to be byte-identical in a future call. Preserve approved
provider request/output attempts as access-controlled, content-addressed replay artifacts so the
analysis can be rerun without spending money or relying on a changed service.
