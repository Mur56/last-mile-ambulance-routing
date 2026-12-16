# Ethics, privacy, cybersecurity, and medical safety plan

## Current authorization

The executable project is approved only for fictional/synthetic development. **No human recording,
participant-derived text, usability session, real call, patient record, hospital/fleet feed, or real
signal interaction is authorized by this repository.** Written institutional ethics approval must
precede recruitment, recording, or usability work. Adviser review and ethics approval would not make
the software medically validated.

## Implemented technical boundary versus authorization

- The runtime has exactly five proposal-only agents. Their proposals and human-gate decisions are
  durable and role/version checked; approval records an audit decision and never auto-executes an
  operational action.
- The role UI issues real simulation API commands and permanently labels the non-clinical boundary.
  Development fixture fallback is a whole-dashboard read-only mode.
- Operational audio accepts only byte-exact bytes from one approved project manifest. The current
  waveform is non-speech and its text is an authored reference, not an ASR result. No microphone or
  arbitrary media path exists.
- A local `faster-whisper` adapter fails readiness when its model directory/artifacts are absent.
  This checkout contains no reviewed model artifact/digest and has produced no ASR result.
- Production-like bearer validation covers REST access, and the browser implements Keycloak
  Authorization Code + PKCE with in-memory tokens. Browser WebSockets exchange that bearer over
  authenticated REST for a hashed, short-lived, origin/incident/sequence-bound, atomically
  single-use Valkey ticket carried only as a WebSocket subprotocol. The server still applies
  role/incident-scope, connection, lifetime, and message-size bounds; the client validates events,
  handles gaps, remints on reconnect, and falls back to authoritative REST polling. This is
  reference implementation evidence, not production TLS, penetration-test, or clinical assurance.

These controls reduce accidental misuse; none supplies ethics approval, participant consent,
medical validation, production authorization, or permission to collect data.

## Ethics submission package

Submit the protocol, fictional scripts, recruitment/inclusion/exclusion, compensation, consent,
distress/stop procedure, storage/access, local processing, publication, withdrawal, retention,
breach response, and deletion/freeze limitation. Use adults only unless a separate minor protocol is
approved. Stop collection and notify the supervisor/ethics body after a consent breach, unexpected
identifying disclosure, participant distress, or security failure.

## Consent and participant rights

Consent must state that voice is identifiable; participation is voluntary; content is acted and
fictional; local ASR/model processing occurs; named roles can access raw recordings; public audio is
separately optional; retention/deletion dates apply; and the participant may stop/skip without
penalty. Provide an exact timezone-qualified withdrawal cutoff, high-entropy receipt token through a
separate approved channel, acknowledgement rules, and a recovery contact.

Local consent is never OpenAI consent. Under the initial protocol, raw audio and every
participant-derived transcript/paraphrase remain local even if pseudonymized. Future remote
processing requires a versioned ethics/privacy amendment and separate unbundled opt-in naming the
recipient category, purpose, minimized data, retention, and risks.

A timely request is one durably admitted at or before the participant's cutoff. Its trusted server
receipt marker must commit before acknowledgement and immediately blocks aggregate/model freeze
until independently resolved. Administrative delay cannot forfeit the right. A late request still
deletes reversible data where allowed, but consent must precisely disclose that influence may not be
removable from an output validly frozen after every cutoff and receipt/action resolution.

## Data minimization and separation

- Do not collect real addresses, health history, caste, religion, phone, government ID, patient
  data, video, or unnecessary biometric/demographic fields.
- Random participant IDs are pseudonyms, not anonymity. Encrypt and separate any contact map and
  delete it as early as approved.
- Participant rows/objects/derived items carry one `withdrawal_unit_id` in restricted storage.
- Keep consent separate from operational incidents and model results.
- Raw voice belongs only in `research-audio`; participant-derived transcripts/annotations/item
  outputs belong only in `research-sensitive-derived`; mixed training belongs only in
  `research-training`. None belongs in ordinary events, checkpoints, logs, or exports.
- Restrict raw voice to named custodians; use minimum-necessary roles and sensitive audit records
  without copying unit/content identifiers to ordinary logs.
- Encrypt transport and approved host/storage volumes; secrets remain outside Git and logs.

Participant-sensitive backup is off by default. If specifically approved, one participant backup
operation gets a fresh encrypted repository/credential/snapshot set registered externally. Mixed
pre-freeze work is never backed up. A committed frozen model may use a distinct environment-scoped
encrypted repository containing no contributor list/input/checkpoint/optimizer state.

Proposed maximum raw-voice retention is 90 days after final assessment, subject to ethics approval
and explicit consent. Verify deletion from active storage and approved backups. Preserve
reproducibility through hashes, code, manifests, approved annotations/aggregates, and model/config
provenance—not by silently retaining withdrawn data.

## Remote provider controls

