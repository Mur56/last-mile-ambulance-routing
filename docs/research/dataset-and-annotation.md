# LM-Mumbai-Sim v1 dataset and annotation protocol

## Status and purpose

LM-Mumbai-Sim v1 is a **planned** research dataset for technical evaluation of acted multilingual
emergency-intake and fictional coordination. No participant corpus is included in this repository.
It must never be described as real emergency-call data or as suitable for clinical certification.

If ethics approval, recruitment, sensitive controls, or time are insufficient, use the synthetic
fallback and narrow RQ1 to authored/TTS/text robustness. Do not fabricate participant data or imply
that synthetic speech represents distressed callers.

## Current repository artifacts

These implemented artifacts are deliberately smaller than LM-Mumbai-Sim v1:

| Artifact | What exists | Permitted use/claim |
|---|---|---|
| `data/synthetic/intake_benchmark_v1.jsonl` | Small project-authored English fictional text set with a committed manifest/hash | Deterministic baseline conformance and software tests; not multilingual accuracy, prevalence, or clinical evidence |
| Approved operational audio fixture | One project-authored, byte-stable non-speech waveform with immutable chunk plan, hashes, generator/licence metadata, and an authored scenario script | Upload/finalization/integrity/purge testing only; the script is an authored reference and must not be scored or described as ASR output |
| `faster-whisper` adapter | Local-only adapter, artifact-readiness check, provenance type, and tests using a model double | Adapter contract evidence only; no model directory/digest is supplied and no speech benchmark has run |
| Synthetic benchmark generators | Seeded intake, allocation, mathematical routing-priority, and duplicate-delivery runners | Participant-free engineering evidence; not a substitute for the full frozen baselines, Mumbai OSRM/SUMO runs, or participant study |

The operational audio API cannot register client media: it accepts only exact bytes from the
approved manifest. It provides no browser microphone workflow and does not call the local ASR
adapter. Any future authored speech fixture needs a reviewed source/licence, immutable bytes and
script, and explicit separation between reference text and model transcription. Participant speech
still requires every approval/control below.

## Dataset layers

| Layer | Content | Sensitivity/release |
|---|---|---|
| `scenario_semantics` | Fictional structured cases and gold operational labels | Authored; release only after adviser/licence review |
| `text_realizations` | Hindi, Marathi, English, and code-mixed scripts/paraphrases | Authored/reviewed; no real personal facts |
| `speech_clean` | Consent-gated adults acting fictional cases | Identifiable voice; restricted, never ordinary Git/object storage |
| `speech_augmented_train` | Reproducible train-only noise/channel variants | Inherits source withdrawal unit and restriction |
| `gazetteer_test` | Fictional/public location phrases, ambiguity sets, gold local IDs | No exact private address or participant link |
| `operational_scenarios` | Fictional ambulances, hospitals, capacity/traffic/failure/decision seeds | Synthetic |
| `experiment_results` | Immutable attempt outputs/manifests and approved aggregates | Item-level participant output restricted; participant-free frozen aggregate only after gate |

## Scenario-semantic bank

Target at least 600 base scenarios, balanced as practicable across the frozen ten-category taxonomy,
`P1/P2/P3/UNKNOWN`, complete/incomplete/contradictory/ambiguous/negated/out-of-scope inputs,
adult/older-adult/child/missing age descriptions, optional volunteered gender, special operational
needs, multiple fictional patients, and explicit safe-abstention cases.

Each base case must include:

- stable scenario-family ID, structured gold record, author, independent reviewer, guideline
  version, and change history;
- meaning-preserving reviewed realizations rather than unreviewed machine translations;
- location phrase and accepted local-gazetteer candidate/precision set;
- exact evidence spans for every non-null critical field;
- intended ambiguity/contradiction/abstention behavior; and
- adviser-reviewed category, urgency, and capability mapping labelled as a fictional research
  construct, not clinical triage guidance.

## Ethics-gated acted-speech target

Only after written institutional approval and every control in
[`ethics-privacy-medical-safety.md`](ethics-privacy-medical-safety.md) passes, recruit approximately
60 consenting adults and target about 20 short acted calls each (about 1,200 originals). Aim for
meaningful variation in primary language, accent, volunteered adult age band/gender identity,
speaking rate, device category, and technology familiarity without claiming Mumbai
representativeness. Target at least 25% participant-produced acted code-switching.

Collection sequence:

1. verify approved protocol/consent version and participant adulthood;
2. assign a random participant ID and separate any contact map;
3. explain that content is fictional acting, permit skips/withdrawal, and avoid distress induction;
4. collect no real medical history, emergency, address, phone, government identifier, patient data,
   video, or unnecessary biometric attribute;
