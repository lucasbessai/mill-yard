"""What does the joint objective look like, coarsely through the baseline and finely at the optimum?

The joint Quebec problem (three decks and the feature-scored weights, four training
days, FIFO-relative objective at alpha = 0.5, shortfall price 0.05) is sampled
without an optimizer:

- coarse 1-D slices through the baseline design: each of the four weights over [0, 1]
  (the other weights rescaled in their baseline proportions, at the baseline layout),
  and each deck coordinate over its bounds (at the baseline weights);
- coarse 2-D grids: truck and mill weights (inventory weight 0, cost weight the rest),
  and deck_1's position;
- fine 1-D slices through the alpha = 0.5 optimum of the current fleet's Pareto sweep:
  two stick-breaking coordinates over +-0.02 and two deck coordinates over +-10 m, plus
  one stick coordinate over +-0.001;
- the spacing constraint values at the baseline and at that optimum (no simulation).

Unlike scripts/sweep_landscape.py, the layout slices keep the feature-scored policy at
its baseline weights (the joint problem's subsystems), not FIFO. Deterministic.

    uv run python -u scripts/studies/landscape.py --workers 11
"""

import argparse
import json
import subprocess
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from mill_yard.config.optimization import load_optimization_config
from mill_yard.evaluations.runs import RunPool
from mill_yard.optimization.pareto import relative_point
from mill_yard.optimization.problem import CachedProblem

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml"
SAVED = ROOT / "results/quebec/fleet_pareto/heavy2+light1/pareto.json"
WEIGHTS = ("truck", "mill", "inventory", "cost")


def git_revision():
    revision = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True)
    dirty = subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT, check=False).returncode
    return revision.strip(), bool(dirty)


def saved_optimum(problem, alpha=0.5):
    saved = json.loads(SAVED.read_text())
    solve = next(s for s in saved["solves"] if s["alpha"] == alpha)
    return tuple(solve["x"][v.name] for v in problem.variables)


def point_row(problem, x, evaluation):
    """The objective and, for simulated designs, relative outcomes and raw totals per day."""
    row = {"x": list(x), "objective": evaluation.objective, "feasible": evaluation.feasible}
    if evaluation.feasible and evaluation.details.get("simulated"):
        p = relative_point(problem, x, evaluation)
        row |= {
            "wait": p.relative_wait,
            "travel": p.relative_travel,
            "shortfall": p.shortfall_tonnes,
            "unfinished": p.unfinished_trucks,
            "days": {
                day: {
                    "objective": v["objective"],
                    "wait_min": v["truck_wait_minutes"],
                    "travel_m": v["travel_metres"],
                    "shortfall_t": v["shortfall_tonnes"],
                }
                for day, v in evaluation.details["scenarios"].items()
            },
        }
    return row


def evaluate_points(problem, xs, workers):
    with RunPool(workers) as pool:
        evaluations = CachedProblem(problem, pool=pool).evaluate_many(xs)
    return [point_row(problem, x, e) for x, e in zip(xs, evaluations, strict=True)]


def linspace(lo, hi, n):
    return [lo + (hi - lo) * i / (n - 1) for i in range(n)]


def policy_design(problem, base, selected):
    """Baseline layout; selected weights set, the others rescaled in baseline proportions."""
    reference = {name: getattr(problem.policy.parameters.weights, name) for name in WEIGHTS}
    remaining = 1.0 - sum(selected.values())
    if remaining < -1e-12 or any(v < 0 or v > 1 for v in selected.values()):
        return None
    remaining = max(0.0, remaining)
    others = {n: reference[n] for n in WEIGHTS if n not in selected}
    total = sum(others.values())
    if total == 0 and remaining > 1e-12:
        return None
    weights = selected | {n: (v / total) * remaining if total else 0.0 for n, v in others.items()}
    full = replace(problem.policy.parameters.weights, **weights)
    layout_n = len(problem.layout_indices)
    return tuple(base[:layout_n]) + problem.policy.space.to_unit_coordinates(full)


