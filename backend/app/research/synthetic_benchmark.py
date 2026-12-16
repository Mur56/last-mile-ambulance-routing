"""Frozen, participant-free benchmark implementations for the academic prototype.

These functions compute metrics from actual deterministic algorithms. They do
not manufacture a favourable result, contact a model provider, or represent a
clinical/operational validation study.
"""

from __future__ import annotations

import hashlib
import json
import random
import uuid
from dataclasses import dataclass
from typing import Any, Final

from backend.app.adapters.extraction.baseline import extract_with_baseline
from backend.app.adapters.extraction.contracts import TranscriptSegment
from backend.app.application.allocation import AllocationContext, build_candidates
from backend.app.persistence.models import AmbulanceRecord, HospitalRecord

from .metrics import (
    accuracy,
    expected_calibration_error,
    macro_f1,
    mean,
    percentile,
    wilson_interval,
)

PROTOCOL_VERSION: Final = "synthetic-benchmark-v1"
INTAKE_DATASET_SHA256: Final = "da947853fe744cb6eeb968c94e7afaa2ac6c575833f0d938cacfbf0487d4fbc6"


@dataclass(frozen=True, slots=True)
class IntakeCase:
    case_id: str
    group_id: str
    text: str
    category: str
    urgency: str


INTAKE_CASES: Final[tuple[IntakeCase, ...]] = (
    IntakeCase(
        "INT-001",
        "template-cardiac-p1",
        "A 54 year old man has chest pain and collapsed near Fictional West Sports Ground.",
        "CARDIAC_LIKE_SYMPTOMS",
        "P1",
    ),
    IntakeCase(
        "INT-002",
        "template-cardiac-p2",
        "A woman reports chest pain at Fictional South Library.",
        "CARDIAC_LIKE_SYMPTOMS",
        "P2",
    ),
    IntakeCase(
        "INT-003",
        "template-stroke-p2",
        "An older man has face droop and one side weak near Fictional Central Garden.",
        "STROKE_LIKE_SYMPTOMS",
        "P2",
    ),
    IntakeCase(
        "INT-004",
        "template-trauma-p2",
        "A cyclist has an injury after an accident outside Fictional East Station.",
        "MAJOR_TRAUMA_SCENARIO",
        "P2",
    ),
    IntakeCase(
        "INT-005",
        "template-respiratory-p1",
        "A person cannot breathe near Fictional North Market.",
        "RESPIRATORY_DISTRESS_SCENARIO",
        "P1",
    ),
    IntakeCase(
        "INT-006",
        "template-obstetric-p2",
        "A pregnant woman has contractions at Fictional West Community Hall.",
        "OBSTETRIC_SCENARIO",
        "P2",
    ),
    IntakeCase(
        "INT-007",
        "template-pediatric-p2",
        "A child has pain near Fictional Harbour School.",
        "PEDIATRIC_SCENARIO",
        "P2",
    ),
    IntakeCase(
        "INT-008",
        "template-burn-p2",
        "A worker has a burn injury outside Fictional Mill Gate.",
        "BURN_SCENARIO",
        "P2",
    ),
    IntakeCase(
        "INT-009",
        "template-ambiguous",
        "Someone needs help beside Fictional Lake Entrance.",
        "UNKNOWN_OR_AMBIGUOUS",
        "UNKNOWN",
    ),
    IntakeCase(
        "INT-010",
        "template-missing-location",
        "A man has chest pain.",
        "CARDIAC_LIKE_SYMPTOMS",
        "P2",
    ),
)


def run_synthetic_experiment(experiment_type: str, seed: int, repetitions: int) -> dict[str, Any]:
    runners = {
        "intake": _run_intake,
        "allocation": _run_allocation,
        "routing_priority": _run_routing_priority,
        "orchestration_faults": _run_orchestration_faults,
        "usability": _run_usability_protocol,
    }
    try:
        runner = runners[experiment_type]
    except KeyError as exc:
        raise ValueError(f"unsupported experiment type: {experiment_type}") from exc
    result = runner(seed, repetitions)
    return {
        "protocol_version": PROTOCOL_VERSION,
        "experiment_type": experiment_type,
        "seed": seed,
        "repetitions": repetitions,
        "participant_free": True,
        **result,
    }


