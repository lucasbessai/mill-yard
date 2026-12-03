"""Check the weighted-sum Pareto front with the epsilon-constraint method, per fleet.

A weighted sum ``alpha * W + (1 - alpha) * D`` only reaches the convex hull of
the wait-travel front (L12 notebooks). For each fleet of a fleet study, this
script re-runs the alpha sweep, then minimizes relative wait (plus priced
shortfall) subject to relative travel <= epsilon for a grid of epsilons:

1. the alpha sweep, exactly as in results/quebec/fleet_pareto (it is
   deterministic, so its optima must match the saved ones);
2. an epsilon sweep with the same solver (coordinate search, which ranks
   designs by constraint violation first), from a copy of the alpha sweep's store;
3. an epsilon sweep with OMADS (poll step), with the travel cap as a progressive
   barrier, from another copy of the same store.

Both epsilon sweeps warm-start each cap from the best stored design within it,
so they can only improve on what the alpha sweep found. All optima are then
re-scored on the held-out validation days.

Fleets travel at different scales, so by default the caps are multiples of each
fleet's knee: the least travel of the alpha sweep's designs without shortfall
whose wait is within 1.5 times the least wait.
``--epsilons`` gives absolute caps instead (the first check, on heavy2+light1,
used 0.90-1.30). Results go to results/quebec/epsilon_constraint/<fleet>/;
``--summary`` redraws every saved fleet's figure, the comparison figure, and
summary.csv without simulating.

    uv run python -u scripts/studies/epsilon_constraint.py --fleets heavy3 heavy4 --workers 8 --save
    uv run python scripts/studies/epsilon_constraint.py --summary
"""

import argparse
import csv
import itertools
import json
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from mill_yard.optimization.pareto import DesignPoint, non_dominated

ROOT = Path(__file__).resolve().parents[2]
STUDY = ROOT / "configs/optimization/fleet/3areas_quebec__training4days__mixed_fleets.yaml"
SAVED = ROOT / "results/quebec/fleet_pareto"
OUT = ROOT / "results/quebec/epsilon_constraint"
VALIDATION = [
    ROOT / f"configs/experiments/log_yard/3areas_quebec__{name}_840min.yaml"
    for name in (
        "081trucks_validation_day1",
        "078trucks_validation_day2",
        "075trucks_validation_day3",
    )
]
FLEETS = ("heavy2+light1", "heavy3", "heavy4", "heavy2+light2", "heavy3+light1", "heavy3+light2")
ALPHAS = (1.0, 0.75, 0.5, 0.25, 0.1)
# Caps as multiples of the knee (see knee_travel).
# They match the first check's absolute grid (0.90-1.30 around a knee at 0.924).
SCALES = (0.975, 0.995, 1.005, 1.015, 1.03, 1.04, 1.06, 1.08, 1.2, 1.4)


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
    """The design with the least wait (plus priced shortfall) within a travel cap."""
    within = [p for p in points if p.relative_travel <= cap]
    return min(within, key=lambda p: p.objective(1.0, price)) if within else None


KNEE_WAIT = 1.5  # A knee design waits at most this multiple of the least wait.


def knee_travel(points):
    """Where travel stops buying wait: the least travel without shortfall at a useful wait.

    Designs that barely move the loaders have little travel but many times the
    least wait; ``KNEE_WAIT`` keeps them out of the knee.
    """
    clean = [p for p in points if p.shortfall_tonnes == 0]
    least = min(p.relative_wait for p in clean)
    return min(p.relative_travel for p in clean if p.relative_wait <= KNEE_WAIT * least)


