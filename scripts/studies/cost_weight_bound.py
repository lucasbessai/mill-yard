"""Is the design on the cost-weight bound better than the optimizers' results, on held-out days too?

The landscape sweep (scripts/studies/landscape.py) found its lowest objective at zero
cost weight: the paper's layout with feature-scored weights (truck, mill, inventory,
cost) = (0.4, 0.6, 0, 0), stick-breaking coordinates (0.4, 1, 0). The optimizers
approach this bound (stick_mill = 1) but cannot land on it. This study, on the joint
Quebec problem (current fleet, four training days, alpha = 0.5, shortfall price 0.05):

1. scores the baseline, the saved alpha = 0.5 joint optimum, and designs on the bound,
   on the training days and on the three validation days;
2. starts coordinate search (150 designs) from the bound design, once on all nine
   variables and once on the weights only, to test whether it is a local minimum.

Deterministic apart from the timings.

    uv run python -u scripts/studies/cost_weight_bound.py --workers 11
"""

import argparse
import json
import subprocess
from pathlib import Path
from time import perf_counter

from mill_yard.config.loader import load_scenario_files
from mill_yard.config.optimization import load_optimization_config
from mill_yard.evaluations.runs import RunPool
from mill_yard.optimization.joint import RestrictedProblem
from mill_yard.optimization.pareto import relative_point, validate_designs
from mill_yard.optimization.problem import CachedProblem
from mill_yard.optimization.solve import SolverSettings, solve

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


def saved_optimum(problem, alpha=0.5):
    saved = json.loads(SAVED.read_text())
    solve_ = next(s for s in saved["solves"] if s["alpha"] == alpha)
    return tuple(solve_["x"][v.name] for v in problem.variables)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget", type=int, default=150, help="Designs per polish")
    parser.add_argument("--workers", type=int, default=4, help="Processes (0 = one per CPU)")
    parser.add_argument("--output-dir", type=Path, default=Path("runs/cost-weight-bound"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    problem = load_optimization_config(CONFIG).problem
    held_out = {p.stem: load_scenario_files(p).load() for p in VALIDATION}
    revision, dirty = git_revision()
    meta = {"git_revision": revision, "git_dirty": dirty}
    base = problem.baseline
    opt = saved_optimum(problem)
    bound = (*base[:6], 0.4, 1.0, 0.0)

    # 1. Score designs on training and held-out days.
    designs = {
        "baseline": base,
        "baseline layout, u=(0.4,1,0)": bound,
        "baseline layout, u=(0.3,1,0)": (*base[:6], 0.3, 1.0, 0.0),
        "joint optimum": opt,
        "joint optimum layout, u_M=1": (*opt[:6], opt[6], 1.0, 0.0),
        "joint optimum layout, u=(0.4,1,0)": (*opt[:6], 0.4, 1.0, 0.0),
        "deck_1 y=184 (layout sweep min)": (base[0], 184.0, *base[2:]),
    }
    xs = list(designs.values())
    with RunPool(args.workers) as pool:
        evaluations = CachedProblem(problem, pool=pool).evaluate_many(xs)
    _, validation = validate_designs(problem, held_out, xs, workers=args.workers)
    scored = {}
    for (name, x), e, v in zip(designs.items(), evaluations, validation, strict=True):
        p = relative_point(problem, x, e)
        scored[name] = {
            "x": list(x),
            "f": e.objective,
            "wait": p.relative_wait,
            "travel": p.relative_travel,
            "shortfall": p.shortfall_tonnes,
            "val_f": v.objective(problem.objective.alpha, problem.objective.shortfall_price),
            "val_wait": v.relative_wait,
            "val_travel": v.relative_travel,
            "val_shortfall": v.shortfall_tonnes,
        }
        print(
            f"{name:38s} f={e.objective:.4f} (wait {p.relative_wait:.3f}, travel "
            f"{p.relative_travel:.3f}, shortfall {p.shortfall_tonnes:.2f}); held out "
            f"{scored[name]['val_f']:.4f}",
            flush=True,
        )
    (args.output_dir / "bound_check.json").write_text(json.dumps(meta | scored, indent=1))

    # 2. Coordinate search from the bound design.
    polished = {}
    for name, free in (
        ("joint", problem.layout_indices + problem.policy_indices),
        ("policy", problem.policy_indices),
    ):
        restricted = RestrictedProblem(problem, free, bound)
        t0 = perf_counter()
        result = solve(
            restricted,
            SolverSettings(method="coordinate", budget=args.budget, workers=args.workers),
            log=lambda m, name=name: print(f"[{name}] {m}", flush=True),
        )
        x = restricted.full_design(result.best_x)
        with RunPool(args.workers) as pool:
            evaluation = CachedProblem(problem, pool=pool)(x)
        p = relative_point(problem, x, evaluation)
        _, (v,) = validate_designs(problem, held_out, [x], workers=args.workers)
        polished[name] = {
            "start": list(bound),
            "x": list(x),
            "design": problem.describe(x),
            "start_f": result.baseline.objective,
            "f": result.best.objective,
            "wait": p.relative_wait,
            "travel": p.relative_travel,
            "shortfall": p.shortfall_tonnes,
            "constraints": list(problem.constraints(x)),
            "evaluations": result.evaluations,
            "simulations": result.simulations,
            "termination": result.termination_reason,
            "seconds": perf_counter() - t0,
            "history": [{"n": h.evaluation, "best": h.best_objective} for h in result.history],
            "val_f": v.objective(problem.objective.alpha, problem.objective.shortfall_price),
            "val_wait": v.relative_wait,
            "val_travel": v.relative_travel,
            "val_shortfall": v.shortfall_tonnes,
        }
        print(
            f"[{name}] {result.baseline.objective:.4f} -> {result.best.objective:.4f} in "
            f"{result.evaluations} designs ({result.termination_reason}); held out "
            f"{polished[name]['val_f']:.4f}",
            flush=True,
        )
    (args.output_dir / "polish.json").write_text(json.dumps(meta | polished, indent=1))


if __name__ == "__main__":
    main()
