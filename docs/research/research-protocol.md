# Research protocol

**Status:** draft for supervisor review and pre-registration. Thresholds are targets. Current
participant-free endpoints compute real deterministic engineering metrics, but they do not
instantiate the full methods/contrasts, frozen data, target infrastructure, or statistical design
below and therefore are not confirmatory results.

## Current executable subset

| Protocol area | Implemented evidence | What remains before the stated RQ can be answered |
|---|---|---|
| Five-agent boundary | Exactly five proposal-only agents, SQL-persisted proposals, role/version-bound human gates, and HTTP tests that approval never executes | Link proposal/gate/commit provenance without agent write authority; M0–M4 implementations, durable task/checkpoint recovery, and registered comparisons |
| Intake | Small authored English text fixture, deterministic extractor metrics, shared Ollama/OpenAI contracts, and a byte-exact non-speech audio conformance path with authored reference text | Multilingual corpus, actual ASR artifact/run, I1–I5 methods, calibration, frozen splits, and participant authorization if acted speech is retained |
| Allocation | Seeded feasible-pair generator comparing joint objective with a nearest-ambulance ordering | A1–A5 implementations under matched reservation/mission-readiness traces, PostgreSQL concurrency evidence, and frozen statistical analysis |
| Routing/priority | Mathematical seeded delay model plus an optional allow-listed OSRM adapter with geodesic fallback | Audited Mumbai OSRM/SUMO artifacts, controller/topology/safety tests, and R0–R5 comparisons |
| Faults | Deterministic duplicate-delivery/idempotency model plus application tests | Process/network/DB/outbox/checkpoint fault execution and M4-vs-M3 analysis |
| Usability/providers | Usability runner returns `NOT_RUN_ETHICS_APPROVAL_REQUIRED`; provider contract/policy tests use no live external call | Written ethics approval and study controls; resolved local model artifacts; separately authorized live synthetic OpenAI evidence for RQ7 |

The current approved waveform is project-authored non-speech. Its attached script is an authored
reference and must never be used to compute WER/CER or presented as a `faster-whisper` result. The
adapter exists, but no model artifact/digest is supplied.

## Problem statement

Can a human-supervised, uncertainty-aware five-agent digital twin coordinate multilingual intake,
capability-constrained fictional ambulance and hospital allocation, durable reservation, two-leg
routing, and simulated signal priority more safely and effectively than simpler sequential
baselines under matched synthetic conditions?

## Research questions and hypotheses

| ID | Research question | Pre-specified hypothesis/status |
|---|---|---|
| RQ1 | Accuracy, efficiency, and calibration of Hindi, Marathi, English, and code-mixed acted intake across noise | H1a: I5-L exceeds the validation-selected eligible I1–I4 winner on unconditional pre-human critical-field macro-F1. H1b: ASR-text extraction is worse than paired gold-text extraction. |
| RQ2 | Effect of hard-constrained joint ambulance–hospital choice | H2: A5 lowers paired simulated mission-readiness latency and infeasible outcomes versus A1, with zero hard-constraint violations. |
| RQ3 | Effect of dynamic two-leg routing and bounded priority | H3a: R3 lowers paired ambulance travel time versus R1. H3b: R5 lowers it versus R3 while passing frozen civilian-delay and signal-safety bounds. |
| RQ4 | Reliability, latency, and safety cost of negotiation, gates, and five-agent orchestration | H4a/b are mechanism contrasts. H4c: M4 is non-inferior to matched-policy monolithic M0 on safe completion at a pilot-justified frozen margin. H4d: p95 overhead remains within a pilot-justified engineering bound. |
| RQ5 | Durable recovery from process/network/model/acknowledgement failures | H5: M4 more often reaches one logical terminal outcome without invariant violation than in-memory M3; recovery time is secondary. |
| RQ6 | Performance gaps by language/code-mix, noise, volunteered groups, category, and synthetic zone | Exploratory only; report counts, cluster-aware intervals, worst-group values, and descriptive gap flags. |
| RQ7 | Portable shared-contract Ollama/OpenAI systems profile on identical synthetic text | Exploratory only; compare frozen P7-L/P7-R quality, calibration, failure, latency, usage, and recorded cost/resource measures without causal provider-superiority claims. |

Null hypotheses, direction, primary estimands, margins, harm bounds, and analysis code must be frozen
before final test access. Non-significant and contrary findings remain valid.

## Measurable objectives

