# Explicit limitations and claim register

These limitations apply even if every engineering target is met.

## Methodological and technical limitations

1. Acted speech differs from distressed real callers in spontaneity, emotion, acoustics, missing
   information, and consequences.
2. A target of 60 volunteers cannot represent Mumbai's languages, dialects, accents, ages,
   disabilities, devices, or social contexts; subgroup inference is especially underpowered.
3. Voice demographic attributes are limited/self-described; identity must not be inferred from
   voice.
4. Categories, urgency labels, capabilities, weights, readiness, resources, and responses are
   fictional research constructs, not validated clinical or operational protocols.
5. OSM can be incomplete/outdated; OSRM/SUMO imports can differ; synthetic demand is not a calibrated
   real-time Mumbai traffic model.
6. Hospitals, capacity, ambulances, GPS, crew actions, acknowledgements, and signals are simulated.
7. No 108/112, CAD, HIS/EHR, live fleet/navigation, or municipal signal integration exists.
8. ASR/model outputs depend on model/version/hardware/quantization/prompt and may be nondeterministic.
9. Confidence calibration may fail under domain shift.
10. Simulation cannot establish causal real-world time reduction, clinical safety, patient outcome,
    mortality, cost effectiveness, or adoption.
11. Student/non-clinical usability does not validate dispatcher, crew, or hospital workflow.
12. A single Mumbai-derived network cannot establish geographic generalization.
13. A declared fault suite cannot cover every distributed failure or adversary.
14. The REST/WebSocket bearer validator, browser PKCE/in-memory token flow, single-use scoped ticket
    transport, and reconnect recovery are reference components, not a complete production identity
    system. Local HTTP Keycloak/Valkey evidence supplies no production TLS, immediate revocation,
    high-availability, disaster-recovery, penetration, or compliance evidence.
15. Objective weights encode value judgments; fairness/civilian-delay trade-offs have no universal
    correct setting.
16. Ollama/OpenAI comparisons confound model, training, quantization, hardware, network, and service;
    they are paired system profiles, not causal brand/locality effects.
17. OpenAI is proprietary, metered, and changeable. `store: false` is not a zero-retention guarantee;
    the initial policy permits approved synthetic text only.
18. Compose SeaweedFS/Valkey are single-machine research services, not high availability.
19. Offline map currency is bounded by the dated extract and separately licensed assets.
20. Recorded API fees and local compute/energy are not total-cost-of-ownership comparisons.
21. Logical deletion/key destruction does not prove forensic SSD overwrite or deletion from
    infrastructure outside the declared custody boundary.
22. The proposed fenced sensitive lifecycle is a serialized single-host research design, not
    active-active/multi-region recovery; full-environment handoff requires downtime and exact proof.
23. After all contributor cutoffs pass and the approved irreversible freeze commits, a later request
    may delete reversible inputs but may not remove influence from that frozen aggregate/model. This
    limitation must be in consent; it is not machine unlearning.
24. The current repository is earlier than the target: exactly five agents persist the complete
    safety/gate/command/commit orchestration contract, but commits affect orchestration state only
    and are not an autonomous operational M4 loop. The UI lacks accessibility/production-TLS
    assurance. Mumbai OSRM/SUMO topology/runtime artifacts exist, but demand is uncalibrated, one
    signal conflict remains, and no controller exists. Synthetic benchmarks remain simplified
    engineering studies rather than the registered full comparisons.
25. The implemented operational audio fixture is byte-exact project-authored non-speech media. Its
    attached script is an authored reference, not ASR output. The `faster-whisper` adapter has no
    supplied model artifact/digest, so no speech accuracy result exists.
26. The current runtime evidence is one Windows/Docker Desktop/WSL2 laptop with single-node
    PostgreSQL, Valkey, SeaweedFS, Keycloak, OSRM, SUMO, and observability services. It is not an
    independent clean-machine, Linux Engine, multi-host, performance, HA, or disaster-recovery
    reproduction.