def run_fleet(study, fleet, args, baselines, held_out):
    """Alpha sweep, both epsilon sweeps, and validation for one fleet; saves its folder."""
    from mill_yard.optimization.fleet import scenario_with_fleet
    from mill_yard.optimization.pareto import epsilon_sweep, pareto_sweep, validate_designs

    problem = study.inner(fleet)
    names = [v.name for v in problem.variables]
    price = problem.objective.shortfall_price
    base = replace(study.settings, budget=args.budget, workers=args.workers)
    coordinate = replace(base, method="coordinate")
    omads = replace(base, method="omads")

    t0 = perf_counter()
    print(f"\n=== {fleet.label} ===", flush=True)
    sweep = pareto_sweep(problem, ALPHAS, coordinate, log=print)
    print(f"alpha sweep: {sweep.simulations} simulations, {perf_counter() - t0:.0f} s", flush=True)
    reproduction = check_reproduction(fleet.label, sweep, names)
    if reproduction:
        same = sum(r["same_design"] for r in reproduction)
        print(f"Reproduces the saved alpha optima: {same} of {len(reproduction)}", flush=True)
    knee = knee_travel(sweep.points)
    if args.epsilons:
        epsilons, scales = tuple(args.epsilons), None
    else:
        epsilons, scales = tuple(round(knee * s, 3) for s in SCALES), SCALES
    print(f"knee travel {knee:.4f}; caps {', '.join(f'{e:g}' for e in epsilons)}", flush=True)

    runs = {}
    for label, settings in (("coordinate", coordinate), ("omads", omads)):
        t0 = perf_counter()
        print(f"epsilon sweep ({label})", flush=True)
        runs[label] = epsilon_sweep(
            problem, epsilons, settings, store=sweep.store.copy(), log=print
        )
        print(
            f"{label}: {runs[label].simulations} simulations, {perf_counter() - t0:.0f} s",
            flush=True,
        )

    days = {k: scenario_with_fleet(v, study.catalogue, fleet) for k, v in held_out.items()}
    designs = [s.point.x for s in sweep.solves]
    for result in runs.values():
        designs += [s.point.x for s in result.solves]
    validation_base, validated = validate_designs(
        problem, days, designs, workers=args.workers, baselines=baselines
    )
    validation = dict(zip(designs, validated, strict=True))

    alpha_points = sweep.points
    all_points = {p.x: p for p in alpha_points}
    for result in runs.values():
        all_points.update({p.x: p for p in result.points})
    all_points = tuple(all_points.values())
    alpha_front, full_front = non_dominated(alpha_points), non_dominated(all_points)

    table = []
    for index, eps in enumerate(epsilons):
        before = best_within(alpha_points, eps, price)
        row = {"epsilon": eps, "alpha_sweep": None if before is None else point_dict(before)}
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
        table.append(row)
    print_table(epsilons, table)

    if not args.save:
        return
    out = OUT / fleet.label
    out.mkdir(parents=True, exist_ok=True)
    payload = {
        "fleet": fleet.label,
        "study": str(STUDY.relative_to(ROOT)).replace("\\", "/"),
        "alphas": list(ALPHAS),
        "knee_travel": knee,
        "epsilon_scales": None if scales is None else list(scales),
        "epsilons": list(epsilons),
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
    (out / "comparison.json").write_text(json.dumps(payload, indent=2) + "\n", "utf-8")
    alpha_set, front_set = {p.x for p in alpha_front}, {p.x for p in full_front}
    sources = {p.x: "alpha" for p in alpha_points}
    for label, result in runs.items():
        for p in result.points:
            sources.setdefault(p.x, label)
    with (out / "designs.csv").open("w", encoding="utf-8", newline="") as stream:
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
    print(f"Saved {out.relative_to(ROOT)}", flush=True)


def print_table(epsilons, table):
    print(f"{'eps':>6} | {'alpha-sweep best':>22} | {'coordinate eps':>22} | {'OMADS PB eps':>22}")
    for eps, row in zip(epsilons, table, strict=True):
        before = row["alpha_sweep"]
        cells = [
            "none"
            if before is None
            else f"{before['relative_wait']:.4f} @ {before['relative_travel']:.4f}"
        ]
        for label in ("coordinate", "omads"):
            p = row[label]
            mark = "" if p["feasible"] else " (cap not met)"
            cells.append(f"{p['relative_wait']:.4f} @ {p['relative_travel']:.4f}{mark}")
        print(f"{eps:6.3f} | " + " | ".join(f"{c:>22}" for c in cells), flush=True)


# --- Summary from the saved folders -------------------------------------------------


def load_saved(folder):
    """Rebuild a fleet's points, fronts, optima, and caps from its saved files."""
    data = json.loads((folder / "comparison.json").read_text(encoding="utf-8"))
    with (folder / "designs.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    names = list(rows[0])[: list(rows[0]).index("relative_wait")]

    def point(values, x):
        return DesignPoint(
            tuple(float(v) for v in x),
            float(values["relative_wait"]),
            float(values["relative_travel"]),
            float(values["shortfall_tonnes"]),
            float(values.get("unfinished_trucks", 0.0)),
        )

    points = [point(r, [r[n] for n in names]) for r in rows]
    alpha_points = [p for p, r in zip(points, rows, strict=True) if r["found_by"] == "alpha"]
    optima = {"alpha": [point(s, s["x"].values()) for s in data["alpha_solves"]]}
    for label in ("coordinate", "omads"):
        optima[label] = [point(r[label], r[label]["x"].values()) for r in data["epsilon_solves"]]
    check = (
        alpha_points,
        non_dominated(alpha_points),
        non_dominated(points),
        optima,
        data["epsilons"],
    )
    return data, points, check


def hull_gaps(front):
    """Each 2-D front point's wait above the lower convex hull (0: supported).

    ``front`` holds (travel, wait) pairs that no other pair dominates.
    """
    pairs = sorted(set(front))
    hull = []
    for p in pairs:  # Lower hull, Andrew's monotone chain.
        while len(hull) >= 2:
            (x1, y1), (x2, y2) = hull[-2], hull[-1]
            if (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1) <= 0:
                hull.pop()
            else:
                break
        hull.append(p)
    gaps = {}
    for x, y in pairs:
        for (x1, y1), (x2, y2) in itertools.pairwise(hull):
            if x1 <= x <= x2:
                chord = y1 + (y2 - y1) * (x - x1) / (x2 - x1) if x2 > x1 else min(y1, y2)
                gaps[(x, y)] = max(0.0, y - chord)
                break
        else:
            gaps[(x, y)] = 0.0
    return gaps


def summarize(folder):
    """One summary row for a saved fleet (training and validation, relative to FIFO)."""
    data, points, check = load_saved(folder)
    clean = [p for p in points if p.shortfall_tonnes == 0]
    pairs = [(p.relative_travel, p.relative_wait) for p in clean]
    front = [p for p in pairs if not any(q[0] <= p[0] and q[1] <= p[1] and q != p for q in pairs)]
    gaps = hull_gaps(front)
    least_wait = min(w for _, w in front)
    knee = data.get("knee_travel") or knee_travel(check[0])
    # Near the knee: within 1% below it in travel and 50% above the least wait.
    near = {k: g for k, g in gaps.items() if k[0] >= 0.99 * knee and k[1] <= 1.5 * least_wait}
    alpha_mid = [s for s in data["alpha_solves"] if s["alpha"] < 1]
    # How much less wait any design found at no more travel than each alpha optimum.
    over_alpha = [
        s["relative_wait"] - min(w for t, w in pairs if t <= s["relative_travel"] + 1e-12)
        for s in alpha_mid
        if s["shortfall_tonnes"] == 0
    ]
    eps_best = [
        r[label]
        for r in data["epsilon_solves"]
        for label in ("coordinate", "omads")
        if r[label]["shortfall_tonnes"] == 0 and r[label]["feasible"]
    ]
    gains = []
    for r in data["epsilon_solves"]:
        before = r["alpha_sweep"]
        # Below the knee the alpha sweep has nothing comparable, so the gain is meaningless.
        if r["epsilon"] < knee or before is None or before["shortfall_tonnes"] > 0:
            continue
        after = min(r[label]["relative_wait"] for label in ("coordinate", "omads"))
        gains.append(before["relative_wait"] - after)
    below = [
        r[label]
        for r in data["epsilon_solves"]
        for label in ("coordinate", "omads")
        if r["epsilon"] < knee and r[label]["feasible"] and r[label]["shortfall_tonnes"] == 0
    ]
    knee_designs = alpha_mid + [p for p in eps_best if p["relative_wait"] <= 1.15 * least_wait]

    def span(values):
        return f"{min(values):.3f}-{max(values):.3f}"

    return {
        "fleet": data["fleet"],
        "reproduced": sum(r["same_design"] for r in data["reproduces_saved_alpha_sweep"] or []),
        "knee_travel": round(knee, 4),
        "least_wait": round(least_wait, 4),
        "wait_below_knee": None if not below else round(min(p["relative_wait"] for p in below), 3),
        "travel_below_knee": None
        if not below
        else round(min(p["relative_travel"] for p in below), 3),
        "alpha_optima_wait": span([s["relative_wait"] for s in alpha_mid]),
        "alpha_optima_travel": span([s["relative_travel"] for s in alpha_mid]),
        "front_points": len(front),
        "supported": sum(g == 0 for g in gaps.values()),
        "max_hull_gap_near_knee": round(max(near.values()), 4),
        "max_gain_per_cap": round(max(gains), 4) if gains else None,
        "max_gain_over_alpha_optima": round(max(over_alpha), 4) if over_alpha else None,
        "validation_wait_knee": span([p["validation"]["relative_wait"] for p in knee_designs]),
        "validation_travel_knee": span([p["validation"]["relative_travel"] for p in knee_designs]),
        "validation_shortfall_max": round(
            max(p["validation"]["shortfall_tonnes"] for p in knee_designs), 2
        ),
        "simulations": sum(data["simulations"].values()),
    }


def summary():
    from mill_yard.optimization.plots import plot_epsilon_check, plot_epsilon_fleets

    folders = [OUT / f for f in FLEETS if (OUT / f / "comparison.json").exists()]
    checks, rows = {}, []
    for folder in folders:
        _, _, check = load_saved(folder)
        checks[folder.name] = check
        plot_epsilon_check(*check, folder / "epsilon_check.png")
        rows.append(summarize(folder))
    figure = plot_epsilon_fleets(checks, OUT / "fleet_knees.png")
    with (OUT / "summary.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(row)
    print(f"Saved {figure.relative_to(ROOT)}, summary.csv, and each fleet's epsilon_check.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fleets", nargs="+", default=list(FLEETS), choices=FLEETS)
    parser.add_argument("--budget", type=int, default=120, help="Designs per alpha or epsilon")
    parser.add_argument("--epsilons", nargs="+", type=float, help="Absolute travel caps")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--save", action="store_true", help=f"Write {OUT.relative_to(ROOT)}/")
    parser.add_argument(
        "--summary", action="store_true", help="Only redraw figures and summary.csv"
    )
    args = parser.parse_args()
    if not args.summary:
        from mill_yard.config.fleet import load_fleet_study
        from mill_yard.config.loader import load_scenario_files
        from mill_yard.optimization.pareto import held_out_baselines

        study = load_fleet_study(STUDY).study
        fleets = {f.label: f for f in study.fleets}
        held_out = {p.stem: load_scenario_files(p).load() for p in VALIDATION}
        baselines = held_out_baselines(study.problem, held_out, workers=args.workers)
        for label in args.fleets:
            run_fleet(study, fleets[label], args, baselines, held_out)
    if args.save or args.summary:
        summary()


if __name__ == "__main__":
    main()