Initial OpenAI eligibility is fully synthetic, minimized scenario text only. It excludes audio,
participant/contact/consent data, object keys, private or real-incident-linked addresses,
coordinates, and participant-derived text.

Before a remote logical invocation, verify selected provider, allowed data class/policy, explicit
operator acknowledgement, mounted server key, fixed official origin/egress, timeout, concurrency,
input/output limits, exact reviewed rate card, and atomic daily/project budget admission. The
implemented conservative reservation is sized once for the configured retry and schema-repair
envelope rather than reserved separately per provider attempt. Denial occurs before network I/O.
Use Responses with `store: false` and no tools, files, web search, background,
conversation object, or browser-side key. `store: false` is not a promise of zero retention.
Authentication, quota, and spend-limit errors are not blindly retried; no failure invokes Ollama.
The repository includes adapter/policy tests, not evidence of a live OpenAI request. Any live
synthetic conformance run needs explicit owner approval, a hard budget, sanitized attempt evidence,
and a dated protocol/deviation record.

## Medical-safety rules

1. Display “simulation only” persistently.
2. Require named human control over intake confirmation, dispatch, destination acceptance, phase
   changes, overrides, and closure.
3. Never diagnose, prescribe, recommend treatment/medication/dosage/blood/procedure, or predict
   prognosis.
4. Treat agent/model output as an evidence-linked uncertain proposal.
5. Fail unknown/ambiguous critical inputs to clarification or manual review.
6. Deterministic feasibility/safety policy overrides model/agent output.
7. Any checklist is immutable, adviser-authored, versioned, non-prescriptive, and revocable.
8. Audit decisions, corrections, denials, and versions; do not request hidden chain-of-thought.
9. Report subgroup/worst-group evidence without underpowered fairness certification.
10. Require new institutional, emergency-authority, clinical, privacy, security, and regulatory
    approvals for any real-world study.

## Preliminary hazards and release response

| Hazard | Control | Release consequence if control/evidence fails |
|---|---|---|
| Imagined/default location | phrase evidence, bounded local candidates, explicit map confirmation | disable automatic progression; typed/manual location only |
| Wrong category/urgency | schema allowlist, evidence/confidence, human confirmation, `UNKNOWN` | manual review; no dispatch proposal |
| Hallucinated clinical action | no clinical fields/tools; adviser-controlled non-prescriptive text | remove/disable offending content path |
| Double assignment/capacity race | DB transaction/version/idempotency/constraints and concurrency tests | release blocked |
| False hospital availability | fresh snapshot, proposal/hold/accept/expiry and replan | manual alternative; no false accepted state |
| Wrong route leg | typed leg/phase/origin/destination guards | route hidden/blocked until corrected |
| Stale client | versions, snapshot + ordered replay, visible staleness | force resync before action |
| Unsafe simulated priority | SUMO-only, topology, clearance, max-red, TTL/watchdog, restore/kill | priority disabled; routing-only demo |
| Civilian-delay harm | delay budget, arbitration, Pareto reporting | negative result retained; tune validation only or disable |
| Unauthorized disclosure/action | real auth/RBAC/scope, encryption, audit, redaction | stop system/collection; preserve evidence; notify/rotate |
| Model/service outage | typed timeout/error, deterministic/manual fallback | degraded state; never false success/cross-provider fallback |
| Unsupported public claim | claim register, source/supervisor review | remove/narrow claim before release |
| Sensitive stale writer/partial handoff | broker fence, journals, sole-active authority, full manifest | fail closed; no participant operation |
| Withdrawal remains in mixed model | contributor lineage and whole-run invalidation/retraining | block/delete affected run |
| Crash leaves unapproved frozen output | post-cutoff receipt barrier, immutable stage, atomic freeze, watchdog | delete orphan and recompute |

Any residual high-risk hazard blocks its feature until named supervisor approval. Starting a
container is not a safety validation.

## Security and breach response

Threats include account spoofing, object-scope bypass, state/event tampering, repudiation,
audio/transcript disclosure, parser/upload denial of service, prompt injection, supply-chain
artifacts, endpoint substitution, key/cost abuse, and sensitive control-plane replay.

On suspected exposure: stop affected processing/collection; isolate without destroying evidence;
rotate/revoke credentials and provider keys; preserve sanitized logs/attempt IDs; assess affected
withdrawal units and remote payloads; notify supervisor, ethics body, institution, and participants
as the approved plan requires; restore only from verified state; document cause, impact, action, and
residual risk. Do not promise recovery, deletion, or regulatory compliance that cannot be evidenced.

India's DPDP Act/Rules, ABDM Health Data Management Policy, MoHFW EHR Standards, WHO/ICMR AI-health
guidance, and OWASP ASVS are governance/security context. This project does not claim DPDP, HIPAA,
medical-device, or other formal compliance certification.
