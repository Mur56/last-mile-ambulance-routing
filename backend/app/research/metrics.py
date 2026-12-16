"""Small, dependency-light metrics used by the reproducible synthetic benchmarks."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from typing import TypeVar

Label = TypeVar("Label", bound=str)


def accuracy(y_true: Sequence[Label], y_pred: Sequence[Label]) -> float:
    _same_length(y_true, y_pred)
    if not y_true:
        return 0.0
    return sum(
        expected == predicted for expected, predicted in zip(y_true, y_pred, strict=True)
    ) / len(y_true)


def macro_f1(y_true: Sequence[Label], y_pred: Sequence[Label]) -> float:
    """Unweighted one-vs-rest F1 over labels present in truth or predictions."""

    _same_length(y_true, y_pred)
    labels = sorted(set(y_true) | set(y_pred))
    if not labels:
        return 0.0
    scores: list[float] = []
    for label in labels:
        true_positive = sum(
            expected == label and predicted == label
            for expected, predicted in zip(y_true, y_pred, strict=True)
        )
        false_positive = sum(
            expected != label and predicted == label
            for expected, predicted in zip(y_true, y_pred, strict=True)
        )
        false_negative = sum(
            expected == label and predicted != label
            for expected, predicted in zip(y_true, y_pred, strict=True)
        )
        denominator = 2 * true_positive + false_positive + false_negative
        scores.append(0.0 if denominator == 0 else 2 * true_positive / denominator)
    return sum(scores) / len(scores)


def expected_calibration_error(
    correct: Sequence[bool], confidences: Sequence[float], *, bins: int = 10
) -> float:
    """Top-label ECE with fixed-width bins over [0, 1]."""

    _same_length(correct, confidences)
    if not correct:
        return 0.0
    grouped: dict[int, list[tuple[bool, float]]] = defaultdict(list)
    for is_correct, confidence in zip(correct, confidences, strict=True):
        bounded = min(1.0, max(0.0, confidence))
        index = min(bins - 1, int(bounded * bins))
        grouped[index].append((is_correct, bounded))
    total = len(correct)
    error = 0.0
    for values in grouped.values():
        observed = sum(item[0] for item in values) / len(values)
        predicted = sum(item[1] for item in values) / len(values)
        error += (len(values) / total) * abs(observed - predicted)
    return error


def wilson_interval(
    successes: int, total: int, *, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Two-sided Wilson score interval, used instead of a fragile normal interval."""

    if total <= 0:
        return (0.0, 0.0)
    proportion = successes / total
    denominator = 1 + z * z / total
    centre = proportion + z * z / (2 * total)
    spread = z * math.sqrt((proportion * (1 - proportion) + z * z / (4 * total)) / total)
    return ((centre - spread) / denominator, (centre + spread) / denominator)


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def percentile(values: Sequence[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * min(1.0, max(0.0, quantile))
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _same_length(left: Sequence[object], right: Sequence[object]) -> None:
    if len(left) != len(right):
        raise ValueError("metric inputs must have the same length")
