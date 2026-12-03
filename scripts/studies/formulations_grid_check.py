"""Compare joint, alternating, and nested formulations on a small grid-searchable case.

The case is the Quebec log yard's four-hour reference morning with four
variables: the coordinates of the shortwood deck (deck_3) and two stick-breaking
coordinates of the truck, mill, and cost weights (inventory and bay release fixed
at zero). A full grid gives a reference optimum. Every formulation minimizes the
same relative objective and shares one outcome store, so designs evaluated by one
are free for the others; simulation counts report only new runs.

The grid is a reference, not the true optimum: a coarse grid can be beaten.
Differences between formulations are findings, not errors: the objective is
piecewise constant in the weights, so local searches can stop at different points.

    uv run python scripts/studies/formulations_grid_check.py --points 6 --workers 8
"""

import argparse
from itertools import product
from pathlib import Path
from time import perf_counter

from mill_yard.config.loader import (
    load_initial_conditions,
    load_scenario_files,
    load_truck_schedule,
    load_yard_design,
)
from mill_yard.config.policy import load_feature_policy_parameters
from mill_yard.evaluations.runs import RunPool
from mill_yard.optimization.joint import JointProblem, NestedProblem, alternate
from mill_yard.optimization.layout import LayoutProblem, MovableAsset
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.problem import CachedProblem, OutcomeStore, with_relative_objective
from mill_yard.optimization.solve import SolverSettings, require_method, solve
from mill_yard.optimization.weight_space import FeatureWeightSpace

ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT = (
    ROOT / "configs/experiments/log_yard/3areas_quebec__022trucks_reference_morning_240min.yaml"
)
PROFILE = ROOT / "configs/policies/feature_scored__v4_4weights_log_yard.yaml"


def build_problem(workers):
    files = load_scenario_files(EXPERIMENT)
    scenario = files.load()
    layout = LayoutProblem(
        load_yard_design(files.yard),
        load_truck_schedule(files.truck_schedule),
        load_initial_conditions(files.initial_conditions),
        (MovableAsset("pile", "deck_3", (-150, 10), (160, 280)),),
        min_spacing=30,
        horizon=scenario.horizon,
    )
    space = FeatureWeightSpace(("truck", "mill", "cost"), {"inventory": 0.0, "bay_release": 0.0})
    policy = PolicyParameterProblem(
        {"morning": scenario}, "feature-scored", load_feature_policy_parameters(PROFILE), space
    )
    joint = JointProblem(layout, policy)
    return with_relative_objective(joint, alpha=0.5, shortfall_price=0.05, workers=workers)


def grid(problem, points, store, workers):
    axes = [
        [v.lower + (v.upper - v.lower) * i / (points - 1) for i in range(points)]
        for v in problem.variables
    ]
    designs = list(product(*axes))
    with RunPool(workers) as pool:
        cached = CachedProblem(problem, pool=pool, outcomes=store)
        cached.evaluate_many(designs)
    return cached


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--points", type=int, default=6, help="Grid points per variable")
    parser.add_argument("--budget", type=int, default=60, help="Joint solver budget")
    parser.add_argument("--block-budget", type=int, default=20, help="Budget per block solve")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    problem = build_problem(args.workers)
    store = OutcomeStore()
    rows = []

    start = perf_counter()
    reference = grid(problem, args.points, store, args.workers)
    rows.append(
        (
            f"grid {args.points}^{len(problem.variables)}",
            reference.best,
            reference.best_x,
            reference.evaluations,
            reference.simulations,
            perf_counter() - start,
        )
    )

    methods = ["coordinate"]
    try:
        require_method("omads")
        methods.append("omads")
    except ImportError:
        print("OMADS is not installed; skipping the OMADS joint solve.")
    for method in methods:
        start = perf_counter()
        settings = SolverSettings(method=method, budget=args.budget, workers=args.workers)
        result = solve(problem, settings, outcomes=store)
        rows.append(
            (
                f"joint ({method})",
                result.best,
                result.best_x,
                result.evaluations,
                result.simulations,
                perf_counter() - start,
            )
        )

    block = SolverSettings(method="coordinate", budget=args.block_budget, workers=args.workers)
    start = perf_counter()
    alternated = alternate(
        problem,
        [problem.layout_indices, problem.policy_indices],
        block,
        max_cycles=4,
        outcomes=store,
    )
    rows.append(
        (
            f"alternating ({len(alternated.cycles)} cycles, {alternated.termination_reason})",
            alternated.evaluation,
            alternated.x,
            alternated.evaluations,
            alternated.simulations,
            perf_counter() - start,
        )
    )

    start = perf_counter()
    inner = SolverSettings(method="coordinate", budget=args.block_budget, workers=1)
    nested = NestedProblem(problem, problem.layout_indices, inner, outcomes=store)
    outer = solve(nested, SolverSettings(method="coordinate", budget=args.block_budget))
    full_x, _ = nested.inner_result(outer.best_x)
    rows.append(
        (
            "nested (layout outer; designs = outer only)",
            outer.best,
            full_x,
            outer.evaluations,
            outer.simulations,
            perf_counter() - start,
        )
    )

    best = reference.best.objective
    print(
        f"{'formulation':<46} {'objective':>9} {'gap':>8} {'designs':>8} {'new sims':>8} {'s':>6}"
    )
    for name, evaluation, x, designs, simulations, seconds in rows:
        gap = evaluation.objective - best
        print(
            f"{name:<46} {evaluation.objective:9.4f} {gap:+8.4f} {designs:8d} "
            f"{simulations:8d} {seconds:6.1f}"
        )
        print(f"    {problem.describe(x)}")


if __name__ == "__main__":
    main()