5. capture using the consent-gated research origin, recording device class rather than serial ID;
6. quality-check the file without viewing model predictions;
7. hash and store only in the restricted participant store under one `withdrawal_unit_id`; and
8. provide the withdrawal receipt/channel, exact timezone-qualified cutoff, retention date, and
   limits of post-freeze withdrawal.

## Noise and channel variants

Retain the clean original under its approved retention. Produce train-only variants from
legally sourced noise: road/crowd/indoor space, synthetic siren-like noise, phone-band filtering,
lossy codec, declared impulse response, and SNR such as 20/10/5 dB. Record source, licence, hash,
tool/version, seed, parameters, and parent ID.

All variants from one recording are correlated. Repeated semantic families across speakers are also
correlated. Never count augmented files as new participants or independent base observations.
Create the fixed test-noise matrix only after split assignment.

## Annotation record

Two independent trained annotators label every original while blinded to model predictions. A third
adjudicates every critical disagreement and a pre-specified sample of agreements. A clinician
adviser resolves category/urgency guideline questions, not routine spelling. Annotators should not
label their own final recording where avoidable; model developers must not unilaterally adjudicate
test labels.

Required fields are specified in [`templates/annotation-record.md`](templates/annotation-record.md):

- audio provenance, duration/codec/device class, parent/augmentation, noise/SNR, and quality flag;
- verbatim/normalized transcript, timings, disfluencies, unintelligible segments, and reviewed
  English display translation;
- segment/token language where practical, primary language, and code-switch type/proportion;
- category, urgency, age/value/unit, volunteered gender, special needs, missing/contradictory
  fields, and expected abstention;
- exact evidence span/segment for every non-null critical field;
- raw location phrase, accepted candidate set, geometry/precision, ambiguity, and out-of-bound flag;
  and
- annotator confidence, guideline issue, exclusion reason, and adjudication trail.

The versioned guide must define spelling/transliteration, numerals, mixed scripts, false starts,
inaudible speech, negation, uncertainty, reported versus inferred facts, location ambiguity, and
when `UNKNOWN` is correct.

## Agreement and quality gate

On a pilot excluded from final evaluation:

- calculate Cohen's κ for two-rater nominal labels;
- weighted κ for urgency;
- span F1 for evidence/location spans; and
- numeric/location error where κ is inappropriate.

Target κ/weighted κ ≥0.80 before freeze. If lower, inspect confusion, revise the guide without model
test results, retrain annotators, and re-annotate affected material. Report achieved agreement and
intervals even if below target. Hash the guide, original annotations, adjudication, and frozen gold
export.

## Leakage-safe split

Prevent leakage before recording:

1. a committed deterministic script assigns entire semantic families—including translations,
   paraphrases, and derived ambiguity cases—to train/validation/test;
2. each participant is assigned to exactly one split and records only families in that split; and
3. an automated bipartite connected-component audit over participant, scenario family, and derived
   recording edges fails if a component crosses splits.

Target 70/15/15%, approximately 42/9/9 speakers if 60 are recruited. No voice, base facts,
translation/paraphrase family, or clean/noisy derivative may cross. Stratify approximately by
language mix/category/urgency/ambiguity. Store IDs, assignment algorithm/version, and hashes in Git;
never raw audio.

Nine test-speaker clusters cannot support strong intersectional fairness inference. Use crossed
participant × semantic-family inference, estimate power/precision from pilot variance, recruit more
independent clusters if approved, or label the result exploratory.

## Adaptation, contributor lineage, and withdrawal

Every adapted-ASR run must freeze its train-only contributor set before the first optimizer step and
link every participant withdrawal unit. A pre-freeze withdrawal invalidates the whole mixed run,
deletes checkpoints/optimizer/weights, and requires clean retraining from remaining active units.
Pre-freeze artifacts are neither ordinary-exportable nor ordinary/one-unit backup eligible.

Aggregate/model promotion requires the crash-safe post-cutoff freeze protocol: every contributor
cutoff elapsed, all admitted withdrawal receipts/actions resolved, exact contributor/revision and
input/config/code/schema hashes, immutable staged output, one declared transactional linearization
point, and a higher-fence orphan-cleaning watchdog. A committed model remains restricted and uses a
dedicated encrypted frozen-artifact backup. No machine-unlearning claim is permitted without
specific validation.

## Data card minimum

Before any release, publish purpose/non-purpose, creators/funders, collection dates and protocol,
languages/code-mix/noise, consent/withdrawal/retention, counts and duration distributions, split
algorithm/hashes/leak audit, annotation guide/agreement, exclusions/missingness, volunteered group
counts, licences/provenance, access controls, transformations, known biases/limitations, and allowed
and prohibited uses. Raw voice is identifiable and is not “anonymized.” Default publication is
participant-free aggregate results only.
