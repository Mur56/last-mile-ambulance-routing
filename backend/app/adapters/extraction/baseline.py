"""Transparent deterministic baseline and safe provider-failure fallback."""

from __future__ import annotations

import re
from collections.abc import Iterable

from .contracts import (
    AgeField,
    CategoryField,
    ExtractionPayload,
    FieldStatus,
    GenderField,
    LanguageProbability,
    LocationField,
    ProblemCategory,
    TranscriptSegment,
    Urgency,
    UrgencyField,
)

_CATEGORY_TERMS: tuple[tuple[ProblemCategory, tuple[str, ...]], ...] = (
    (ProblemCategory.CARDIAC, ("chest pain", "heart", "छाती", "छातीत")),
    (ProblemCategory.STROKE, ("face droop", "slurred", "one side weak", "stroke", "लकवा")),
    (ProblemCategory.TRAUMA, ("accident", "collision", "fall", "injury", "अपघात")),
    (ProblemCategory.RESPIRATORY, ("cannot breathe", "breathless", "breathing", "सांस", "श्वास")),
    (ProblemCategory.OBSTETRIC, ("pregnant", "labour", "contraction", "गर्भवती")),
    (ProblemCategory.PEDIATRIC, ("child", "baby", "infant", "बच्चा", "मुल")),
    (ProblemCategory.BURN, ("burn", "fire injury", "जला", "भाज")),
)
_P1_TERMS = (
    "unconscious",
    "not breathing",
    "cannot breathe",
    "severe bleeding",
    "collapsed",
    "बेहोश",
)
_P2_TERMS = ("pain", "breathing", "injury", "pregnant", "weak", "bleeding")
_LOCATION_PATTERNS = (
    re.compile(r"\b(?:near|at|outside|beside)\s+(.{3,120})", re.IGNORECASE),
    re.compile(r"\b(?:पास|जवळ)\s+(.{3,120})", re.IGNORECASE),
)


def _matching_segments(segments: Iterable[TranscriptSegment], terms: Iterable[str]) -> list[int]:
    lowered_terms = tuple(term.casefold() for term in terms)
    return [
        segment.segment_id
        for segment in segments
        if any(term in segment.text.casefold() for term in lowered_terms)
    ]


def extract_with_baseline(transcript: str, segments: list[TranscriptSegment]) -> ExtractionPayload:
    text = transcript.casefold()
    category = ProblemCategory.UNKNOWN
    category_evidence: list[int] = []
    contradictions: list[str] = []
    for candidate, terms in _CATEGORY_TERMS:
        evidence = _matching_segments(segments, terms)
        if evidence:
            if category is not ProblemCategory.UNKNOWN:
                contradictions.append("MULTIPLE_CATEGORY_SIGNALS")
            else:
                category = candidate
                category_evidence = evidence

    negated = re.search(r"\b(?:no|not|without)\s+(?:chest pain|bleeding|injury)\b", text)
    if negated:
        contradictions.append("NEGATED_CRITICAL_TERM_PRESENT")

    p1_evidence = _matching_segments(segments, _P1_TERMS)
    p2_evidence = _matching_segments(segments, _P2_TERMS)
    urgency = Urgency.P1 if p1_evidence else Urgency.P2 if p2_evidence else Urgency.UNKNOWN
    urgency_evidence = p1_evidence or p2_evidence

    age_match = re.search(r"\b(\d{1,3})\s*(?:year|yr|years|वर्ष)", text)
    age = int(age_match.group(1)) if age_match and int(age_match.group(1)) <= 125 else None
    age_evidence = _matching_segments(segments, (age_match.group(0),)) if age_match else []

    gender = "unknown"
    gender_terms: tuple[str, ...] = ()
    if any(term in text for term in (" woman", " female", " lady", "महिला")):
        gender, gender_terms = "female", ("woman", "female", "lady", "महिला")
    elif any(term in text for term in (" man", " male", " gentleman", "पुरुष")):
        gender, gender_terms = "male", ("man", "male", "gentleman", "पुरुष")

    location = ""
    for pattern in _LOCATION_PATTERNS:
        match = pattern.search(transcript)
        if match:
            location = re.split(r"[.!?]", match.group(1), maxsplit=1)[0].strip()
            break
    location_evidence = _matching_segments(segments, (location,)) if location else []

    missing: list[str] = []
    questions: list[str] = []
    if category is ProblemCategory.UNKNOWN:
        missing.append("reported_problem_category")
        questions.append("What happened and what symptoms are being reported?")
    if urgency is Urgency.UNKNOWN:
        missing.append("operational_urgency")
        questions.append("Is the person conscious and breathing normally?")
    if not location:
        missing.append("location_phrase")
        questions.append("Which fictional landmark is closest to the simulated patient?")

    supported = 3 - len(missing)
    confidence = max(0.15, min(0.82, 0.34 + supported * 0.16 - len(contradictions) * 0.1))
    languages = [LanguageProbability(code="en", probability=1.0)]
    if re.search(r"[\u0900-\u097f]", transcript):
        languages = [LanguageProbability(code="mixed", probability=0.7)]

    return ExtractionPayload(
        schema_version=1,
        languages=languages,
        reported_problem_category=CategoryField(
            value=category,
            confidence=0.72 if category_evidence else 0.1,
            evidence_segment_ids=category_evidence,
            status=FieldStatus.PROPOSED if category_evidence else FieldStatus.UNKNOWN,
        ),
        operational_urgency=UrgencyField(
            value=urgency,
            confidence=0.74 if urgency_evidence else 0.1,
            evidence_segment_ids=urgency_evidence,
            status=FieldStatus.PROPOSED if urgency_evidence else FieldStatus.UNKNOWN,
        ),
        age=AgeField(
            value=age,
            unit="years",
            confidence=0.9 if age is not None else 0.0,
            evidence_segment_ids=age_evidence,
        ),
        reported_gender=GenderField(
            value=gender,
            confidence=0.8 if gender != "unknown" else 0.0,
            evidence_segment_ids=_matching_segments(segments, gender_terms),
        ),
        special_operational_needs=[],
        location_phrase=LocationField(
            value=location,
            confidence=0.65 if location else 0.0,
            evidence_segment_ids=location_evidence,
        ),
        missing_required_fields=missing,
        contradictions=contradictions,
        clarification_questions=questions,
        overall_confidence=confidence,
    )
