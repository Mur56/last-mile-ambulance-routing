# Research and academic evidence

This directory turns the master specification into a working evidence bundle. It is a protocol and
set of templates—not a claim that the planned study has run.

## Study identity

**Proposed title:** *A Safety-Constrained, Confidence-Aware Five-Agent Digital Twin for Joint
Ambulance–Hospital Allocation and Simulated Traffic-Signal Priority in Multilingual Emergency
Response*

**Unit of study:** one seeded, fictional incident containing authored/acted input, a confirmed scene,
fictional resources/capacity, a reproducible traffic/failure seed, scripted or human demo decisions,
and a complete event/outcome trace.

**Bounded contribution:** the candidate novelty is the integrated, reproducible evaluation of
uncertainty-aware multilingual intake, hard-constrained joint allocation, stateful hospital
reservation, two route legs, bounded SUMO-only signal priority, human authorization, and durable
trace/recovery. The project does not claim to have invented ASR, LLM extraction, routing,
optimization, multi-agent systems, or digital twins.

## Evidence state

| Evidence class | Status on 2026-08-02 |
|---|---|
| Protocol, RQs, hypotheses, objectives, baselines, metrics, statistical plan | Drafted from the authoritative specification; must be supervisor-frozen before final test |
| Executable synthetic reference workflow | Available through the real role UI/API. Exactly five agents persist proposals, deterministic safety verdicts, version/role-bound gates, authorized commands, separate idempotent commits, checkpoints, timers, events, and recovery evidence. Commit effects are orchestration-state-only and never actuate an external system. |
| Approved synthetic-audio conformance | Byte-exact manifest-only upload/finalization is executable; its waveform is project-authored non-speech and its text is an authored reference, not ASR |
| Local speech recognition | A fail-closed `faster-whisper` adapter/readiness check and pinned hash-verifying installer exist, but the optional model artifact is not installed and the operational audio fixture does not invoke ASR |
| Participant-free experiment endpoint/CLI | Executable code computes deterministic intake, allocation, mathematical routing-priority, and duplicate-delivery metrics; these small engineering benchmarks are not placeholders, but they are not the full registered experiments or achieved targets |
| Literature search/screening | Protocol and blank log supplied; full database search, duplicate removal, dual screening, appraisal, and synthesis not yet evidenced |
| LM-Mumbai-Sim v1 scenario bank | A small authored English conformance set and manifest exist; the planned multilingual 600-case bank, annotations, splits, and confirmatory freeze do not |
| Human acted-speech/usability study | **Prohibited until written institutional ethics approval and sensitive-lifecycle release gates pass** |
| OSRM/SUMO confirmatory evidence | Pinned Mumbai OSRM/SUMO/PMTiles artifacts, directed-connectivity audit, live local route, 24/24 topology routes, and standalone/Compose runtime pass. This is not a calibrated confirmatory traffic experiment; no controller exists and one imported signal conflict remains. |
| Server security evidence | REST bearer/scope, browser PKCE/in-memory tokens, hashed single-use scoped WebSocket tickets, replay rejection, reconnect/gap recovery, fail-closed production settings, and deny-by-default build-context controls have automated and local-service evidence. Production TLS, penetration, revocation, and HA assurance remain absent. |
| Provider/runtime evidence | The full Docker/WSL core and observability profiles run locally; one minimized synthetic OpenAI call passed with persisted per-attempt cost, while Ollama/ASR artifacts remain optional and uninstalled |
| Frozen primary results | Not run; no threshold may be reported as achieved |

## Documents and templates

- [`literature-review-and-gap.md`](literature-review-and-gap.md): search, screening, appraisal,
  synthesis, and gap-update procedure.
- [`research-protocol.md`](research-protocol.md): RQs, hypotheses, objectives, baselines, endpoints,
  experimental design, and statistics.
- [`dataset-and-annotation.md`](dataset-and-annotation.md): LM-Mumbai-Sim v1 layers, consent-gated
  collection, annotation, agreement, leakage-safe split, and data-card requirements.
- [`ethics-privacy-medical-safety.md`](ethics-privacy-medical-safety.md): approvals, prohibited data,
  consent/withdrawal, privacy, security, and medical-safety controls.
- [`team-schedule-and-risks.md`](team-schedule-and-risks.md): five-person roles, 36-week plan, risk
  procedure, and complete initial risk register.
- [`limitations-and-claim-register.md`](limitations-and-claim-register.md): explicit limitations and
  permitted wording.
- [`templates/run-manifest.yaml`](templates/run-manifest.yaml): per-run provenance record.
- [`templates/analysis-report.md`](templates/analysis-report.md): statistical table/figure and
  deviations template.
- [`templates/annotation-record.md`](templates/annotation-record.md): annotation fields and QA
  checklist.
- [`literature-search-log.csv`](literature-search-log.csv): machine-readable search log header.
- [`risk-register.csv`](risk-register.csv): machine-readable risk register.

## Freeze rule

The order is mandatory:

```text
pilot/validation only
→ freeze code, data split, methods, thresholds, endpoints, seeds, and statistics
→ supervisor signs protocol hash
→ open final test labels/outcomes once
→ preserve every failure and immutable raw output
→ run scripted analysis
→ independent reproduction
→ write bounded conclusions
```

Any behavior-affecting fix after opening the test set creates a new system version and requires a
dated deviation plus rerunning every affected comparison. Negative results and missed targets are
valid academic outcomes.
