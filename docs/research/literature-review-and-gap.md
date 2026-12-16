# Literature review and research gap

## Review status

This file is a **review protocol and provisional synthesis**. It must not be called a completed
systematic review until the searches, duplicate handling, dual screening, appraisal, extraction,
and flow counts below are filled and independently checked. The final novelty wording must change if
a substantially equivalent evaluated system is found.

## Review question

What evidence exists for multilingual emergency-call understanding, ambulance allocation,
hospital destination/reservation decisions, two-leg emergency routing, traffic-signal priority,
multi-agent orchestration, and fault-recoverable digital twins, and which combinations have been
evaluated together under uncertainty, human authorization, and explicit safety constraints?

## Sources and search protocol

Search IEEE Xplore, ACM Digital Library, Scopus or Web of Science, PubMed, TRID, and Google Scholar.
Record exact query, filters, date, returned count, exported count, deduplication, and reviewer in
[`literature-search-log.csv`](literature-search-log.csv).

Minimum query families:

```text
(ambulance OR emergency vehicle) AND (dispatch OR allocation) AND hospital AND routing
(emergency vehicle) AND (traffic signal priority OR preemption) AND multi-agent
(multilingual OR code-switch*) AND emergency call AND (speech recognition OR information extraction)
(hospital selection OR destination decision) AND ambulance AND capacity
(digital twin) AND emergency medical services AND traffic
(multi-agent) AND emergency medical dispatch AND negotiation
```

Include peer-reviewed English-language work from 2015 onward plus justified seminal earlier work,
with a described method relevant to at least one subsystem. English-only screening is a team
capacity limitation, not evidence that non-English research is absent. Exclude duplicates,
non-emergency logistics, commentary without an evaluable method, and work with no relevant
technical relationship. Record one exclusion reason per full-text exclusion.

Two team members independently screen title/abstract and full text. A third adjudicates unresolved
disagreement. Use backward/forward citation searching. Report a PRISMA 2020-style flow, but use the
term “systematic review” only if the protocol was actually followed.

## Extraction and appraisal

For each included study record:

- citation, year, country, operational setting, dataset/sample, and language;
- method and what “agent” means;
- human authorization, uncertainty/calibration, safety, privacy, and fairness treatment;
- ambulance, hospital, route, and traffic coupling;
- comparator, outcomes, design, seeds/repetitions, uncertainty intervals, and failures;
- real versus simulated validation and external-validity limits; and
- code/data availability, licence, reproducibility, and author-reported limitations.

Use an established risk-of-bias tool for health studies. For engineering/simulation papers,
pre-publish a checklist covering provenance, fair comparators, leakage, calibration, common seeds,
replication, statistical uncertainty, failure handling, reproducibility, and real-versus-simulated
claims. Do not count “positive papers” as evidence strength and do not meta-analyze incomparable
endpoints.

## Provisional stream synthesis

| Stream | Established capability | Integration question for this study |
|---|---|---|
| Emergency-call speech/NLP | Multilingual ASR and structured extraction can process emergency-like speech/text | How do code-switch/noise errors propagate to critical operational fields, and when should the system abstain? |
| Ambulance dispatch/relocation | Operations-research and simulation methods allocate mobile resources | Does joint capability-aware ambulance–hospital selection improve the frozen simulated endpoint over fair sequential baselines? |
| Hospital destination choice | Travel time, capability, capacity, and congestion can influence a destination | How does a durable reject/hold/accept/expire protocol change feasibility and readiness under the same trace? |
| Dynamic emergency routing | Static and time-varying road routes can be compared | Can pickup and transport legs replan without losing their phase/state provenance? |
| Signal priority/preemption | Emergency delay can fall while civilian delay/risk increases | What Pareto trade-off appears under directional bounded grants, clearance, max-red, arbitration, and restoration? |
| Multi-agent coordination | Distributed agents can coordinate traffic/logistics decisions | What overhead/reliability follows from five proposal-only beliefs/messages under the same policy and human gates as a monolith? |
| Digital twins | Simulation permits safe, repeated comparison | Can the end-to-end chain be replayed with common seeds, immutable attempts, fault injection, and no real actuator? |

These statements are hypotheses for synthesis, not completed review findings. Add citations and
quality judgments only after the extraction sheet is complete.

## Relationship to the current implementation

The repository now provides an executable reference for exactly five proposal-only agents with
durable proposal/human-gate records, a versioned role UI/API, stateful reservations, optional local
OSRM with geodesic fallback, and small participant-free benchmark runners. These artifacts make the
integration question testable; they do not themselves demonstrate novelty or answer the review
question.

In particular, the approved operational-audio fixture is non-speech with an authored reference
script, not an ASR sample; the local speech adapter has no installed model artifact; the pinned
Mumbai OSRM/SUMO artifacts now have topology/runtime evidence but no calibrated demand or safe
TraCI controller; participant research is unauthorized; and no approved paired provider benchmark
was run. None of the current synthetic metrics may be cited as evidence that the seven-part
literature gap has been empirically closed.

## Provisional research gap

The gap is not “nobody has routed ambulances.” The candidate gap is a lack, in the ultimately
included evidence set, of one reproducible end-to-end evaluation combining:

1. multilingual/code-mixed intake with calibrated abstention;
2. joint feasible ambulance–hospital selection;
3. a stateful hospital reservation protocol with rejection and expiry;
4. distinct pickup/transport routes with dynamic replanning;
5. signal priority constrained by civilian delay and safe transitions;
6. human authorization before consequential simulated decisions; and
7. durable events enabling fault recovery and deterministic replay from recorded model/tool output.

Defensible provisional wording:

> Following the documented search current to **[date]**, the evaluated combination appears
> under-explored. This work therefore evaluates a candidate integration contribution rather than
> claiming invention of its individual components.

Replace `[date]`, link the included-study matrix, and obtain supervisor approval before using this
sentence in a proposal, dissertation, poster, or viva.

## Completion checklist

- [ ] All databases, dates, exact queries, and counts recorded.
- [ ] Deduplication method/version and counts recorded.
- [ ] Two independent screeners and adjudication evidence retained.
- [ ] Full-text exclusions have reasons.
- [ ] Backward/forward searching completed.
- [ ] Quality/risk-of-bias appraisal completed before synthesis.
- [ ] Evidence matrix maps every included paper to the seven gap dimensions.
- [ ] Search rerun near submission and gap/novelty wording re-approved.
- [ ] Non-English and unavailable-full-text limitations reported.
