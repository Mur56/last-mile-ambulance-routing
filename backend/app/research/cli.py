"""Command-line interface for frozen participant-free benchmarks."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .synthetic_benchmark import run_synthetic_experiment


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a fictional-data benchmark without any model-provider call."
    )
    parser.add_argument(
        "experiment_type",
        choices=("intake", "allocation", "routing_priority", "orchestration_faults", "usability"),
    )
    parser.add_argument("--seed", type=int, default=20260801)
    parser.add_argument("--repetitions", type=int, default=100)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not 1 <= args.repetitions <= 10_000:
        raise SystemExit("--repetitions must be between 1 and 10000")
    result: dict[str, Any] = run_synthetic_experiment(
        args.experiment_type, args.seed, args.repetitions
    )
    rendered = json.dumps(result, sort_keys=True, indent=2) + "\n"
    if args.output is None:
        print(rendered, end="")
        return
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")


if __name__ == "__main__":
    main()
