# Security policy

## Safety-critical scope

This is a simulation-only academic prototype. It is not suitable for real emergency, clinical,
hospital, fleet, navigation, or traffic-signal use. If there is a real emergency, contact the
appropriate local emergency service; do not report it through this project.

The repository has no supported production release or bug-bounty program. Security fixes apply to
the current research branch after review and regression testing. A local demo passing tests is not a
security certification.

## Reporting a vulnerability

Report privately to the repository owner, project supervisor, and designated T5 security lead using
the institution's approved private channel. Do not open a public issue for a vulnerability that
could expose a secret, participant record, object identifier, internal URL, exploit, or unredacted
log. Include:

- affected commit/version and component;
- prerequisite role/profile and synthetic reproduction steps;
- expected versus observed boundary;
- sanitized impact/evidence; and
- whether a key, external request, participant unit, or stored artifact may be affected.

Do not test against real emergency services, hospitals, vehicles, signals, unrelated accounts, or
third-party data. Do not upload real personal/medical data. Do not make a billable OpenAI call or
download/publish a model/data artifact solely to prove a report without owner authorization.

The team will acknowledge through the same private channel, preserve evidence, assess severity,
contain/rotate where needed, and coordinate disclosure after a verified fix. Academic deadlines do
not override safe disclosure.

## Secrets

- Never commit or paste OpenAI keys, passwords, tokens, database URLs containing credentials,
  object-store keys, consent/withdrawal tokens, or HMAC/backup keys.
- Use `scripts/setup-dev-secrets.ps1`; it accepts the OpenAI key through a hidden prompt and writes
  ignored local secret files.
- Never put a key in `.env.local`, frontend code, Compose YAML, screenshots, logs, test fixtures,
  database rows, support bundles, or research exports.
- The deny-by-default `.dockerignore` admits only declared application/build inputs, excluding local
  secrets, runtime data, databases, and generated frontend output from the BuildKit context. Keep a
  build-context canary/inspection as a release gate; the current machine has not built the images.
- On suspected exposure, disable egress, revoke/rotate the key, inspect provider usage/attempt IDs,
  preserve sanitized evidence, and notify the owner/supervisor. Do not merely delete the file.
- Secret scanning is required before release, but a clean scanner result is not proof of absence.

## Data classes

The initial remote-provider allowlist is fully synthetic minimized scenario text. The following must
never reach OpenAI under the current protocol: audio, participant/contact/consent data,
participant-derived transcript/paraphrase, private or real-incident-linked address/coordinates,
object keys, patient/real emergency content, or arbitrary user files.

Participant research is prohibited until written ethics approval and the complete consent, fenced
broker/gateway, withdrawal/retention, contributor lineage/freeze, backup/restore, and sole-active
handoff suite pass. The `research` Compose profile only demonstrates storage network separation.

The implemented operational-audio route is narrower than participant collection: it accepts only
byte-exact chunks from the repository's approved synthetic-asset manifest. Its one current waveform
is project-authored, non-speech conformance media, and its displayed text is an authored reference,
not an ASR result. This allow-list does not authorize a microphone, arbitrary upload, participant
recording, or claim of speech-recognition accuracy. The separate local `faster-whisper` adapter has
fail-closed readiness behavior, but this repository provides no model artifact or verified digest.

If real or participant data is unexpectedly received: stop processing and collection; isolate the
affected path; preserve access and timing evidence without duplicating content; notify the
supervisor/ethics/security contacts; follow approved withdrawal/breach procedures; and verify
deletion/retention rather than promising it.

## Current known boundaries

- Default API identity uses local `X-Demo-*` headers. It is not authentication; do not expose that
  mode publicly. When demo auth is disabled, API dependencies use the implemented fail-closed RS256
  OIDC bearer validator with configured issuer, audience, JWKS URL/host allow-list, roles, and
  optional fictional hospital/ambulance claims. Operational incident enumeration is filtered in the
  database for hospital/crew identities; snapshots, events, and routes enforce incident scope;
  research-run reads are limited to researcher/auditor roles or the documented admin override. The
  browser still does not acquire, refresh, or attach OIDC tokens and does not consume the WebSocket.
- The WebSocket authenticates before acceptance, rejects researcher-wide operational access, and
  enforces an origin allow-list, role/incident scope, a connection ceiling, and a message-size
  ceiling. While connected it periodically revalidates the bearer identity and incident scope and
  consumes disconnect frames so a revoked/changed identity or closed client does not retain the
  original stream indefinitely.
