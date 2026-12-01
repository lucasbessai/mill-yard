"""Compare layout solvers across yard definitions, policies, and starting layouts.

Each row is one solver run. Algorithms receive the same design, start, seed, and
unique-evaluation budget, making paired comparisons possible within each case.
"""

import argparse
import csv
import hashlib
import random
import sys
from dataclasses import replace
from pathlib import Path

from mill_yard.config.optimization import load_optimization_config
from mill_yard.config.policy import load_policy_parameters
from mill_yard.optimization.solve import solve
from mill_yard.policies.factory import policy_spec

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIGS = [
    ROOT / "configs/optimization/layout/1area_multi_mill__004trucks__2piles.yaml",
    ROOT / "configs/optimization/layout/3areas_central__042trucks__4piles.yaml",
    ROOT / "configs/optimization/layout/3areas_quebec__070trucks__3piles.yaml",
]
DEFAULT_POLICIES = ["fifo", "feature-scored", "longest-queue-first"]
DEFAULT_METHODS = ["omads", "coordinate"]
FIELDS = [
    "problem",
    "policy",
    "start_layout",
    "method",
    "baseline_objective",
    "final_objective",
    "improvement_percent",
    "evaluations",
    "simulations",
    "runtime_seconds",
    "termination_reason",
    "feasible",
]


def _rng(seed, problem_name, start_index):
    key = f"{seed}:{problem_name}:{start_index}".encode()
    stable_seed = int.from_bytes(hashlib.sha256(key).digest()[:8], "big")
    return random.Random(stable_seed)


def _starting_problem(problem, start_index, rng):
    """Return a problem at a reproducible feasible start; index zero is baseline."""
    if start_index == 0:
        return problem
    variables = problem.variables
    baseline = problem.baseline
    for _ in range(5000):
        # Keep starts near the configured layout so all profiles remain plausible.
        x = tuple(
            min(
                variable.upper,
                max(
                    variable.lower,
                    center + rng.gauss(0, 0.12 * (variable.upper - variable.lower)),
                ),
            )
            for variable, center in zip(variables, baseline, strict=True)
        )
        if all(value <= 0 for value in problem.constraints(x)):
            return replace(problem, yard=problem.yard_design(x))
    raise ValueError(
        f"Could not generate feasible start layout {start_index + 1} "
        "after 5000 attempts; adjust the bounds or min_spacing"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--configs", nargs="+", type=Path, default=DEFAULT_CONFIGS)
    parser.add_argument("--policies", nargs="+", default=DEFAULT_POLICIES)
    parser.add_argument("--methods", nargs="+", choices=("omads", "coordinate"), default=DEFAULT_METHODS)
    parser.add_argument("--starts", type=int, default=3, help="Feasible starting layouts per case")
    parser.add_argument("--budget", type=int, default=12, help="Unique evaluations per solver run")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", type=Path, default=Path("runs/optimization/algorithm_analysis.csv"))
    parser.add_argument(
        "--overwrite", action="store_true", help="Allow overwriting an existing output CSV"
    )
    parser.add_argument("--yes", action="store_true", help="Skip the run confirmation prompt")
    args = parser.parse_args()
    if args.starts < 1 or args.budget < 1:
        parser.error("--starts and --budget must be positive")

    configs = [(path, load_optimization_config(path)) for path in args.configs]
    if any(config.problem.kind != "layout" for _, config in configs):
        parser.error("All --configs must be layout optimization problems")
    for policy in args.policies:
        if not policy_spec(policy).automated:
            parser.error(f"Policy {policy} is not automated")

    print(
        "Warning: this benchmark is expected to take about 30 minutes with the default "
        "27 cases, 12 evaluations per run, and four workers.",
        file=sys.stderr,
        flush=True,
    )
    if not args.yes:
        if not sys.stdin.isatty():
            parser.error("Run confirmation required; rerun with --yes to start the benchmark")
        answer = input("Start the benchmark now? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Cancelled; the benchmark was not started.", file=sys.stderr)
            return 1

    if args.output.exists() and not args.overwrite:
        if not sys.stdin.isatty():
            parser.error(
                f"Output already exists: {args.output}. Choose a different --output or "
                "rerun with --overwrite."
            )
        answer = input(f"Overwrite existing {args.output}? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Cancelled; existing results were left unchanged.", file=sys.stderr)
            return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for path, config in configs:
            source_problem = config.problem
            for policy in args.policies:
                policy_problem = replace(
                    source_problem,
                    policy=policy,
                    policy_parameters=load_policy_parameters(policy),
                )
                for start_index in range(args.starts):
                    start_name = f"baseline" if start_index == 0 else f"random_{start_index}"
                    rng = _rng(args.seed, path.stem, start_index)
                    problem = _starting_problem(policy_problem, start_index, rng)
                    for method in args.methods:
                        print(
                            f"{path.stem} | {policy} | {start_name} | {method}",
                            flush=True,
                        )
                        result = solve(
                            problem,
                            replace(
                                config.solver,
                                method=method,
                                budget=args.budget,
                                seed=args.seed,
                                workers=args.workers,
                            ),
                        )
                        writer.writerow(
                            {
                                "problem": path.stem,
                                "policy": policy,
                                "start_layout": start_name,
                                "method": method,
                                "baseline_objective": result.baseline.objective,
                                "final_objective": result.best.objective,
                                "improvement_percent": result.improvement_percent,
                                "evaluations": result.evaluations,
                                "simulations": result.simulations,
                                "runtime_seconds": result.runtime_seconds,
                                "termination_reason": result.termination_reason,
                                "feasible": result.best.feasible,
                            }
                        )
                        stream.flush()
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
