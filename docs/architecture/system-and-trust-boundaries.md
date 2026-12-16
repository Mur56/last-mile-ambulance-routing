# System and trust boundaries

## Context

The system models a fictional incident from authored text through human-confirmed intake, a
constraint-filtered ambulance–hospital proposal, dispatcher dispatch approval, hospital
reservation, crew progress, and incident closure. It is a digital-twin classroom prototype. No
adapter owns credentials for a real emergency, clinical, fleet, navigation, or signal system.

```mermaid
flowchart LR
    D[Dispatcher UI] -->|versioned idempotent commands| API[FastAPI reference API]
    H[Hospital UI] -->|offer / readiness / handoff commands| API
    C[Crew UI] -->|ack / phase / telemetry commands| API
    R[Research UI] -->|participant-free experiment commands| API
    API --> DB[(SQLite dev or PostgreSQL target)]
    API --> A[Approved byte-exact synthetic audio]
    A -->|authored reference, not ASR| API
    API --> F[Exactly-five proposal runtime]
    F -->|persist proposal + human gate; no execution| DB
    API --> X{Explicit extraction provider}
    X -->|local only| O[Ollama adapter]
    X -->|synthetic-only + budget + key| P[OpenAI Responses adapter]
    X -->|typed failure| B[Deterministic baseline / manual review]
    API --> E[Role-guarded REST + origin/scoped polling WebSocket]
    API --> Q{Configured local OSRM?}
    Q -->|valid route| OR[OSRM route]
    Q -->|absent/failure| G[Labelled geodesic fallback]
    OR -. requires absent audited Mumbai artifacts .-> S[SUMO profile/controller]
    API -->|bounded OTLP; opt-in| OC[OpenTelemetry Collector]
    OC --> T[Tempo traces]
    OC --> L[Loki metadata logs]
    API -->|private aggregate metrics| M[Prometheus]
    M --> GF[Loopback-only Grafana]
    T --> GF
    L --> GF
```

## Proposal, validation, authorization, commit

The architectural safety rule is:

```text
observation → agent/model proposal → deterministic validation → named human gate
            → version recheck → domain commit → durable evidence
```

A model or agent proposal is never itself an external action. The deterministic domain state
machines reject invalid transitions, stale versions, unsafe route/signal states, and illegal
reservation changes. The current API service commits human-issued demo actions transactionally. The
exactly-five runtime also persists bounded agent proposals and role/version-bound gate decisions,
but approval explicitly does not execute an operational command. Transactional event/outbox writes
and the separate at-least-once Valkey Streams relay are implemented. Linking proposal/gate
provenance to a separately authorized commit, durable task/timer execution, consumer checkpoints,
and process-kill recovery are still `PARTIAL`.

## Sources of truth

| Concern | Current source | Target/release note |
|---|---|---|
| Incident/resource/reservation state | PostgreSQL/PostGIS in the Compose profile; SQLite only for bounded fast tests | The committed migration chain has run on the local PostgreSQL target; dedicated race/load evidence remains required. |
| Incident event history | Atomic `domain_events` plus `outbox_events` rows in PostgreSQL | A separate relay publishes content-minimal envelopes to Valkey Streams with stable event IDs and per-incident order; consumer replay/rebuild reconciliation remains required. |
| Agent proposal/gate audit | decisions, safety verdicts, compact checkpoints, human gates, commands, timers, events, and outbox rows | All five owners pass proposal-to-separate-commit with startup recovery. The committed effect remains `ORCHESTRATION_STATE_ONLY`: no actuator or normal business aggregate is invoked. |
| Approved synthetic audio | manifest rows, chunk/session records, object manifest, transcript provenance | Only an exact project-authored non-speech asset is admitted; arbitrary/browser/participant audio and operational ASR are unavailable. |
| Model/provider evidence | model invocation/attempt and budget rows | Protected content-addressed request/output artifacts remain required for frozen experiments. |
| Client state | role-aware database-filtered REST hydration plus validated event envelopes | The browser uses origin/principal/scope-bound single-use WebSocket tickets, sequence dedupe/gap recovery, fresh reconnect tickets, and REST polling fallback. Production-TLS browser and stream-loss/rebuild evidence remains required. |
| Routes | persisted route-plan rows plus hash-recorded Mumbai OSRM/SUMO manifests | The allow-listed local OSRM route passed and falls visibly to `GEODESIC_DEMO_FALLBACK` when unavailable. SUMO topology demand is runnable, but is uncalibrated and has no safe signal controller. |
| Research results | experiment-run rows plus deterministic benchmark/topology code | Metrics are genuinely computed on small participant-free generators/fixtures and one Mumbai topology scenario, but are not the registered full baselines, calibrated traffic, participant, or clinical results. |

