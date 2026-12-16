"""Tests for honest, deterministic participant-free research metrics."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from backend.app.research import run_synthetic_experiment
from backend.app.research.synthetic_benchmark import INTAKE_CASES


def test_intake_benchmark_is_deterministic_and_computed() -> None:
    first = run_synthetic_experiment("intake", seed=20260801, repetitions=20)
    second = run_synthetic_experiment("intake", seed=20260801, repetitions=20)

    assert first == second
    assert first["status"] == "SYNTHETIC_COMPUTED_RESULT"
    assert first["participant_free"] is True
    assert first["sample_count"] == 20
    assert 0 <= first["category_macro_f1"] <= 1
    assert len(first["dataset_sha256"]) == 64


def test_allocation_benchmark_compares_executable_policies() -> None:
    result = run_synthetic_experiment("allocation", seed=7, repetitions=24)

    assert result["status"] == "SYNTHETIC_COMPUTED_RESULT"
    assert result["evaluated_scenarios"] == 24
    assert result["joint_objective_mean"] <= result["nearest_ambulance_baseline_mean"]
    assert result["reservation_conflict_rate"] == 0


def test_usability_benchmark_never_fabricates_participant_results() -> None:
    result = run_synthetic_experiment("usability", seed=1, repetitions=25)

    assert result["status"] == "NOT_RUN_ETHICS_APPROVAL_REQUIRED"
    assert result["participant_count"] == 0
    assert result["sus_mean"] is None
    assert result["task_completion_rate"] is None


def test_unknown_experiment_is_rejected() -> None:
    try:
        run_synthetic_experiment("unknown", seed=1, repetitions=1)
    except ValueError as exc:
        assert "unsupported experiment type" in str(exc)
    else:
        raise AssertionError("unknown experiment type was accepted")


def test_committed_synthetic_dataset_matches_executable_fixture_and_manifest() -> None:
    root = Path(__file__).resolve().parents[3]
    dataset_path = root / "data" / "synthetic" / "intake_benchmark_v1.jsonl"
    manifest_path = root / "data" / "synthetic" / "manifest.json"
    raw = dataset_path.read_bytes()
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines()]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    expected = [
        {
            "case_id": case.case_id,
            "group_id": case.group_id,
            "text": case.text,
            "category": case.category,
            "urgency": case.urgency,
            "participant_free": True,
        }
        for case in INTAKE_CASES
    ]
    assert rows == expected
    assert manifest["record_count"] == len(rows)
    assert manifest["files"][0]["bytes"] == len(raw)
    assert manifest["files"][0]["sha256"] == hashlib.sha256(raw).hexdigest()