- Production configuration validation rejects demo authentication, unenforced idempotency,
  automatic schema creation, SQLite, non-HTTPS public/CORS origins, and a non-HTTPS issuer. These
  settings also require an HTTPS JWKS URL whose host is allow-listed and whose path matches the
  configured issuer realm, with no credentials, query, or fragment. These server-side guards are
  not evidence of a production deployment. The Keycloak realm JSON declares an API audience and
  resource-scope mappers, but the realm/token/browser flow has not run.
- SQLite is a developer database; PostgreSQL concurrency/security evidence remains required.
- Browser login/session handling and WebSocket reconnect/reducer behavior, CSRF assessment, general
  HTTP rate limiting and payload limits beyond the implemented idempotency-body/WebSocket bounds,
  audit immutability, outbox recovery, and the sensitive lifecycle remain release gates as recorded
  in `docs/traceability-matrix.csv`.
- Idempotency middleware authenticates before allocating a record and fingerprints the request with
  the verified subject namespace plus current roles and fictional hospital/ambulance scopes. A key
  cannot replay a response after that authorization context changes, and 401/403 outcomes are
  removed rather than cached. It also caps buffered bodies and converts an expired pending record
  into a terminal outcome-unknown response requiring reconciliation instead of re-executing it.
  This is reference protection, not target-PostgreSQL crash/concurrency evidence.
- If permission semantics change while the same claims remain valid, the idempotency authorization
  policy marker must be version-bumped; otherwise a same-claims cached success may retain the old
  interpretation. Scope authorization and the subsequent snapshot/event/route fetch are also
  separate operations, leaving a narrow state-change TOCTOU window that target transactional policy
  must close or explicitly tolerate.
- Periodically validating the same signed bearer does not provide immediate JWT revocation; access
  remains bounded by token expiry unless a future revocation/introspection mechanism is added.
- Compose currently reaches Keycloak's JWKS endpoint over an internal HTTP development URL.
  `APP_ENV=production` correctly rejects that setting; a production-like run needs an allow-listed
  HTTPS issuer/JWKS path and cannot relabel the current Compose identity transport as production.
- The Ollama adapter accepts only configured allow-listed HTTP(S) hosts and disables redirects and
  environment-proxy inheritance. No reviewed Ollama model artifact/digest is supplied.
- OpenAI admission enforces a conservative input-character/estimated-token fence and an in-process
  concurrency semaphore. It makes one atomic worst-case reservation for the complete logical
  invocation, sized to cover its configured retry and schema-repair envelope; it does not reserve
  separately before each provider attempt. PostgreSQL concurrency and live usage reconciliation
  remain unverified.
- The SUMO Compose image has an official tag-plus-digest pin, but most other images still use
  mutable development tags. One pinned image is not a reviewed SBOM or supply-chain release.
- A local-origin-allow-listed OSRM adapter exists and fails to a labelled geodesic route, but no
  audited Mumbai OSRM artifact is present. SUMO artifacts/controller evidence are absent; no traffic
  actuator exists.
- OpenAI is optional and metered. `store: false` is not a guaranteed zero-retention control, and no
  live OpenAI request has been verified as part of this repository audit.
- Docker is unavailable and WSL is not installed on the current verification machine; Compose,
  Keycloak, PostgreSQL, OSRM, SUMO, and container-network controls have not been runtime-validated
  here.
- The API image declares owned runtime audio directories and Compose mounts a named runtime volume.
  This addresses the static non-root write path, but the containerized audio flow has not run here.
- `scripts/run-local-lite.ps1` is the supported current laptop path, bound to loopback with SQLite
  and demo identity. It reads any OpenAI key only from the ignored secret file and makes no provider
  call at startup. `-AllowProviderFallbackOnly` is an explicit no-key mode, not evidence that a
  remote or local model is ready.

Bind development services to loopback, use only fictional data, and do not deploy the current
profile to a public network.

## Required security checks for changes

At minimum run backend tests/lint/type checking and frontend tests/type checking/build. Changes to
auth, provider policy, budget, storage, participant lifecycle, persistence, events, workflow,
routing/signals, or export require domain-specific negative tests and a second reviewer. Release
evidence additionally requires dependency/image SBOM and licence review, secret scan, object-scope
tests, malformed/media and size/rate tests, egress canaries, fault recovery, backup/restore/deletion,
generated-contract drift checks, migration execution on the target database, and an independent
clean build. Repository CI automates a useful subset of these checks; a CI pass is not a production
security assessment.