Valkey is never authoritative. Event creation succeeds when Valkey is unavailable because the
PostgreSQL transaction records both the domain event and pending delivery. Relay retry, duplicate
stable IDs, ordering, and a live delivery have evidence; complete consumer rebuild/replay
reconciliation after deleting both Valkey instances is not yet release evidence.

## Observability boundary

OTLP export is disabled in the default lightweight profile. When explicitly enabled, the API sends
only bounded operational spans and fixed-body metadata logs to an internal Collector. Incoming
W3C `traceparent` may establish correlation; baggage is never accepted. General application logs,
exception events, bodies, URLs, identifiers, prompts, transcripts, object keys, identity claims,
and correlation IDs are not OTLP inputs. The Collector applies a second resource/attribute
allow-list before forwarding traces to Tempo and logs to Loki.

Prometheus scrapes the internal API and outbox relay endpoints and removes path-, identifier-,
address-, participant-, patient-, and transcript-like labels before storage. Grafana reaches only
the three internal stores and is exposed through the loopback fixed ingress as anonymous Viewer.
The 24-hour local retention and memory limits bound laptop evidence; they do not implement
production access control, external alert notification, HA, or backup/restore.

## Identity and authorization boundary

Development mode uses `X-Demo-*` headers and role checks; hospital and crew routes additionally
require object scope. These headers are not authentication and the frontend sends them only in its
development build. With demo auth disabled, REST dependencies invoke the implemented RS256 bearer
validator, which pins issuer, audience, algorithms, JWKS URL/host policy, token lifetime, subject,
roles, and optional hospital/ambulance claims and fails closed.

Operational incident enumeration applies hospital/ambulance joins and scope predicates in the
database for hospital/crew identities. Incident snapshot, event, and route reads revalidate the
specific incident scope; researchers cannot enumerate operational incidents, while research-run
reads require researcher/auditor access or the documented admin override. Dispatcher/admin and the
explicitly read-capable auditor retain the declared global operational view.

This remains a reference login boundary, not a complete production identity system. The React
client implements Authorization Code + S256 PKCE, in-memory tokens, refresh/logout, bearer REST,
claim-derived views, fresh scoped tickets, WebSocket subscribe/reconnect/dedupe/gap detection, and
REST fallback. The `/ws/v1/events` endpoint accepts only a hashed, 30-second, single-use ticket
minted by authenticated REST; it binds origin, principal, incident, sequence, scope, and token
expiry, rechecks database scope, bounds connection/message lifetime, and rejects replay. A
secret-safe loopback smoke exercised real Keycloak login/code exchange, signed bearer API access,
ticket mint, WebSocket handshake, and replay rejection. This is local HTTP protocol evidence, not
GUI-browser automation, production TLS, immediate revocation, HA, or penetration assurance.

Production settings fail closed against demo authentication, optional idempotency, automatic schema
creation, SQLite, non-HTTPS public/CORS origins, and a non-HTTPS issuer. The production JWKS URL must
also use HTTPS, have an allow-listed host and issuer-matching realm path, and contain no credentials,
query, or fragment. Idempotency processing authenticates first, bounds request bodies, and includes
the current roles and fictional resource scopes in the request fingerprint. Authorization changes
cannot replay an earlier result, 401/403 responses are not cached, and an expired pending record
becomes a terminal outcome-unknown reconciliation response without re-execution. Those are reference
server controls, not production or PostgreSQL fault proof.

Four residual boundaries remain. The idempotency fingerprint contains an authorization-policy
version that must change whenever same-claims permission semantics change. Incident scope checking
and the subsequent snapshot/event/route fetch do not share one transaction, leaving a narrow TOCTOU
window. Periodic bearer validation does not make signed-JWT revocation immediate; the current bound
is token expiry. Finally, Compose uses an internal HTTP Keycloak JWKS URL for development, while
`APP_ENV=production` requires HTTPS and rejects that profile unchanged.

## Operational frontend boundary

The four role views issue real canonical API commands with idempotency keys and `If-Match` for
versioned resources, then reload authoritative read models. Dispatcher, hospital, crew, and
participant-free research actions are operational within the academic simulation. If any required
read fails in an allowed fixture environment, the whole dashboard switches to one read-only fixture
dataset; it never mixes live and fixture resources or mutates from fixture mode. This is useful
fail-safe behavior, not browser E2E, accessibility, production-auth, or clinical-usability evidence.

