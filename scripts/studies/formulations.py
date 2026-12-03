"""Compare single-subsystem, sequential, and coupled formulations on one problem.

All formulations minimize the same joint problem (by default the Quebec log
yard's decks and feature-scored weights on the four training days, at the
file's alpha and shortfall price):

- policy only: weights optimized at the baseline layout;
- layout only: decks optimized with the baseline weights;
- sequential: layout first, then weights at that layout (half the budget each);
- alternating: block coordinate descent over layout and weights;
- joint: all variables at once;
- nested: decks outside, each evaluated by an inner weight optimization (two
  polls per level; it costs about twice the others' budget).

Each formulation runs from the same starts (the baseline and seeded random
feasible designs). Cost is counted as designs evaluated, including designs an
earlier run already simulated (all runs share one outcome store, so reuse saves
time but not counted cost). Final designs are re-scored on the held-out days.

    uv run python -u scripts/studies/formulations.py --workers 8 --save
"""

import argparse
import json
import random
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from mill_yard.config.loader import load_scenario_files
from mill_yard.config.optimization import load_optimization_config
from mill_yard.optimization.joint import NestedProblem, RestrictedProblem, alternate
from mill_yard.optimization.pareto import relative_point, validate_designs
from mill_yard.optimization.problem import OutcomeStore
from mill_yard.optimization.solve import SolverSettings, solve

ROOT = Path(__file__).resolve().parents[2]
PROBLEM = ROOT / "configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml"
VALIDATION = [
    ROOT / f"configs/experiments/log_yard/3areas_quebec__{name}_840min.yaml"
    for name in (
        "081trucks_validation_day1",
        "078trucks_validation_day2",
        "075trucks_validation_day3",
    )
]
# Nested budgets (outer layout designs, inner weight designs per outer design). Coordinate
# search needs about two polls per level: 1 + 2 x 12 outer, 1 + 2 x 6 inner designs.
NESTED = (25, 13)
FORMULATIONS = ("policy only", "layout only", "sequential", "alternating", "joint", "nested")


def random_start(problem, rng):
    """A feasible design drawn uniformly within bounds (spacing checked)."""
    layout_n = len(problem.layout.variables)
    while True:
        x = tuple(rng.uniform(v.lower, v.upper) for v in problem.variables)
        if all(g <= 0 for g in problem.layout.constraints(x[:layout_n])):
            return x


def block_start(problem, start, free):
    """Start values for the free block; the other variables stay at the baseline."""
    base = list(problem.baseline)
    for i in free:
        base[i] = start[i]
    return tuple(base)


def restricted_solve(problem, free, x, settings, store):
    restricted = RestrictedProblem(problem, free, x)
    result = solve(restricted, settings, outcomes=store)
    return restricted.full_design(result.best_x), result