def coarse(problem, n1, n2, workers, log):
    base = problem.baseline
    names = [v.name for v in problem.variables]
    out = {"variables": names, "baseline": list(base), "policy_1d": {}, "layout_1d": {}}
    for weight in WEIGHTS:
        values = linspace(0.0, 1.0, n1)
        keep = [(v, x) for v in values if (x := policy_design(problem, base, {weight: v}))]
        rows = evaluate_points(problem, [x for _, x in keep], workers)
        out["policy_1d"][weight] = [{"value": v, **r} for (v, _), r in zip(keep, rows, strict=True)]
        log(f"policy {weight}: {len(rows)} points")
    for index in problem.layout_indices:
        v = problem.variables[index]
        values = linspace(v.lower, v.upper, n1)
        xs = [tuple(val if i == index else b for i, b in enumerate(base)) for val in values]
        rows = evaluate_points(problem, xs, workers)
        out["layout_1d"][v.name] = [
            {"value": val, **r} for val, r in zip(values, rows, strict=True)
        ]
        log(f"layout {v.name}: {len(rows)} points")
    grid, xs = [], []
    for t in linspace(0.0, 1.0, n2):
        for m in linspace(0.0, 1.0, n2):
            x = policy_design(problem, base, {"truck": t, "mill": m, "inventory": 0.0})
            grid.append((t, m, x is not None))
            if x is not None:
                xs.append(x)
    rows = iter(evaluate_points(problem, xs, workers))
    out["policy_2d"] = [
        {"truck": t, "mill": m, **(next(rows) if ok else {"feasible": False})} for t, m, ok in grid
    ]
    log("policy 2-D done")
    i_x, i_y = names.index("pile.deck_1.x"), names.index("pile.deck_1.y")
    vx, vy = problem.variables[i_x], problem.variables[i_y]
    grid = []
    for gx in linspace(vx.lower, vx.upper, n2):
        for gy in linspace(vy.lower, vy.upper, n2):
            x = list(base)
            x[i_x], x[i_y] = gx, gy
            grid.append((gx, gy, tuple(x)))
    rows = evaluate_points(problem, [x for *_, x in grid], workers)
    out["layout_2d"] = [
        {"deck_1_x": gx, "deck_1_y": gy, **r} for (gx, gy, _), r in zip(grid, rows, strict=True)
    ]
    log("layout 2-D done")
    return out


def fine(problem, points, workers, log):
    x0 = saved_optimum(problem)
    names = [v.name for v in problem.variables]
    out = {"variables": names, "optimum": list(x0), "slices": {}}
    for name, half, n in (
        ("stick_mill", 0.02, points),
        ("stick_truck", 0.02, points),
        ("pile.deck_1.y", 10.0, points),
        ("pile.deck_3.x", 10.0, points),
        ("stick_mill", 0.001, 101),
    ):
        i = names.index(name)
        v = problem.variables[i]
        values = linspace(max(v.lower, x0[i] - half), min(v.upper, x0[i] + half), n)
        xs = [tuple(val if j == i else b for j, b in enumerate(x0)) for val in values]
        rows = evaluate_points(problem, xs, workers)
        key = f"{name}+-{half:g}"
        out["slices"][key] = [{"value": val, **r} for val, r in zip(values, rows, strict=True)]
        distinct = len({round(r["objective"], 12) for r in rows if r["feasible"]})
        log(f"{key}: {n} points, {distinct} distinct values")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--points-1d", type=int, default=41)
    parser.add_argument("--points-2d", type=int, default=21)
    parser.add_argument("--points-fine", type=int, default=161)
    parser.add_argument("--workers", type=int, default=4, help="Processes (0 = one per CPU)")
    parser.add_argument("--output-dir", type=Path, default=Path("runs/landscape"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    t0 = perf_counter()

    def log(message):
        print(f"{message} ({perf_counter() - t0:.0f} s)", flush=True)

    problem = load_optimization_config(CONFIG).problem
    revision, dirty = git_revision()
    meta = {"git_revision": revision, "git_dirty": dirty, "problem": str(CONFIG.relative_to(ROOT))}

    x0 = saved_optimum(problem)
    constraints = {
        **meta,
        "pairs": [f"{a}|{b}" for a, b in problem.layout._pairs],
        "min_spacing": problem.layout.min_spacing,
        "baseline_g": list(problem.constraints(problem.baseline)),
        "optimum": list(x0),
        "g": list(problem.constraints(x0)),
    }
    (args.output_dir / "constraints.json").write_text(json.dumps(constraints, indent=1))

    sweeps = coarse(problem, args.points_1d, args.points_2d, args.workers, log)
    sweeps |= {**meta, "seconds": perf_counter() - t0}
    (args.output_dir / "sweeps.json").write_text(json.dumps(sweeps, indent=1))
    slices = fine(problem, args.points_fine, args.workers, log) | meta
    (args.output_dir / "fine.json").write_text(json.dumps(slices, indent=1))
    log(f"wrote {args.output_dir}")


if __name__ == "__main__":
    main()
