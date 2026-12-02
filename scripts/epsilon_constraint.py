"""Check the weighted-sum Pareto front with the epsilon-constraint method.

A weighted sum ``alpha * W + (1 - alpha) * D`` only reaches the convex hull of
the wait-travel front (L12 notebooks). This script re-runs the alpha sweep for
one fleet of a fleet study, then minimizes relative wait (plus priced shortfall)
subject to relative travel <= epsilon for a grid of epsilons:

1. the alpha sweep, exactly as in docs/results/quebec_fleet_sweeps (it is
   deterministic, so its optima must match the saved ones);
2. an epsilon sweep with the same solver (coordinate search, which ranks
   designs by constraint violation first), from a copy of the alpha sweep's store;
3. an epsilon sweep with OMADS (poll step), with the travel cap as a progressive
   barrier, from another copy of the same store.

Both epsilon sweeps warm-start each cap from the best stored design within it,
so they can only improve on what the alpha sweep found. All optima are then
re-scored on the held-out validation days.

    uv run python -u scripts/epsilon_constraint.py --workers 8 --save
"""

import argparse
import csv
import json
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from mill_yard.config.fleet import load_fleet_study
from mill_yard.config.loader import load_scenario_files
from mill_yard.optimization.fleet import scenario_with_fleet
from mill_yard.optimization.pareto import (
    epsilon_sweep,
    held_out_baselines,
    non_dominated,
    pareto_sweep,
    validate_designs,
)

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "configs/optimization/fleet/3areas_quebec__training4days__mixed_fleets.yaml"
SAVED = ROOT / "docs/results/quebec_fleet_sweeps"
OUT = ROOT / "docs/results/epsilon_constraint"
VALIDATION = [
    ROOT / f"configs/experiments/log_yard/3areas_quebec__{name}_840min.yaml"
    for name in (
        "081trucks_validation_day1",
        "078trucks_validation_day2",
        "075trucks_validation_day3",
    )
]
ALPHAS = (1.0, 0.75, 0.5, 0.25, 0.1)
ZOOM = ((0.91, 1.0), (0.365, 0.415))  # Travel and wait around the knee.
EPSILONS = (0.90, 0.92, 0.93, 0.94, 0.95, 0.96, 0.98, 1.00, 1.10, 1.30)


def point_dict(point):
    return {
        "relative_wait": point.relative_wait,
        "relative_travel": point.relative_travel,
        "shortfall_tonnes": point.shortfall_tonnes,
        "unfinished_trucks": point.unfinished_trucks,
    }


def check_reproduction(fleet, sweep, names):
    """Compare the alpha optima with the saved fleet sweep (same code path)."""
    path = SAVED / fleet / "pareto.json"
    if not path.exists():
        return None
    saved = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for solve, old in zip(sweep.solves, saved["solves"], strict=True):
        old_x = tuple(old["x"][n] for n in names)
        rows.append(
            {
                "alpha": solve.alpha,
                "same_design": all(
                    abs(a - b) <= 1e-9 for a, b in zip(solve.point.x, old_x, strict=True)
                ),
                "wait": solve.point.relative_wait,
                "saved_wait": old["relative_wait"],
                "travel": solve.point.relative_travel,
                "saved_travel": old["relative_travel"],
            }
        )
    return rows