| ID | Target to test—not an achieved claim |
|---|---|
| O1 | Complete five proposal-only agents, deterministic safety policy, human gates, and no real actuator. |
| O2 | Report WER/CER/real-time factor for every language/code-mix × noise group; target median clean acted-speech WER ≤20%. |
| O3 | Target pre-human critical-field macro-F1 ≥0.85, critical-scenario recall ≥0.95, urgency weighted κ ≥0.75, invalid schema <1%; report ECE/Brier. |
| O4 | On unambiguous held-out locations, target median geocode error ≤100 m; default-location rate must be zero. |
| O5 | Target 100% hard-constraint satisfaction and zero duplicate active ambulance assignments in deterministic/concurrent/fuzz tests. |
| O6 | Test a paired median mission-readiness reduction target of ≥10% for A5 versus A1; report observed effect regardless. |
| O7 | Test a median ambulance travel-time reduction target of ≥15% for R5 versus R3 with mean cross-traffic-delay increase ≤20%, bounded max-red, and zero safety violations. |
| O8 | On declared hardware, target p95 text decision ≤10 s and audio-finalization-to-review ≤20 s. |
| O9 | Under the frozen fault suite, target zero lost terminal states/duplicate logical actions and recovery ≤60 s after worker restart. |
| O10 | Subject to ethics/power, target SUS ≥70 and task completion ≥90% with adult non-clinical evaluators; otherwise report exploratory estimates. |
| O11 | Publish subgroup counts, intervals, worst-group values, and pre-declared gap flags; do not certify fairness from low power. |
| O12 | Test M4 non-inferiority to M0 for safe completion and report p95 orchestration overhead separately. |
| O13 | Demonstrate shared adapter contract and optional paired synthetic Ollama/OpenAI systems profile with full provenance/cost. |

O1 has a meaningful reference implementation for exactly-five registration, durable proposals, and
human-gate audit, but remains open as a full-system objective because approved proposals are not
linked to the ordinary operational commit path and no M4 recovery experiment has run. O2/O8 audio
targets remain unmeasured; byte-exact authored-reference finalization is integrity evidence, not ASR
latency or accuracy evidence.

## Frozen methods and baselines

### Intake

| ID | Method |
|---|---|
| I0 | Gold transcript → gold fields; reference ceiling, not a model |
| I1 | Keyword/regex slots + gazetteer on the same frozen ASR transcript |
| I2 | TF-IDF/character n-gram logistic classifiers + rule slots |
| I3 | Frozen zero-shot ASR + frozen local schema extractor without full evidence/calibration/abstention |
| I4 | Train-only adapted ASR + same frozen local schema extractor |
| I5-L | Proposed local path: selected ASR + Ollama + evidence + provider-specific calibration + clarification/abstention + human confirmation |
| P7-L / P7-R | Separate exploratory synthetic-text Ollama/OpenAI configurations; never relabelled as I5-L or used to replace failures |

Select the eligible I1–I4 comparator by validation critical-field macro-F1; tie within `0.005` by
critical recall, then p95 latency, then lower numeric ID. Freeze the winner/exclusions before test.
Run `I5-L−E`, `I5-L−C`, `I5-L−A`, and simulation-only `I5-L−H` mechanism ablations.

### Allocation/reservation

| ID | Method |
|---|---|
| A0 | Nearest available ambulance + nearest hospital, ignoring capability/capacity; negative control |
| A1 | Nearest capable ambulance + nearest capable accepting hospital; primary baseline |
| A2 | Sequential weighted ambulance then hospital selection |
| A3 | Joint objective without reservation acknowledgement |
| A4 | Joint objective + reservation without uncertainty/fairness component |
| A5 | Proposed hard-constrained joint objective + uncertainty/fairness + durable negotiation/replan |
| AO | Future-information oracle for descriptive regret only |

### Routing/priority

| ID | Method |
|---|---|
| R0 | Static OSRM product baseline, no reroute/priority; descriptive due topology differences |
| R1 | SUMO route once, no reroute/priority |
| R2 | Fixed 30-second SUMO reroute, no priority |
| R3 | Triggered dynamic two-leg reroute, no priority; primary R5 comparator |
| R4 | R3 + bounded directional priority without fairness term |
| R5 | Proposed R3 + safe priority, arbitration, delay budget, watchdog/restoration |
| RN | Unsafe fixed-green negative control in an isolated synthetic test network only |

### Orchestration/faults

| ID | Method |
|---|---|
| M0 | Matched-policy monolith with the same component functions, gates, durable infrastructure, inputs, and outputs |
| M0L | Legacy linear negative control; descriptive only |
| M1 | Five agents without confidence/human gates |
| M2 | Five agents without durable reservation acknowledgement |
| M3 | Five agents with in-memory delivery only |
| M4 | Full proposed system |

Unsafe/ablated variants run only in an isolated shadow namespace with synthetic copies and no
authoritative demo or actuator connection.

## Primary endpoints and gates

