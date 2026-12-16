# Five-person delivery, 36-week schedule, and risks

## Capacity assumption

Baseline capacity is 10 project hours per person per week for 36 weeks: 1,800 gross team-hours.
Plan at most 80% (1,440 hours), protecting 360 hours for integration, illness, review, rework, and
external delay. The initial work-package estimate is 1,412 hours. Each member must replace the
assumption with declared availability by week 1; the supervisor signs the budget by week 2. Waiting
for ethics approval is not productive capacity and hidden overtime is not a mitigation.

## Reconciliation baseline

This schedule is a team plan, not a claim that the numbered weeks have been completed. The current
repository already contains the typed API/domain workflow, real four-role API client, exactly-five
safety/gate/command/commit orchestration, manifest-only synthetic-audio conformance, provider
contracts, deterministic participant-free benchmark runners, migrations, generated contracts, and
CI configuration. The current laptop also has live PostgreSQL/Valkey/SeaweedFS/Keycloak,
observability, OpenAI synthetic-smoke, and pinned Mumbai OSRM/SUMO topology/runtime evidence.

The current critical path still includes business-aggregate effects and leased workers beyond the
orchestration-only agent commits, provisioned local ASR/Ollama artifacts, multilingual frozen data,
calibrated traffic and a safety-proven TraCI controller, full registered baselines, GUI-browser and
accessibility evidence, distributed fault/load assurance, and independent clean-machine
reproduction. Participant collection/usability remains unauthorized; the live OpenAI result is a
bounded synthetic integration smoke, not a provider-quality experiment.

## Stable lead roles

| Member | Lead | Primary ownership | Required secondary review |
|---|---|---|---|
| T1 | Systems/orchestration | domain/API, persistence/events, workflow/checkpoints/tasks/timers, state machines | T5 security/recovery; T3 allocation integration |
| T2 | Speech/data/language AI | ethics data protocol, scenarios, collection/annotation, ASR, contributor lineage/freeze, extraction adapters/calibration, cards | T1 runtime; T5 leakage/statistics/privacy/cost |
| T3 | Optimization/routing/simulation | joint objective/solver, resource simulation, OSRM/SUMO, two legs, signal policy, mobility evidence | T1 transactions; T5 validity/safety |
| T4 | Frontend/realtime/UX | dispatcher/hospital/crew/admin UI, clients/reducer/maps, accessibility/usability | T1 contracts; T5 auth/accessibility |
| T5 | Quality/security/DevOps/evaluation | CI/Compose/licence/SBOM, auth, observability, sensitive lifecycle, egress/secret/budget, fault/load/statistics/reproducibility | T1 verifies system/fence; T2 participant deletion; T3 experiment safety; no self-approved release |

All members co-author the review, requirements, experiments, dissertation, and viva. Every
safety-critical change has a second owner; each critical service/procedure/viva section needs bus
factor two.

## RACI

`A` accountable, `R` responsible, `C` consulted, `V` mandatory verifier.

| Work package | T1 | T2 | T3 | T4 | T5 |
|---|:---:|:---:|:---:|:---:|:---:|
| Literature/gap/RQs | C | R | C | C | A/V |
| Ethics/consent/dataset | C | A/R | C | C | V |
| Domain/events/workflow | A/R | C | C | C | V |
| Intake/ASR/extraction | C | A/R | — | C | V |
| Allocation/reservation | R | C | A/R | C | V |
| OSRM/SUMO/routes/signals | C | — | A/R | C | V |
| Role UI/realtime | C | C | C | A/R | V |
| Security/privacy/auth | V | C | C | C | A/R |
| Backup/restore/retention | R | V | — | — | A/R |
| Tests/fault/load/CI | R/V | R/V | R/V | R/V | A/R |
| Experiments/statistics | C | R/V | R/V | C | A/R |
| Dissertation/demo/bundle | A | R | R | R | R/V |

## Work-package budget

| Package | Hours | Exit dependency |
|---|---:|---|
| Literature, requirements, ethics, claims | 100 | ethics submission before human work |
| Platform, auth, persistence, events, workflow | 170 | stable contracts before dependent slices |
| Scenario/audio data, ASR, extraction, geocoding | 230 | ethics before humans; frozen gold before RQ1 |
| Allocation, capacity, reservation | 140 | transaction/concurrency evidence |
| OSRM/SUMO, mobility, signal policy | 220 | frozen network/safety suite before RQ3 |
| Four role apps, realtime, accessibility | 160 | stable API/events before E2E |
| Testing, security, observability, deployment, recovery | 170 | release blockers clear before freeze |
| Baselines, experiments, statistics, reproducibility | 130 | frozen artifacts/protocol before test |
| Dissertation, demo, viva, handoff | 92 | verified evidence and claim audit |
| **Total planned** | **1,412** | 28 hours remain below the 1,440-hour planned cap |

Existing reference code does not remove the planned evidence work. Re-estimate remaining hours at
the next team review; do not retroactively mark a package complete from code presence alone.

## Thirty-six-week schedule