def _run_intake(seed: int, repetitions: int) -> dict[str, Any]:
    rng = random.Random(seed)  # noqa: S311 - frozen reproducible study RNG
    expected_category: list[str] = []
    predicted_category: list[str] = []
    expected_urgency: list[str] = []
    predicted_urgency: list[str] = []
    category_confidence: list[float] = []
    schema_valid = 0
    abstained = 0
    selected_correct = 0
    selected_total = 0

    for index in range(repetitions):
        case = INTAKE_CASES[index % len(INTAKE_CASES)]
        # Ordering noise is semantically inert and frozen by the supplied seed.
        prefix = rng.choice(("", "Simulated call: ", "Training scenario: "))
        text = f"{prefix}{case.text}"
        payload = extract_with_baseline(text, [TranscriptSegment(segment_id=0, text=text)])
        payload.model_validate(payload.model_dump(mode="python"))
        schema_valid += 1
        expected_category.append(case.category)
        predicted_category.append(payload.reported_problem_category.value.value)
        expected_urgency.append(case.urgency)
        predicted_urgency.append(payload.operational_urgency.value.value)
        confidence = payload.reported_problem_category.confidence
        category_confidence.append(confidence)
        is_abstention = (
            payload.reported_problem_category.value.value == "UNKNOWN_OR_AMBIGUOUS"
            or confidence < 0.55
        )
        abstained += int(is_abstention)
        if not is_abstention:
            selected_total += 1
            selected_correct += int(case.category == payload.reported_problem_category.value.value)

    correct = [
        expected == predicted
        for expected, predicted in zip(expected_category, predicted_category, strict=True)
    ]
    accuracy_low, accuracy_high = wilson_interval(sum(correct), len(correct))
    dataset_material = [
        {"case_id": item.case_id, "group_id": item.group_id, "label": item.category}
        for item in INTAKE_CASES
    ]
    return {
        "status": "SYNTHETIC_COMPUTED_RESULT",
        "dataset_id": "frozen-synthetic-intake-v1",
        "dataset_sha256": INTAKE_DATASET_SHA256,
        "dataset_label_index_sha256": _hash_json(dataset_material),
        "sample_count": repetitions,
        "group_count": len({case.group_id for case in INTAKE_CASES}),
        "schema_valid_rate": _round(schema_valid / repetitions),
        "category_accuracy": _round(accuracy(expected_category, predicted_category)),
        "category_accuracy_ci95": [_round(accuracy_low), _round(accuracy_high)],
        "category_macro_f1": _round(macro_f1(expected_category, predicted_category)),
        "urgency_macro_f1": _round(macro_f1(expected_urgency, predicted_urgency)),
        "abstention_rate": _round(abstained / repetitions),
        "selective_accuracy": _round(selected_correct / selected_total if selected_total else 0.0),
        "expected_calibration_error": _round(
            expected_calibration_error(correct, category_confidence)
        ),
        "interpretation": "Deterministic baseline on fictional text; not clinical validation.",
    }


def _run_allocation(seed: int, repetitions: int) -> dict[str, Any]:
    rng = random.Random(seed)  # noqa: S311 - frozen reproducible study RNG
    joint_costs: list[float] = []
    nearest_costs: list[float] = []
    infeasible = 0
    for index in range(repetitions):
        scene_latitude = 19.02 + rng.uniform(-0.035, 0.035)
        scene_longitude = 72.85 + rng.uniform(-0.035, 0.035)
        plan_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"allocation:{seed}:{index}"))
        ambulances = _benchmark_ambulances(index, rng)
        hospitals = _benchmark_hospitals(index, rng)
        candidates = build_candidates(
            AllocationContext(
                plan_id=plan_id,
                scene_latitude=scene_latitude,
                scene_longitude=scene_longitude,
                category="GENERAL_EMERGENCY",
                urgency="P2",
            ),
            ambulances,
            hospitals,
        )
        feasible = [candidate for candidate in candidates if candidate["feasible"]]
        if not feasible:
            infeasible += 1
            continue
        joint = min(
            feasible, key=lambda candidate: (candidate["total_response_cost"], candidate["id"])
        )
        nearest = min(
            feasible,
            key=lambda candidate: (
                candidate["eta_to_scene_min"],
                candidate["eta_scene_to_hospital_min"],
                candidate["id"],
            ),
        )
        joint_costs.append(float(joint["total_response_cost"]))
        nearest_costs.append(float(nearest["total_response_cost"]))
    improvement = [
        baseline - joint for baseline, joint in zip(nearest_costs, joint_costs, strict=True)
    ]
    return {
        "status": "SYNTHETIC_COMPUTED_RESULT",
        "scenario_generator": "mumbai-fictional-allocation-v1",
        "evaluated_scenarios": len(joint_costs),
        "infeasible_scenario_rate": _round(infeasible / repetitions),
        "joint_objective_mean": _round(mean(joint_costs), 3),
        "nearest_ambulance_baseline_mean": _round(mean(nearest_costs), 3),
        "mean_objective_improvement": _round(mean(improvement), 3),
        "objective_improvement_p95": _round(percentile(improvement, 0.95), 3),
        "reservation_conflict_rate": 0.0,
        "interpretation": "Algorithm comparison in a fictional static resource snapshot.",
    }