| RQ | Primary contrast | Primary endpoint | Mandatory gate |
|---|---|---|---|
| RQ1 | I5-L vs validation-selected I1–I4 | Unconditional pre-human critical-field macro-F1 | Fixed denominator; failures/abstentions scored as missing predictions |
| RQ2 | A5 vs A1 | Simulated mission-readiness latency | Zero hard-constraint violation for A5 |
| RQ3 | R5 vs R3 | Ambulance total travel time over both legs | Frozen general-delay harm bound and zero signal-safety violations |
| RQ4 | M4 vs M0 | Mission completion without invariant violation | Frozen, pilot-justified non-inferiority margin |
| RQ5 | M4 vs M3 under faults | Mission completion without invariant violation | No lost terminal state or duplicate active assignment |

Mission readiness is
`max(hospital_arrival_at, readiness_completed_at) - intake_confirmed_at`. A non-completing mission
receives the frozen horizon-plus-penalty value and is also reported as a failure; it is not dropped.

## Secondary metrics

- **Intake:** WER/CER, per-field precision/recall/F1, exact-record match, weighted κ, top-k
  location accuracy/geodesic error, invalid schema, hallucination, contradiction, clarification,
  abstention, correction, NLL/Brier/ECE, coverage–risk, p50/p95/p99 latency, and subgroup intervals.
- **Allocation:** feasible completion, capability/capacity/stale/double-assignment violations,
  reservation transitions/times, time-to-scene/transport/completion, oracle regret, solver latency,
  interventions, Jain/Gini utilization, and zone gaps.
- **Routing:** per-leg time/distance/stops/intersection delay, ETA error, reroutes/compute latency,
  civilian delay/queues/spillback/throughput/max-red, fairness, grants/denials, restore time, and
  conflicting-green/clearance/stale/restoration violations.
- **Systems:** API/event/end-to-end latency, retry/dead-letter/manual escalation, delivery gaps and
  duplicates, replay hash, logical side effects, resource use, and human burden.
- **Usability:** task success/time/errors/help, SUS, optional NASA-TLX, and qualitative themes; never
  interpreted as clinical validation.

## Design and sample-size plan

- Use paired common-random-number scenarios with identical demand/resource/traffic/human traces.
- Pilot for variance, intraclass/crossed dependence, runtime, minimally important engineering effect,
  non-inferiority margin, and sample-size/power justification.
- Minimum 10 independent traffic/resource seeds per primary cell; target 30 where compute permits;
  at least 100 representative scenario configurations for primary allocation/routing comparisons.
- Randomize method order; report cold/warm runs on idle declared hardware.
- Treat per-second samples and augmentations as repeated measures—not independent observations.
- Speech inference must account for participant × semantic-scenario-family clustering, with noisy
  variants nested inside the base recording.
- If planned precision/power is unattainable, widen intervals and label the conclusion exploratory.

## Statistical analysis

Report raw distributions, sample size, effect estimate, 95% interval, missing/failure count, and
effect size. For simulation, estimate paired differences over scenario configurations with seeds as
within-configuration variation; use two-stage cluster bootstrap/permutation or a justified mixed
model. Use paired permutation/Wilcoxon when differences are non-normal; use paired t-tests only with
justified assumptions. For crossed speech data, use participant × scenario-family multiway
bootstrap/permutation or a justified crossed-effects model.

Treat H1a/H2/H3b/H4c/H5 as one project-level family and apply Holm step-down control at `alpha=0.05`
to valid pre-specified p-values. Gate H1b, R3-vs-R1, M4-vs-M1, and M4-vs-M2 secondary families on the
corresponding primary/safety result and apply their own Holm correction. RQ6/RQ7 are explicitly
unadjusted descriptive/exploratory profiles. Analyze timeouts/failures as outcomes and through a
frozen worst-case sensitivity analysis.

Use [`templates/analysis-report.md`](templates/analysis-report.md) for every contrast.

## Fault matrix

This is a required future matrix, not a list of currently completed tests. At seeded points inject
worker kill, Ollama timeout/invalid output, mocked OpenAI refusal/incomplete,
auth/quota/rate/timeout/5xx failures, hospital reject/expire/withdraw, vehicle failure, stale
telemetry, route-provider failure, Valkey restart/saturation/loss, object-store outage/invalid URL,
duplicate/out-of-order events, WebSocket disconnect, DB interruption before commit, cancellation,
and concurrent incidents. Assert no cross-provider fallback and no unrecorded terminal state.

## Pre-registration checklist

- [ ] RQs, hypotheses, endpoints, gates, margins, and directional tests signed.
- [ ] Dataset/split/scenario/network hashes frozen; test labels remain unopened.
- [ ] All method code, models, prompts, schemas, parameters, weights, and thresholds frozen.
- [ ] Baseline eligibility and ablation isolation verified.
- [ ] Seeds, repetitions, sample-size/power method, failure horizon, and stopping rule frozen.
- [ ] Statistical models, bootstrap units, effect sizes, and Holm families frozen.
- [ ] Provider rate card/budget and RQ7 paired envelope frozen.
- [ ] Analysis script reproduces a blinded dummy export.
- [ ] Supervisor signs protocol and manifest hash before test access.