def run(name, problem, start, budget, settings, store, nested_budgets=NESTED):
    """Return (final x, designs evaluated, new simulations) for one formulation."""
    layout, policy = problem.layout_indices, problem.policy_indices
    everything = layout + policy
    s = replace(settings, budget=budget)
    half = replace(settings, budget=budget // 2)
    if name == "policy only":
        x, r = restricted_solve(problem, policy, block_start(problem, start, policy), s, store)
        return x, r.evaluations, r.simulations
    if name == "layout only":
        x, r = restricted_solve(problem, layout, block_start(problem, start, layout), s, store)
        return x, r.evaluations, r.simulations
    if name == "sequential":
        x, first = restricted_solve(problem, layout, start, half, store)
        x, second = restricted_solve(problem, policy, x, half, store)
        return x, first.evaluations + second.evaluations, first.simulations + second.simulations
    if name == "alternating":
        quarter = replace(settings, budget=budget // 4)
        result = alternate(
            problem, [layout, policy], quarter, x0=start, max_cycles=2, outcomes=store
        )
        return result.x, result.evaluations, result.simulations
    if name == "joint":
        x, r = restricted_solve(problem, everything, start, s, store)
        return x, r.evaluations, r.simulations
    if name == "nested":
        inner = replace(settings, budget=nested_budgets[1])
        nested = NestedProblem(problem, layout, inner, outcomes=store, x0=start)
        outer = solve(nested, replace(settings, budget=nested_budgets[0]))
        best = min(nested.inner_log, key=lambda entry: problem_value(problem, entry[0], store))
        return (
            best[0],
            sum(entry[1] for entry in nested.inner_log),
            sum(entry[2] for entry in nested.inner_log) + outer.simulations,
        )
    raise ValueError(name)


def problem_value(problem, x, store):
    outcomes = store.outcomes.get(tuple(x))
    if not outcomes:
        return float("inf")
    evaluation = problem.reduce(x, outcomes)
    return evaluation.objective if evaluation.feasible else float("inf")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--problem", default=str(PROBLEM), help="Joint problem YAML")
    parser.add_argument("--budget", type=int, default=150, help="Designs per formulation")
    parser.add_argument("--starts", type=int, default=3, help="Baseline plus random starts")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--nested",
        nargs=2,
        type=int,
        default=list(NESTED),
        metavar=("OUTER", "INNER"),
        help="Nested budgets: outer layout designs, inner weight designs per outer design",
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--save", action="store_true", help="Write results/quebec/formulations/")
    args = parser.parse_args()

    config = load_optimization_config(args.problem)
    problem = config.problem
    settings = SolverSettings(method="coordinate", workers=args.workers)
    rng = random.Random(args.seed)
    starts = [problem.baseline] + [random_start(problem, rng) for _ in range(args.starts - 1)]
    store = OutcomeStore()
    baseline_value = None
    records = []
    for index, start in enumerate(starts):
        for name in FORMULATIONS:
            t0 = perf_counter()
            x, designs, simulations = run(
                name, problem, start, args.budget, settings, store, tuple(args.nested)
            )
            evaluation = problem.reduce(x, store.outcomes[tuple(x)])
            point = relative_point(problem, x, evaluation)
            if baseline_value is None:
                baseline_value = problem_value(problem, problem.baseline, store)
            records.append(
                {
                    "start": index,
                    "formulation": name,
                    "objective": evaluation.objective,
                    "relative_wait": point.relative_wait,
                    "relative_travel": point.relative_travel,
                    "shortfall_tonnes": point.shortfall_tonnes,
                    "designs": designs,
                    "new_simulations": simulations,
                    "seconds": round(perf_counter() - t0, 1),
                    "x": dict(zip((v.name for v in problem.variables), x, strict=True)),
                    "design": problem.describe(x),
                }
            )
            print(
                f"start {index} {name:<12} objective {evaluation.objective:.4f} "
                f"(wait {point.relative_wait:.3f}, travel {point.relative_travel:.3f}, "
                f"shortfall {point.shortfall_tonnes:.2f}); {designs} designs, "
                f"{simulations} new simulations, {perf_counter() - t0:.0f} s",
                flush=True,
            )

    held_out = {p.stem: load_scenario_files(p).load() for p in VALIDATION}
    xs = [tuple(r["x"].values()) for r in records]
    validation_base, validation = validate_designs(problem, held_out, xs, workers=args.workers)
    for record, point in zip(records, validation, strict=True):
        record["validation"] = {
            "relative_wait": point.relative_wait,
            "relative_travel": point.relative_travel,
            "shortfall_tonnes": point.shortfall_tonnes,
            "objective": point.objective(
                problem.objective.alpha, problem.objective.shortfall_price
            ),
        }

    print(f"\nBaseline design: objective {baseline_value:.4f}")
    print(
        f"{'formulation':<12} {'mean':>7} {'best':>7} {'worst':>7} {'designs':>8} {'val mean':>9}"
    )
    for name in FORMULATIONS:
        rows = [r for r in records if r["formulation"] == name]
        values = [r["objective"] for r in rows]
        val = [r["validation"]["objective"] for r in rows]
        print(
            f"{name:<12} {sum(values) / len(values):7.4f} {min(values):7.4f} {max(values):7.4f} "
            f"{sum(r['designs'] for r in rows) / len(rows):8.0f} {sum(val) / len(val):9.4f}"
        )
    if args.save:
        out = ROOT / "results/quebec/formulations"
        out.mkdir(parents=True, exist_ok=True)
        payload = {
            "problem": str(Path(args.problem).resolve().relative_to(ROOT)).replace("\\", "/"),
            "alpha": problem.objective.alpha,
            "shortfall_price": problem.objective.shortfall_price,
            "budget": args.budget,
            "solver": "coordinate",
            "starts": [
                dict(zip((v.name for v in problem.variables), s, strict=True)) for s in starts
            ],
            "baseline_objective": baseline_value,
            "validation_baseline": {
                "relative_wait": validation_base.relative_wait,
                "relative_travel": validation_base.relative_travel,
                "shortfall_tonnes": validation_base.shortfall_tonnes,
            },
            "runs": records,
        }
        (out / "comparison.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"Saved {out.relative_to(ROOT)}/comparison.json")


if __name__ == "__main__":
    main()