## Claim register

| Do not claim | Permitted evidence-bounded wording |
|---|---|
| “Purely novel,” “unique,” or “world's first” | “Following the documented search current to [date], this evaluated combination appears under-explored; the bounded contribution is …” |
| “Production-ready” | “An academic reference prototype with specified safety boundaries and [named tested] failure handling” |
| “Connected to Mumbai EMS/hospitals/signals” | “Uses fictional resources and plans a Mumbai-derived simulation; no live integration exists” |
| “AI diagnoses or triages a patient” | “The model proposes an operator-reviewed fictional scenario category and urgency label from authored/acted input” |
| “Selects the optimal hospital” | “Ranks feasible fictional ambulance–hospital pairs under explicit, versioned assumptions” |
| “Live traffic from OSRM” | “The pinned local Mumbai OSRM artifact returned a static snapshot route; this is not live traffic, and the application visibly falls back to geodesic estimates when it is unavailable” |
| “Overrides or clears signals” | “Current code models bounded priority/restore states only; a future controller may request priority inside an audited SUMO network after its safety gates pass” |
| “Eliminates coordination failures” | “Was designed to reduce specified failures and produced [measured result] in controlled scenarios” |
| “Saves lives/minutes or reduces mortality” | “Changed median/p90 simulated process/travel time by [effect, 95% CI] under the frozen scenarios” |
| “Medically safe/validated” | “Passed the listed simulation-only invariant tests; no clinical validation occurred” |
| “DPDP/HIPAA/medical-device compliant” | “Designed using listed privacy/security principles; no formal compliance/certification assessment” |
| “Accurate across Mumbai” | “Observed on the described held-out authored/acted dataset; external validation is required” |
| “Everything is open source and free” | “The intended local path uses reviewed open-source components without software licence fees; hardware/energy/storage/network still cost money, and optional OpenAI is proprietary/metered” |
| “OpenAI is zero-retention/private by default” | “Requests use `store: false` and synthetic-only minimization; documented provider retention may still apply” |
| “Ollama/OpenAI is better” | “Under the frozen synthetic systems benchmark, configuration X differed on the reported quality/failure/latency/cost/resource metrics” |
| “Ollama/OpenAI is cheaper overall” | “The run recorded API fees or local resource/energy observations under the stated configuration; TCO was not evaluated” |
| “Research profile protects participants” | “Sensitive storage network separation is scaffolded; participant use remains prohibited pending all lifecycle controls and ethics approval” |
| “Research metrics prove performance” | “Current endpoints compute deterministic participant-free engineering metrics on small authored/generative fixtures plus a Mumbai topology/runtime scenario; the registered full-baseline, calibrated traffic, and participant studies have not run” |
| “The five agents autonomously coordinate operations” | “Exactly five proposal-only agents persist safety-checked, human-authorized commands and separate idempotent orchestration commits; no business aggregate or external actuator is invoked” |
| “Audio was transcribed by Whisper” | “The approved non-speech fixture was verified byte-for-byte and paired with its authored reference script; no ASR model produced that text” |
| “Production authentication is implemented” | “Browser PKCE/bearer handling and scoped single-use WebSocket tickets are implemented and locally exercised; production TLS, penetration, revocation, and HA assurance remain missing” |

## Conclusion template

> In a controlled Mumbai-network simulation using fictional resources and a held-out acted
> multilingual dataset, the proposed method **[did/did not]** improve the pre-specified technical and
> operational metrics relative to the named baselines. It maintained **[observed]** hard-safety and
> recovery outcomes and produced **[observed]** civilian-delay/fairness trade-offs. These results
> support **[bounded engineering/research inference]**, but do not establish clinical effectiveness,
> mortality benefit, production readiness, or real-world integration.

Before submission, a team member who did not write a result paragraph must match every number and
claim to an immutable output, analysis script, protocol item, and limitation.
