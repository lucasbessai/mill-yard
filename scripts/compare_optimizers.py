"""Solve one optimization problem with several methods and compare convergence.

Each method gets the same budget and seed. Prints one CSV row per method; --plot
overlays best-objective histories and --save writes each run under runs/.
"""

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from mill_yard.config.optimization import load_optimization_config
from mill_yard.optimization.plots import plot_convergence
from mill_yard.optimization.results import save_optimization
from mill_yard.optimization.solve import METHODS, solve


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Policy or layout optimization problem YAML")
    parser.add_argument("--methods", nargs="+", choices=METHODS, default=["omads", "de"])
    parser.add_argument("--budget", type=int, help="Override the problem's budget")
    parser.add_argument("--seed", type=int, help="Override the problem's seed")
    parser.add_argument("--workers", type=int, help="Simulation processes (0 = one per CPU)")
    parser.add_argument("--plot", type=Path, help="Save overlaid convergence histories")
    parser.add_argument("--save", action="store_true", help="Save each run under runs/")
    args = parser.parse_args()
    config = load_optimization_config(args.config)
    overrides = {
        k: v
        for k, v in (("budget", args.budget), ("seed", args.seed), ("workers", args.workers))
        if v is not None
    }
    results = {}
    print(
        "method,baseline_objective,best_objective,improvement_percent,evaluations,"
        "simulations,termination,seconds"
    )
    for method in args.methods:
        if method == "de" and config.problem.constraint_count:
            print(f"Skipping de: {args.config.name} has constraints", file=sys.stderr)
            continue
        print(f"Running {method}", file=sys.stderr, flush=True)
        result = solve(config.problem, replace(config.solver, method=method, **overrides))
        results[method] = result
        improvement = result.improvement_percent
        print(
            f"{method},{result.baseline.objective:.6g},{result.best.objective:.6g},"
            f"{'' if improvement is None else f'{improvement:.3f}'},{result.evaluations},"
            f"{result.simulations},{result.termination_reason},{result.runtime_seconds:.2f}",
            flush=True,
        )
        if args.save:
            path = save_optimization(config.problem, result, source=config.source)
            print(f"Saved {method}: {path}", file=sys.stderr)
    if args.plot and results:
        print(f"Saved {plot_convergence(results, args.plot)}", file=sys.stderr)


if __name__ == "__main__":
    main()
