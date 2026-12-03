"""Test joint layout and dispatch optimization from widely separated pile positions."""

import argparse
import json
import random
from dataclasses import asdict, replace
from math import dist, isfinite
from pathlib import Path

CONFIG = Path("configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml")
VALIDATION = Path("configs/experiments/log_yard")


def distant_start(problem, rng, min_shift):
    indices = problem.layout_indices
    variables = [problem.variables[i] for i in indices]
    baseline = problem.baseline
    for _ in range(20_000):
        layout = tuple(rng.uniform(v.lower, v.upper) for v in variables)
        if any(g > 0 for g in problem.layout.constraints(layout)):
            continue
        if all(
            dist(layout[i : i + 2], baseline[i : i + 2]) >= min_shift
            for i in range(0, len(layout), 2)
        ):
            return (*layout, *baseline[len(layout) :])
    raise ValueError(f"No feasible start found with every pile at least {min_shift:g} m away")


def write_results(path, data):
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    pending.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--starts", type=int, default=6, help="Original layout plus random starts")
    parser.add_argument("--min-shift", type=float, default=60, help="Metres per pile from original")
    parser.add_argument("--seed", type=int, default=7, help="Seed for sampling starting layouts")
    parser.add_argument("--method", choices=("coordinate", "omads"), default="coordinate")
    parser.add_argument("--budget", type=int, default=150, help="Unique designs per start")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.starts < 2 or not isfinite(args.min_shift) or args.min_shift <= 0:
        parser.error("Use at least two starts and a positive, finite shift")
    if args.output.exists():
        parser.error("Choose a new output path")
    if not CONFIG.is_file():
        parser.error(
            "The joint preset is missing here. Run uv from a feature/mdo checkout "
            "or the mill-yard-regime-results worktree."
        )

    from mill_yard.config.loader import load_scenario_files
    from mill_yard.config.optimization import load_optimization_config
    from mill_yard.optimization.joint import JointProblem, RestrictedProblem
    from mill_yard.optimization.pareto import validate_designs
    from mill_yard.optimization.problem import OutcomeStore
    from mill_yard.optimization.solve import solve

    try:
        config = load_optimization_config(CONFIG)
        problem = config.problem
        if not isinstance(problem, JointProblem):
            raise ValueError("The Quebec preset must define a joint problem")
        settings = replace(
            config.solver, method=args.method, budget=args.budget, workers=args.workers
        )
        rng = random.Random(args.seed)
        starts = [problem.baseline] + [
            distant_start(problem, rng, args.min_shift) for _ in range(args.starts - 1)
        ]
        paths = sorted(VALIDATION.glob("3areas_quebec__*trucks_validation_day*_840min.yaml"))
        if len(paths) != 3:
            raise ValueError("Expected three independent regular validation days")
        held_out = {path.stem: load_scenario_files(path).load() for path in paths}
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    names = [v.name for v in problem.variables]
    results = {
        "config": asdict(config.source),
        "problem": problem.metadata(),
        "solver": settings.metadata(),
        "start_seed": args.seed,
        "min_start_shift_metres": args.min_shift,
        "validation_days": list(held_out),
        "runs": [],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    store = OutcomeStore()
    finalists = []
    for index, start in enumerate(starts):
        # Change the solver's starting point only. The underlying yard and FIFO
        # denominators remain fixed, and all nine variables are still free.
        wrapped = RestrictedProblem(problem, tuple(range(len(names))), start)
        result = solve(wrapped, settings, outcomes=store)
        best = wrapped.full_design(result.best_x)
        finalists.append(best)
        description = problem.describe(best)
        reference = results["runs"][0]["final"]["locations"] if index else description["locations"]
        offsets = {
            key: dist((p["x"], p["y"]), (reference[key]["x"], reference[key]["y"]))
            for key, p in description["locations"].items()
        }
        results["runs"].append(
            {
                "start_index": index,
                "start": problem.describe(start),
                "start_score": result.baseline.objective,
                "final": description,
                "final_score": result.best.objective,
                "distance_from_control_metres": offsets,
                "evaluations": result.evaluations,
                "new_simulations": result.simulations,
                "stop_reason": result.termination_reason,
                "history": [
                    {
                        "evaluation": point.evaluation,
                        "x": dict(zip(names, point.x, strict=True)),
                        "objective": point.objective if isfinite(point.objective) else None,
                        "violation": point.violation,
                        "incumbent_objective": point.best_objective,
                    }
                    for point in result.history
                ],
            }
        )
        write_results(args.output, results)
        print(f"Start {index}: score {result.best.objective:.4f}, offsets {offsets}", flush=True)

    _, checks = validate_designs(problem, held_out, finalists, workers=args.workers)
    for run, point in zip(results["runs"], checks, strict=True):
        run["validation"] = {
            **asdict(point),
            "objective": point.objective(
                problem.objective.alpha, problem.objective.shortfall_price
            ),
        }
    write_results(args.output, results)
    print(f"Saved {args.output}", flush=True)


if __name__ == "__main__":
    main()
