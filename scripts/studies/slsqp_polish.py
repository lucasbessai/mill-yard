"""Can SLSQP improve the current fleet's joint optimum? Compare it with a start at the baseline.

The joint Quebec problem (three decks and the feature-scored weights, four training
days, relative objective) is solved with the general ``slsqp`` method from two
starts: the saved alpha optimum of a fleet Pareto sweep (found by coordinate
search), and the baseline design. Each start runs at several finite-difference
steps with the same design budget. Every start and result is also scored on the
three held-out validation days, relative to FIFO on those days.

The saved optimum must re-evaluate to its saved objective before anything runs.
Results are deterministic apart from the timings.

    uv run --extra optimization python -u scripts/studies/slsqp_polish.py --workers 12
"""

import argparse
import csv
import json
import subprocess
import time
from dataclasses import replace
from pathlib import Path

from mill_yard.config.loader import load_scenario_files
from mill_yard.config.optimization import load_optimization_config
from mill_yard.optimization.joint import RestrictedProblem
from mill_yard.optimization.pareto import relative_point, validate_designs
from mill_yard.optimization.solve import SlsqpSettings, SolverSettings, solve

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml"
SAVED = ROOT / "results/quebec/fleet_pareto/heavy2+light1/pareto.json"
VALIDATION = [
    ROOT / f"configs/experiments/log_yard/3areas_quebec__{name}_840min.yaml"
    for name in (
        "081trucks_validation_day1",
        "078trucks_validation_day2",
        "075trucks_validation_day3",
    )
]


def git_revision():
    revision = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True)
    dirty = subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT, check=False).returncode
    return revision.strip(), bool(dirty)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alpha", type=float, default=0.5, help="Which saved optimum to start at")
    parser.add_argument("--steps", type=float, nargs="+", default=(0.01, 0.05))
    parser.add_argument("--budget", type=int, default=150, help="Unique designs per run")
    parser.add_argument("--maxiter", type=int, default=50)
    parser.add_argument("--workers", type=int, default=4, help="Processes (0 = one per CPU)")
    parser.add_argument("--output-dir", type=Path, default=Path("runs/slsqp-polish"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    log_lines = []

    def log(message):
        print(message, flush=True)
        log_lines.append(message)

    problem = load_optimization_config(CONFIG).problem
    problem = problem.with_objective(replace(problem.objective, alpha=args.alpha))
    names = [v.name for v in problem.variables]
    saved = next(s for s in json.loads(SAVED.read_text())["solves"] if s["alpha"] == args.alpha)
    optimum = tuple(float(saved["x"][name]) for name in names)
    baseline = tuple(v.baseline for v in problem.variables)
    check = problem.evaluate(optimum)
    log(
        f"Saved alpha={args.alpha} optimum: saved {saved['objective']:.6f}, "
        f"re-evaluated {check.objective:.6f}"
    )
    if abs(check.objective - saved["objective"]) > 1e-9:
        raise SystemExit("The saved optimum does not reproduce; stopping")

    starts = {"optimum": optimum, "baseline": baseline}
    everything = tuple(range(len(names)))
    runs = []
    for start_name, start in starts.items():
        for eps in args.steps:
            wrapped = (
                problem if start == baseline else RestrictedProblem(problem, everything, start)
            )
            settings = SolverSettings(
                method="slsqp",
                budget=args.budget,
                workers=args.workers,
                slsqp=SlsqpSettings(maxiter=args.maxiter, eps=eps),
            )
            began = time.perf_counter()
            result = solve(wrapped, settings)
            best = wrapped.full_design(result.best_x) if wrapped is not problem else result.best_x
            point = relative_point(problem, best, result.best)
            moved = max(
                abs(a - b) / (v.upper - v.lower)
                for a, b, v in zip(best, start, problem.variables, strict=True)
            )
            runs.append(
                {
                    "start": start_name,
                    "eps": eps,
                    "best": best,
                    "result": result,
                    "point": point,
                    "moved": moved,
                    "seconds": time.perf_counter() - began,
                }
            )
            log(
                f"{start_name} start, eps={eps}: {result.baseline.objective:.4f} -> "
                f"{result.best.objective:.4f} (wait {point.relative_wait:.3f}, travel "
                f"{point.relative_travel:.3f}, shortfall {point.shortfall_tonnes:.2f} t); "
                f"{result.evaluations} designs, {result.simulations} simulations, "
                f"{result.iterations} iterations, stop {result.termination_reason}; "
                f"largest move {moved:.3f} of range"
            )

    days = {path.stem: load_scenario_files(path).load() for path in VALIDATION}
    designs = [*starts.values(), *(run["best"] for run in runs)]
    _, points = validate_designs(problem, days, designs, workers=args.workers)
    held_out = dict(
        zip(list(starts) + [f"{r['start']}-{r['eps']}" for r in runs], points, strict=True)
    )
    for name, point in held_out.items():
        log(
            f"Held out, {name}: wait {point.relative_wait:.3f}, travel {point.relative_travel:.3f}, "
            f"shortfall {point.shortfall_tonnes:.2f} t, "
            f"objective {point.objective(args.alpha, problem.objective.shortfall_price):.4f}"
        )

    price = problem.objective.shortfall_price
    rows = []
    for run in runs:
        result, point = run["result"], run["point"]
        start_out, out = held_out[run["start"]], held_out[f"{run['start']}-{run['eps']}"]
        rows.append(
            {
                "start": run["start"],
                "eps": run["eps"],
                "budget": args.budget,
                "maxiter": args.maxiter,
                "train_start_objective": result.baseline.objective,
                "train_objective": result.best.objective,
                "train_change_percent": -result.improvement_percent
                if result.improvement_percent is not None
                else None,
                "train_relative_wait": point.relative_wait,
                "train_relative_travel": point.relative_travel,
                "train_shortfall_tonnes": point.shortfall_tonnes,
                "held_out_start_objective": start_out.objective(args.alpha, price),
                "held_out_objective": out.objective(args.alpha, price),
                "held_out_relative_wait": out.relative_wait,
                "held_out_relative_travel": out.relative_travel,
                "held_out_shortfall_tonnes": out.shortfall_tonnes,
                "designs": result.evaluations,
                "simulations": result.simulations,
                "iterations": result.iterations,
                "termination_reason": result.termination_reason,
                "largest_move_fraction_of_range": run["moved"],
                "seconds": round(run["seconds"], 1),
            }
        )
    with (args.output_dir / "results.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    revision, dirty = git_revision()
    record = {
        "git_revision": revision,
        "git_dirty": dirty,
        "problem": str(CONFIG.relative_to(ROOT)),
        "saved_optimum": str(SAVED.relative_to(ROOT)),
        "alpha": args.alpha,
        "shortfall_price": price,
        "validation_days": list(days),
        "variables": names,
        "starts": {name: dict(zip(names, x, strict=True)) for name, x in starts.items()},
        "runs": [
            {
                "start": run["start"],
                "eps": run["eps"],
                "settings": run["result"].settings,
                "best_x": dict(zip(names, run["best"], strict=True)),
                "best_design": problem.describe(run["best"]),
            }
            for run in runs
        ],
    }
    (args.output_dir / "designs.json").write_text(json.dumps(record, indent=2) + "\n", "utf-8")
    (args.output_dir / "run_log.txt").write_text("\n".join(log_lines) + "\n", "utf-8")
    log(f"Saved results.csv, designs.json, and run_log.txt in {args.output_dir}")


if __name__ == "__main__":
    main()