def best_within(points, cap, price):
    """The stored design with the least wait (plus priced shortfall) within a travel cap."""
    within = [p for p in points if p.relative_travel <= cap]
    return min(within, key=lambda p: p.objective(1.0, price)) if within else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fleet", default="heavy2+light1")
    parser.add_argument("--budget", type=int, default=120, help="Designs per alpha or epsilon")
    parser.add_argument("--epsilons", nargs="+", type=float, default=list(EPSILONS))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--save", action="store_true", help=f"Write {OUT.relative_to(ROOT)}/")
    args = parser.parse_args()

    study = load_fleet_study(STUDY).study
    fleet = next(f for f in study.fleets if f.label == args.fleet)
    problem = study.inner(fleet)
    names = [v.name for v in problem.variables]
    price = problem.objective.shortfall_price
    base = replace(study.settings, budget=args.budget, workers=args.workers)
    coordinate = replace(base, method="coordinate")
    omads = replace(base, method="omads")

    t0 = perf_counter()
    sweep = pareto_sweep(problem, ALPHAS, coordinate, log=print)
    print(f"alpha sweep: {sweep.simulations} simulations, {perf_counter() - t0:.0f} s", flush=True)
    reproduction = check_reproduction(args.fleet, sweep, names)
    if reproduction:
        same = sum(r["same_design"] for r in reproduction)
        print(f"Reproduces the saved alpha optima: {same} of {len(reproduction)}", flush=True)

    runs = {}
    for label, settings in (("coordinate", coordinate), ("omads", omads)):
        t0 = perf_counter()
        print(f"\nepsilon sweep ({label})", flush=True)
        runs[label] = epsilon_sweep(
            problem, args.epsilons, settings, store=sweep.store.copy(), log=print
        )
        print(
            f"{label}: {runs[label].simulations} simulations, {perf_counter() - t0:.0f} s",
            flush=True,
        )

    held_out = {p.stem: load_scenario_files(p).load() for p in VALIDATION}
    days = {k: scenario_with_fleet(v, study.catalogue, fleet) for k, v in held_out.items()}
    baselines = held_out_baselines(study.problem, held_out, workers=args.workers)
    designs = [s.point.x for s in sweep.solves]
    for result in runs.values():
        designs += [s.point.x for s in result.solves]
    validation_base, validated = validate_designs(
        problem, days, designs, workers=args.workers, baselines=baselines
    )
    validation = dict(zip(designs, validated, strict=True))

    # Fronts: the alpha sweep's designs, and every design any sweep simulated.
    alpha_points = sweep.points
    all_points = {p.x: p for p in alpha_points}
    for result in runs.values():
        all_points.update({p.x: p for p in result.points})
    all_points = tuple(all_points.values())
    alpha_front, full_front = non_dominated(alpha_points), non_dominated(all_points)

    print(
        f"\n{'eps':>5} | {'alpha-sweep best':>22} | {'coordinate eps':>22} | {'OMADS PB eps':>22}"
    )
    table = []
    for index, eps in enumerate(args.epsilons):
        before = best_within(alpha_points, eps, price)
        row = {"epsilon": eps, "alpha_sweep": None if before is None else point_dict(before)}
        cells = [
            "none"
            if before is None
            else f"{before.relative_wait:.4f} @ {before.relative_travel:.4f}"
        ]
        for label, result in runs.items():
            solve = result.solves[index]
            row[label] = {
                **point_dict(solve.point),
                "feasible": solve.feasible,
                "evaluations": solve.result.evaluations,
                "new_simulations": solve.result.simulations,
                "reused_designs": solve.result.reused,
                "termination_reason": solve.result.termination_reason,
                "x": dict(zip(names, solve.point.x, strict=True)),
                "validation": point_dict(validation[solve.point.x]),
            }
            mark = "" if solve.feasible else " (cap not met)"
            cells.append(
                f"{solve.point.relative_wait:.4f} @ {solve.point.relative_travel:.4f}{mark}"
            )
        table.append(row)
        print(f"{eps:5.2f} | " + " | ".join(f"{c:>22}" for c in cells))
    print(
        f"\nZero-shortfall front: {sum(p.shortfall_tonnes == 0 for p in alpha_front)} points "
        f"from the alpha sweep, {sum(p.shortfall_tonnes == 0 for p in full_front)} with the "
        "epsilon sweeps"
    )

    if args.save:
        OUT.mkdir(parents=True, exist_ok=True)
        payload = {
            "fleet": args.fleet,
            "study": str(STUDY.relative_to(ROOT)).replace("\\", "/"),
            "alphas": list(ALPHAS),
            "epsilons": list(args.epsilons),
            "budget_per_solve": args.budget,
            "shortfall_price": price,
            "reproduces_saved_alpha_sweep": reproduction,
            "alpha_solves": [
                {
                    "alpha": s.alpha,
                    **point_dict(s.point),
                    "x": dict(zip(names, s.point.x, strict=True)),
                    "validation": point_dict(validation[s.point.x]),
                }
                for s in sweep.solves
            ],
            "epsilon_solves": table,
            "validation_baseline": point_dict(validation_base),
            "simulations": {
                "alpha_sweep": sweep.simulations,
                **{label: r.simulations for label, r in runs.items()},
            },
        }
        (OUT / "comparison.json").write_text(json.dumps(payload, indent=2) + "\n", "utf-8")
        alpha_set, front_set = {p.x for p in alpha_front}, {p.x for p in full_front}
        sources = {p.x: "alpha" for p in alpha_points}
        for label, result in runs.items():
            for p in result.points:
                sources.setdefault(p.x, label)
        with (OUT / "designs.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    *names,
                    "relative_wait",
                    "relative_travel",
                    "shortfall_tonnes",
                    "found_by",
                    "alpha_front",
                    "front",
                ]
            )
            for p in sorted(all_points, key=lambda p: (p.relative_travel, p.relative_wait)):
                writer.writerow(
                    [
                        *p.x,
                        p.relative_wait,
                        p.relative_travel,
                        p.shortfall_tonnes,
                        sources[p.x],
                        p.x in alpha_set,
                        p.x in front_set,
                    ]
                )
        from mill_yard.optimization.plots import plot_epsilon_check

        figure = plot_epsilon_check(
            alpha_points,
            alpha_front,
            full_front,
            {"alpha": [s.point for s in sweep.solves]}
            | {label: [s.point for s in r.solves] for label, r in runs.items()},
            args.epsilons,
            OUT / "epsilon_check.png",
            zoom=ZOOM,
        )
        print(f"Saved {OUT.relative_to(ROOT)}/ ({figure.name})")


if __name__ == "__main__":
    main()