| Weeks | Parallel output | Exit criterion |
|---|---|---|
| 1–3 | search/screening, problem/claim register, RQs/hypotheses, advisers | bounded gap and reviewed search log |
| 4–6 | ethics submission, synthetic dry run, lifecycle/invariants, threats/hazards, API/event draft | ethics submitted; no human data; safety/contracts reviewed |
| 7–9 | repo/CI/Compose, DB/Valkey/storage, auth/event skeleton, fictional simulator, licence/SBOM, OSM manifest | clean local bootstrap and infrastructure/licence smoke |
| 7–18 | scenario bank, multilingual adaptations, gazetteer; recruitment/recording only after written approval | consent proof, pilot agreement, leakage-safe assignment; otherwise synthetic fallback |
| 10–14 | audio ingestion/ASR, I1/I2, shared extraction/Ollama/mocked OpenAI, evidence/confidence, dispatcher intake UI | local text/audio-to-confirmed intake and provider contract evidence |
| 11–16 | joint optimizer, route-time matrix, hard rules, atomic assignment/capacity | property/concurrency tests and explainable plan UI |
| 12–18 | common OSM→OSRM/SUMO/PMTiles, demand, two-leg adapter/map matching | both legs and offline map under seeded static/dynamic cases |
| 14–19 | hospital proposal/hold/accept/reject/expiry/readiness/pre-alert and UI | rejection/expiry/reassign/ack E2E |
| 15–21 | crew PWA, snapshot/replay, route/phase, dispatcher live mission | all role clients hydrate/reconnect without gap |
| 17–22 | signal topology, clearance/restore, arbitration, TTL/watchdog/kill | no-conflict/restoration suite |
| 20–24 | five-agent beliefs/messages/replan, checkpoints/tasks/timers, cancellation/compensation | complete proposal/gate/commit trace and kill/resume evidence |
| 23–26 | full integration; fault/concurrency/security/privacy/licence/load/restore/accessibility; sensitive lifecycle conformance; optional approved synthetic OpenAI smoke | feature/data ready; local path independent of OpenAI; receipt/freeze blockers clear |
| 27 | code/config/test/protocol/manifest freeze | supervisor signs hashes; final test remains unopened |
| 28–30 | confirmatory local intake, allocation, routing/priority, orchestration/fault experiments; separate exploratory provider benchmark | immutable raw attempts/cost and first reproduction |
| 31 | approved usability study and analysis | protocol-compliant report or explicit delay/exploratory status |
| 32–33 | independent assurance rerun, clean clone, cards/SBOM | evidence matches freeze; behavior fix triggers version/reruns |
| 34 | dissertation integration, figures, validity/limitations, demo runbook | internal review and claim audit |
| 35 | clean-machine rebuild, representative independent reproduction, viva | signed bundle hash/acceptance |
| 36 | contingency, submission, due archival/deletion, handoff | submitted artifacts and ownership transfer |

Do not shorten a participant withdrawal right to meet week 27; move the affected freeze/experiment.
Schedule pressure cannot remove safety/privacy gates. A material experiment change requires a dated
supervisor-approved protocol amendment.

## Milestones

| Milestone | Week | Evidence |
|---|---:|---|
| MS0 research foundation | 6 | search/gap/RQs, ethics submission, architecture/threat/hazard review |
| MS1 intake slice | 14 | text/approved audio → evidence-linked confirmed intake |
| MS2 resource coordination | 19 | atomic allocation + durable hospital negotiation + role UI |
| MS3 mobility twin | 22 | two-leg dynamic route + safe simulated priority/restore |
| MS4 five-agent alpha | 24 | propose/validate/gate/commit/replan/recovery trace |
| MS5 feature/data freeze | 27 | release candidate and frozen data/config/protocol |
| MS6 evidence complete | 33 | statistics/fault/security/usability reports and cards |
| MS7 submission | 36 | clean reproducible bundle, dissertation, demo, viva |

## Operating cadence

- One issue board maps requirement, owner, reviewer, test, evidence, and milestone.
- Weekly integrated build and risk review; fortnightly supervisor demo.
- Small pull requests with tests and cross-role review; T5 plus domain lead for safety/security/policy.
- Short ADRs for architecture and dated amendments for experiments.
- No long-lived private branches or undocumented unique environments.
- Rebalance declared capacity at weeks 6, 14, 22, and 27 while retaining the 20% reserve.

## Risk process

The complete initial register is machine-readable in [`risk-register.csv`](risk-register.csv). `P`
and `I` use 1–5 and priority is `P×I`. Every week, the owner updates status, evidence/trigger,
residual P/I, decision, review date, and linked issue. A deadline never closes a risk. Residual high
safety/privacy risk blocks the related feature and requires named supervisor review.

Highest initial priorities are ambiguous geocoding (20); Marathi/code-mixed ASR and OSRM/SUMO
topology mismatch (16); and ethics delay, model/label failure, double assignment, recovery, unsafe
signal state, unsupported claims (15). Sensitive-lifecycle risks have lower probability but maximum
impact and therefore remain release gates.
