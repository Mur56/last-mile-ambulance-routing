# Analysis report template

## Identification

| Field | Value |
|---|---|
| Run/paired run IDs | |
| Evidence class (`conformance`, `synthetic engineering`, `registered study`) | |
| Protocol version and hash | |
| Method/contrast | |
| Confirmatory or exploratory | |
| Primary/secondary endpoint | |
| Dataset/scenario/network hashes | |
| Code/config/provider/model hashes | |
| Analysis script hash | |
| Analyst and independent verifier | |

Do not promote the repository's current deterministic endpoint/CLI outputs into a registered-study
report merely because the code computed them. State whether the run used the small authored text
fixture, mathematical generator, real OSRM/SUMO artifact, model artifact, or participant data. An
authored audio reference is not an ASR prediction.

## Population and completeness

| Count | Expected | Observed | Excluded | Failed | Timed out | Censored |
|---|---:|---:|---:|---:|---:|---:|
| Scenarios/recordings | | | | | | |
| Independent participant clusters | | | | | | |
| Independent semantic-family clusters | | | | | | |
| Seeds within scenario | | | | | | |

List every frozen inclusion/exclusion rule and reason. Failures remain outcomes; describe their
primary scoring and worst-case sensitivity treatment.

## Primary result

| Estimand | Method A | Method B | Paired effect | 95% interval | Effect size | Raw p | Holm-adjusted p/decision | Gate result |
|---|---:|---:|---:|---|---:|---:|---|---|
| | | | | | | | | |

State bootstrap/permutation/mixed-model units, iterations, seed, assumptions, direction, margin,
family, and alpha. Do not select these after seeing final outcomes.

## Secondary, safety, and harm outcomes

| Outcome | N/cluster N | Estimate | 95% interval | Family/correction | Target/gate | Observed decision |
|---|---:|---:|---|---|---|---|
| | | | | | | |

Report all invariant violations as counts with traces. A benefit does not override a failed safety
or civilian-harm gate.

## Calibration, subgroup, and robustness

Include confusion matrices, reliability/coverage–risk plots where valid, and a subgroup table with
actual sample/cluster counts, estimate, interval, worst-group value, and pre-declared descriptive
gap flag. Never infer fairness from a non-significant low-powered difference.

List sensitivity analyses: failure/worst-case, alternate justified statistic, objective weights,
network/demand profiles, cold/warm, provider failures, and influential scenarios. Label every
post-hoc analysis exploratory.

## Resource and cost profile

Record wall time; p50/p95/p99; CPU/GPU model and utilization method; peak RAM/VRAM; disk/network;
concurrency; and cold/warm state. Report energy only from a declared measurement method. For OpenAI,
report attempt-level token categories, immutable rate-card reference, and integer micro-USD cost.
Do not convert these into total cost of ownership.

## Deviations and negative evidence

| Deviation/failure | When discovered | Effect on estimand | Decision | Approver | Linked artifact |
|---|---|---|---|---|---|
| | | | | | |

## Bounded conclusion

Fill the conclusion template in `../limitations-and-claim-register.md`. Explicitly list missed
targets, threats to internal/external validity, and what evidence would be required to generalize.

## Reproduction

- [ ] Immutable raw export and failure export hashes verified.
- [ ] Clean environment rebuilt from locks/digests.
- [ ] Script regenerated every published number/table/figure without spreadsheet edits.
- [ ] Independent verifier matched outputs and signed the reproduction record.
- [ ] Published bundle excludes secrets, participant-sensitive content, and prohibited licences.
