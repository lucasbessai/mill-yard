"""How do the solvers compare on the joint Quebec problem at the same budget?

The joint problem (current fleet, three decks and the feature-scored weights, four
training days, FIFO-relative objective at alpha = 0.5, shortfall price 0.05) is solved
from the baseline design with:

- cs: coordinate search on all nine variables;
- omads42, omads1, omads2: the OMADS 2612.1 poll step with three seeds;
- mads42: OMADS with a Latin hypercube search step;
- slsqp: SLSQP with forward differences (eps = 1% of each range);
- policy, layout: coordinate search on one subsystem, the other held at the baseline;
- policy_omads42, policy_omads1, policy_omads2: the OMADS poll step on the dispatch
  subsystem alone (the weights, at the baseline layout) with three seeds.

Every run has 150 unique designs. Each result is re-scored on the three validation
days, relative to FIFO on those days. Results are deterministic apart from the timings,
and do not depend on --workers. OMADS polls one design at a time, so the OMADS runs
can share a machine as separate processes with a few workers each:

    uv run --extra optimization python -u scripts/studies/solver_comparison.py \
        --runs cs policy layout slsqp --workers 11
    uv run --extra optimization python -u scripts/studies/solver_comparison.py --runs omads42 --workers 3
"""

import argparse
import json
import subprocess
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from mill_yard.config.loader import load_scenario_files
from mill_yard.config.optimization import load_optimization_config
from mill_yard.evaluations.runs import RunPool
from mill_yard.optimization.joint import RestrictedProblem
from mill_yard.optimization.pareto import relative_point, validate_designs
from mill_yard.optimization.problem import CachedProblem
from mill_yard.optimization.solve import OmadsSettings, SlsqpSettings, SolverSettings, solve

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml"
VALIDATION = [
    ROOT / f"configs/experiments/log_yard/3areas_quebec__{name}_840min.yaml"
    for name in (
        "081trucks_validation_day1",
        "078trucks_validation_day2",
        "075trucks_validation_day3",
    )
]
RUNS = (
    "cs",
    "omads42",
    "omads1",
    "omads2",
    "mads42",
    "slsqp",
    "policy",
    "layout",
    "policy_omads42",
    "policy_omads1",
    "policy_omads2",
)


def git_revision():
    revision = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True)
    dirty = subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT, check=False).returncode
    return revision.strip(), bool(dirty)


def settings_for(key, budget):
    """(formulation, free variable block, solver settings) for one named run."""
    cs = SolverSettings(method="coordinate", budget=budget)
    return {
        "cs": ("joint", "all", cs),
        "policy": ("policy only", "policy", cs),
        "layout": ("layout only", "layout", cs),
        "slsqp": (
            "joint",
            "all",
            SolverSettings(method="slsqp", budget=budget, slsqp=SlsqpSettings(maxiter=50)),
        ),
        "omads42": ("joint", "all", SolverSettings(method="omads", budget=budget, seed=42)),
        "omads1": ("joint", "all", SolverSettings(method="omads", budget=budget, seed=1)),
        "omads2": ("joint", "all", SolverSettings(method="omads", budget=budget, seed=2)),
        **{
            f"policy_omads{seed}": (
                "policy only",
                "policy",
                SolverSettings(method="omads", budget=budget, seed=seed),
            )
            for seed in (42, 1, 2)
        },
        "mads42": (
            "joint",
            "all",
            SolverSettings(
                method="omads", budget=budget, seed=42, omads=OmadsSettings(full_mads=True)
            ),
        ),
    }[key]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", nargs="+", choices=RUNS, default=list(RUNS))
    parser.add_argument("--budget", type=int, default=150, help="Unique designs per run")
    parser.add_argument("--workers", type=int, default=4, help="Processes (0 = one per CPU)")
    parser.add_argument("--output-dir", type=Path, default=Path("runs/solver-comparison"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    problem = load_optimization_config(CONFIG).problem
    blocks = {
        "all": problem.layout_indices + problem.policy_indices,
        "policy": problem.policy_indices,
        "layout": problem.layout_indices,
    }
    held_out = {p.stem: load_scenario_files(p).load() for p in VALIDATION}
    revision, dirty = git_revision()
    for key in args.runs:
        formulation, block, settings = settings_for(key, args.budget)
        settings = replace(settings, workers=args.workers)
        free = blocks[block]
        restricted = RestrictedProblem(problem, free, problem.baseline)
        t0 = perf_counter()
        result = solve(
            restricted, settings, log=lambda m, key=key: print(f"[{key}] {m}", flush=True)
        )
        seconds = perf_counter() - t0
        x = restricted.full_design(result.best_x)
        with RunPool(args.workers) as pool:
            evaluation = CachedProblem(problem, pool=pool)(x)
        point = relative_point(problem, x, evaluation)
        _, (val,) = validate_designs(problem, held_out, [x], workers=args.workers)
        record = {
            "key": key,
            "git_revision": revision,
            "git_dirty": dirty,
            "formulation": formulation,
            "settings": result.settings,
            "free": [problem.variables[i].name for i in free],
            "baseline_objective": result.baseline.objective,
            "objective": result.best.objective,
            "wait": point.relative_wait,
            "travel": point.relative_travel,
            "shortfall": point.shortfall_tonnes,
            "x": list(x),
            "design": problem.describe(x),
            "constraints": list(problem.constraints(x)),
            "evaluations": result.evaluations,
            "simulations": result.simulations,
            "iterations": result.iterations,
            "termination": result.termination_reason,
            "message": result.message,
            "seconds": seconds,
            "history": [
                {"n": h.evaluation, "f": h.objective, "v": h.violation, "best": h.best_objective}
                for h in result.history
            ],
            "validation": {
                "wait": val.relative_wait,
                "travel": val.relative_travel,
                "shortfall": val.shortfall_tonnes,
                "objective": val.objective(
                    problem.objective.alpha, problem.objective.shortfall_price
                ),
            },
        }
        print(
            f"[{key}] {formulation}: {result.baseline.objective:.4f} -> "
            f"{result.best.objective:.4f} in {result.evaluations} designs "
            f"({result.termination_reason}), validation "
            f"{record['validation']['objective']:.4f}, {seconds:.0f} s",
            flush=True,
        )
        (args.output_dir / f"{key}.json").write_text(json.dumps(record, indent=1))


if __name__ == "__main__":
    main()
