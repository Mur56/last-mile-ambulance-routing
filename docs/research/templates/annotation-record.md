# Annotation record template

Use a versioned structured format (CSV/JSON/Parquet with a JSON Schema); this table defines the
minimum semantic fields. Do not store participant-sensitive values in Git.

This template is for the planned annotated speech/text dataset. It is not evidence that annotation
or participant collection has occurred. The repository's current non-speech conformance waveform
has an authored reference script and manifest provenance; it must not be entered as a model-produced
transcript or used in an ASR agreement/accuracy calculation.

| Group | Required fields |
|---|---|
| Identity/lineage | `recording_id`, `withdrawal_unit_id` (restricted only), `scenario_family_id`, `split`, `parent_recording_id`, `guideline_version` |
| Audio | `duration_ms`, `codec`, `device_class`, `source=clean|derived`, `noise_type`, `snr_db`, `channel_filter`, `augmentation_seed`, `quality_flags` |
| Transcript | verbatim text, normalized text, timed segments, disfluencies, unintelligible markers, reviewed English display translation |
| Language | segment/token language where feasible, primary language, code-switch type/proportion, script/transliteration notes |
| Intake gold | category, urgency, age value/unit, volunteered gender, capability/special need labels, missing/contradictory flags, expected abstention |
| Evidence | exact transcript character/time span for every non-null critical field and relation to gold field |
| Location | raw phrase span, accepted gazetteer ID set, lat/lon only in restricted gold build, precision, ambiguity/out-of-bound flags |
| QA | annotator pseudonym, confidence, issue code, exclusion reason, adjudication required, adjudicator, decision/reason, timestamps |

## Per-record QA

- [ ] Scenario family and participant obey the frozen split.
- [ ] No real personal/medical/address/phone content is present; escalation followed if found.
- [ ] Verbatim text preserves disfluency/uncertainty; normalized text does not change meaning.
- [ ] Language/code-switch labels follow the current guide.
- [ ] Every critical gold field has supporting evidence or an explicit `UNKNOWN` reason.
- [ ] Negation, contradiction, missingness, and ambiguity are not converted into positive facts.
- [ ] Location accepts all valid gold candidates/precision and no default coordinate.
- [ ] Derived audio records parent, licence, tool/version, seed, and parameters.
- [ ] Annotator did not view model output and did not self-adjudicate a developed model's test label.
- [ ] Changes retain prior version, actor, reason, and timestamp.