`scripts/run-local-lite.ps1` is the currently runnable laptop composition: loopback FastAPI and Vite
with SQLite, demo identity, idempotency enabled, a hidden API process, and explicit OpenAI/Ollama
selection. Its fallback-only opt-in permits startup without an OpenAI secret. Startup performs no
provider invocation; provider readiness and an operator's later analysis action remain separate.

## Synthetic audio and speech boundary

The operational audio API lists only approved manifest entries. It validates session/version,
declared content hash, exact chunk offset/length/hash, total bytes/hash, TTL, and quarantine paths;
failure purges the partial content. Successful finalization promotes the exact authored asset and
creates transcript provenance using `APPROVED_MANIFEST_AUTHORED_REFERENCE`. The current waveform is
explicitly non-speech and its script is not inferred from its bytes.

A separate `faster-whisper` adapter can load only a pre-provisioned local directory and reports
missing/incomplete artifacts without downloading a model. Adapter tests use doubles; the repository
contains no usable model artifact/digest, and the operational synthetic-audio route does not call
the adapter. Nothing here authorizes a microphone or participant-derived media.

## Structured-model boundary

Both extraction adapters receive a minimized canonical envelope and the same conservative schema.
They have no tools, database access, coordinates, object-store URL, or commit capability.

- Provider choice is explicit and immutable for one invocation.
- Failure may use the deterministic/manual path but never the other provider.
- Ollama accepts only configured allow-listed origins and follows neither redirects nor environment
  proxies; no reviewed model artifact/digest is supplied.
- Initial OpenAI eligibility is fully synthetic minimized text only.
- Raw audio, participant-derived text, private addresses, and real-incident content are denied.
- OpenAI requires a mounted server secret, approved data policy, exact rate-card hash, bounded
  input/output, an estimated-input fence, an in-process concurrency semaphore, explicit UI
  acknowledgement, and one atomic conservative budget reservation sized for the entire configured
  retry/repair envelope. It does not make a separate reservation per provider attempt.
- `store: false` is used, but is not described as guaranteed zero retention.

Tests use deterministic adapters/mocks and the offline smoke deliberately lacks a key. A separate
synthetic-only live smoke has also succeeded through the fixed-destination egress proxy and the US
OpenAI endpoint. Its strict-schema result, shared prompt version/hash, attempt status, token usage,
latency, rate-card provenance, and committed micro-USD cost are persisted. This authorizes neither
participant data nor automatic clinical/dispatch action.

The Docker build context is deny-by-default, excluding local secrets and runtime/generated data.
The non-root API image owns its audio runtime directories and Compose mounts a named runtime volume.
The container build and core Compose profile have runtime evidence on the current Windows/Docker
Desktop machine; the optional research, simulation, local-model, and observability profiles require
their own separate evidence before use.

## Storage and participant boundary

Ordinary and sensitive SeaweedFS instances are declared on different networks, volumes, and
credentials. The ordinary API is not attached to the sensitive network. This is useful separation,
but it is only a scaffold.

Participant research is `GATED` until all of the following exist and pass fault/conformance tests:

1. written ethics approval and versioned consent;
2. consent-gated research collection API and participant-scoped records;
3. bounded upload gateway and credential-owning fenced broker;
4. durable withdrawal receipt, two-custodian authorization, retention/deletion, and external
   tombstone evidence;
5. contributor lineage and crash-safe aggregate/model freeze;
6. dedicated frozen-artifact backup/restore and sole-active-environment handoff; and
7. independent security/privacy review.

Starting the `research` Compose profile does not satisfy these gates.

## Simulation boundary

No current code controls a real traffic signal. Priority records are fictional. A local-only OSRM
adapter can create/replan both route legs when configured, validates its origin/response, follows no
redirects, and safely falls back to labelled geodesic estimates. A dated BBBike/OpenStreetMap
snapshot now produces hash-recorded local OSRM MLD, PMTiles, and SUMO network artifacts. The live
OSRM service returned a route, and a deterministic 24-trip directed-connectivity scenario routed
24/24 trips and loaded in standalone SUMO. This is topology/runtime evidence only, not live or
calibrated traffic evidence. One automatically imported traffic-light program has a retained
conflict warning. The SUMO-only directional-priority controller and signal experiments remain
blocked until that topology is audited and clearance, max-red, arbitration, watchdog, kill-switch,
and restoration invariants pass under a new frozen network version.

## Failure behavior

Safe failure is visible and typed: provider errors, version conflicts, malformed or non-manifest
audio, expired offers, no feasible pair, unauthorized role/scope, OSRM failure, and invalid
transitions do not silently progress the incident.
Cancellation compensates active fictional assignments/reservations and restores simulated priority
records. Broader process-kill, queue-loss, DB interruption, object-store outage, and durable replay
claims remain pending until the target infrastructure and fault suite run.