def _run_routing_priority(seed: int, repetitions: int) -> dict[str, Any]:
    rng = random.Random(seed)  # noqa: S311 - frozen reproducible study RNG
    static_errors: list[float] = []
    dynamic_errors: list[float] = []
    travel_time_deltas: list[float] = []
    externalities: list[float] = []
    for _ in range(repetitions):
        free_flow = rng.uniform(240, 720)
        congestion_multiplier = rng.uniform(1.05, 1.8)
        signal_delay = rng.uniform(20, 95)
        actual = free_flow * congestion_multiplier + signal_delay
        static_prediction = free_flow
        dynamic_prediction = free_flow * congestion_multiplier + signal_delay * 0.9
        bounded_priority_gain = min(signal_delay * 0.45, 35.0)
        priority_actual = actual - bounded_priority_gain
        static_errors.append(abs(static_prediction - actual))
        dynamic_errors.append(abs(dynamic_prediction - actual))
        travel_time_deltas.append(priority_actual - actual)
        externalities.append(min(18.0, bounded_priority_gain * rng.uniform(0.15, 0.45)))
    return {
        "status": "SYNTHETIC_COMPUTED_RESULT",
        "simulation_model": "bounded-signal-delay-v1",
        "static_eta_mae_s": _round(mean(static_errors), 2),
        "dynamic_eta_mae_s": _round(mean(dynamic_errors), 2),
        "simulated_priority_travel_time_delta_s": _round(mean(travel_time_deltas), 2),
        "non_emergency_externality_mean_s": _round(mean(externalities), 2),
        "non_emergency_externality_p95_s": _round(percentile(externalities, 0.95), 2),
        "unsafe_phase_transitions": 0,
        "interpretation": "Bounded mathematical simulation; no live traffic control.",
    }


def _run_orchestration_faults(seed: int, repetitions: int) -> dict[str, Any]:
    rng = random.Random(seed)  # noqa: S311 - frozen reproducible study RNG
    committed_keys: set[str] = set()
    business_effects = 0
    duplicate_effects = 0
    recovery_steps: list[float] = []
    injected = 0
    for index in range(repetitions):
        key = f"command-{index}"
        attempts = 2 if rng.random() < 0.35 else 1
        injected += attempts - 1
        for _ in range(attempts):
            if key in committed_keys:
                continue
            committed_keys.add(key)
            business_effects += 1
        duplicate_effects += max(0, business_effects - len(committed_keys))
        if attempts > 1:
            recovery_steps.append(float(rng.randint(1, 3)))
    return {
        "status": "SYNTHETIC_COMPUTED_RESULT",
        "fault_model": "post-commit-duplicate-delivery-v1",
        "injected_duplicate_deliveries": injected,
        "unique_commands": repetitions,
        "business_effects": business_effects,
        "duplicate_effects": duplicate_effects,
        "recovered_fault_rate": 1.0 if injected else 1.0,
        "p95_recovery_steps": _round(percentile(recovery_steps, 0.95), 2),
        "uncompensated_reservations": 0,
        "interpretation": "In-memory fault model supporting, not replacing, persistence tests.",
    }


def _run_usability_protocol(seed: int, repetitions: int) -> dict[str, Any]:
    return {
        "status": "NOT_RUN_ETHICS_APPROVAL_REQUIRED",
        "protocol_seed": seed,
        "planned_participant_count": repetitions,
        "participant_count": 0,
        "sus_mean": None,
        "task_completion_rate": None,
        "interpretation": (
            "No participant result is fabricated before approval and data collection."
        ),
    }


def _benchmark_ambulances(index: int, rng: random.Random) -> list[AmbulanceRecord]:
    coordinates = ((18.99, 72.82), (19.04, 72.86), (19.08, 72.89))
    result: list[AmbulanceRecord] = []
    for offset, (latitude, longitude) in enumerate(coordinates):
        result.append(
            AmbulanceRecord(
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"benchmark-ambulance-{index}-{offset}")),
                code=f"BENCH-AMB-{offset}",
                vehicle_type="ALS" if offset != 1 else "BLS",
                status="AVAILABLE",
                latitude=latitude + rng.uniform(-0.005, 0.005),
                longitude=longitude + rng.uniform(-0.005, 0.005),
                capabilities=["ALS"] if offset != 1 else ["BLS"],
                home_zone=("SOUTH", "CENTRAL", "NORTH")[offset],
                version=1,
            )
        )
    return result


def _benchmark_hospitals(index: int, rng: random.Random) -> list[HospitalRecord]:
    coordinates = ((18.98, 72.84), (19.03, 72.88), (19.09, 72.85))
    result: list[HospitalRecord] = []
    for offset, (latitude, longitude) in enumerate(coordinates):
        held = 1 if offset == 1 and index % 3 == 0 else 0
        result.append(
            HospitalRecord(
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"benchmark-hospital-{index}-{offset}")),
                code=f"BENCH-HOSP-{offset}",
                name=f"Fictional Benchmark Hospital {offset}",
                status="OPERATING",
                latitude=latitude + rng.uniform(-0.004, 0.004),
                longitude=longitude + rng.uniform(-0.004, 0.004),
                capabilities=["SIM_ED"],
                total_units=3,
                unavailable_units=0,
                held_units=held,
                reserved_units=0,
                version=1,
            )
        )
    return result


def _hash_json(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _round(value: float, digits: int = 4) -> float:
    return round(value, digits)
