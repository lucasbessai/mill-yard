"""Benchmark objective components to help choose objective function weights.

Examples:
    python scripts/benchmark_objective_weights.py configs/optimization/layout/example.yaml --runs 100
    python scripts/benchmark_objective_weights.py configs/optimization/layout/example.yaml --policy fifo --runs 100

Without --policy, runs use the random dispatch policy on the configured baseline
layout. With --policy, each run samples the movable asset coordinates and bounds
from the layout optimization YAML, enforcing its minimum spacing constraint.
"""

import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path
from random import Random
from statistics import fmean, stdev

from mill_yard.config.optimization import load_optimization_config
from mill_yard.evaluations.runs import PolicyRun, run_all
from mill_yard.optimization.layout import LayoutProblem
from mill_yard.policies.factory import AUTOMATED_POLICY_NAMES

OUTPUT_PATH = Path("runs/objective_weight_benchmarks/results.csv")
CSV_FIELDS = (
    "timestamp_utc",
    "benchmark_type",
    "layout_config",
    "policy",
    "varied_layout_elements",
    "samples",
    "schedules_per_sample",
    "simulation_count",
    "seed",
    "metric",
    "mean",
    "standard_deviation",
)


def _sample_design(problem: LayoutProblem, random: Random) -> tuple[float, ...]:
    """Draw a feasible design uniformly from each movable asset's bounds."""
    for _ in range(100_000):
        coordinates = tuple(
            random.uniform(lower, upper)
            for asset in problem.assets
            for lower, upper in (asset.x_bounds, asset.y_bounds)
        )
        if all(value <= 0 for value in problem.constraints(coordinates)):
            return coordinates
    raise ValueError("Could not sample a feasible layout after 100000 attempts")


def _statistics(values):
    return f"{fmean(values):.6g},{stdev(values) if len(values) > 1 else 0.0:.6g}"


def _append_csv(rows, path=OUTPUT_PATH):
    """Append benchmark metric rows, adding a header for a new output file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", help="Layout optimization YAML; defines experiments and movable assets")
    parser.add_argument("--runs", type=int, default=30, help="Number of simulations (default: 30)")
    parser.add_argument(
        "--policy",
        choices=AUTOMATED_POLICY_NAMES,
        help="Policy to benchmark; omitted means random policy on the baseline layout",
    )
    parser.add_argument("--seed", type=int, default=0, help="Seed for layout and policy sampling")
    parser.add_argument("--workers", type=int, default=1, help="Simulation processes (0 = one per CPU)")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")

    try:
        config = load_optimization_config(args.config)
        problem = config.problem
        if not isinstance(problem, LayoutProblem):
            raise ValueError("Benchmark config must be a layout_optimization YAML")
        policy = args.policy or "random"
        random = Random(args.seed)
        designs = (
            [_sample_design(problem, random) for _ in range(args.runs)]
            if args.policy
            else [problem.baseline] * args.runs
        )
        schedules = (problem.schedule, *problem.additional_schedules)
        runs = [
            PolicyRun(
                problem.scenario(design, schedule),
                policy,
                problem.policy_parameters if args.policy else None,
                args.seed + index,
                problem.objective,
            )
            for index, design in enumerate(designs)
            for schedule in schedules
        ]
        outcomes = run_all(runs, args.workers)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))

    print(f"Config: {config.source.path}")
    print(
        f"Policy: {policy}; replicates: {len(designs)}; schedules per replicate: {len(schedules)}; "
        f"simulations: {len(outcomes)}; random layout: {bool(args.policy)}"
    )
    print("metric,mean,standard_deviation")
    metrics = (
        ("objective", lambda item: item.score.total),
        ("truck_wait_minutes", lambda item: item.score.truck_wait_minutes),
        ("travel_metres", lambda item: item.score.travel_metres),
        ("shortfall_tonnes", lambda item: item.score.shortfall_tonnes),
    )
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    benchmark_type = "layout" if args.policy else "policy"
    varied_elements = ";".join(f"{asset.kind}.{asset.id}" for asset in problem.assets) if args.policy else ""
    csv_rows = []
    for label, metric in metrics:
        values = [
            fmean(metric(outcome) for outcome in outcomes[index * len(schedules):(index + 1) * len(schedules)])
            for index in range(len(designs))
        ]
        print(f"{label},{_statistics(values)}")
        csv_rows.append(
            {
                "timestamp_utc": timestamp,
                "benchmark_type": benchmark_type,
                "layout_config": Path(config.source.path).name,
                "policy": policy,
                "varied_layout_elements": varied_elements,
                "samples": len(designs),
                "schedules_per_sample": len(schedules),
                "simulation_count": len(outcomes),
                "seed": args.seed,
                "metric": label,
                "mean": fmean(values),
                "standard_deviation": stdev(values) if len(values) > 1 else 0.0,
            }
        )
    replicate_seconds = [
        sum(item.seconds for item in outcomes[index * len(schedules):(index + 1) * len(schedules)])
        for index in range(len(designs))
    ]
    print(f"mean_seconds,{fmean(replicate_seconds):.6g}")
    _append_csv(csv_rows)
    print(f"Appended benchmark results: {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
