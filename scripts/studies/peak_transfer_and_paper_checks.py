"""Quick checks on the Quebec fleet and regime sweeps.

(a) Score the 30 fleet-sweep optima (6 fleets x 5 alphas, trained on 3 regular days
    plus the peak day) on the regime study's peak validation days (seeds 201-203,
    2.1x intensity). They are also re-scored on the regular validation days, which
    must reproduce the saved values in each pareto.json.
(b) Absolute per-day metrics on the baseline layout and current fleet: FIFO,
    empty-queue-first, longest-queue-first (all with configs/policies/fifo.yaml),
    the starting feature-scored design, and the current fleet's alpha = 0.5 optimum.
(c) Truck-time value at Beaudoin et al.'s $150 per truck-hour.

Run from the repository root; results are in results/quebec/peak_transfer_and_paper_checks/:
    uv run --locked python -u scripts/studies/peak_transfer_and_paper_checks.py \
        --out results/quebec/peak_transfer_and_paper_checks --workers 8
"""

import argparse
import csv
import json
from pathlib import Path
from statistics import fmean

from mill_yard.config.fleet import load_fleet_study
from mill_yard.config.loader import load_scenario_files
from mill_yard.config.policy import load_policy_parameters
from mill_yard.evaluations.runs import PolicyRun, RunPool
from mill_yard.model.configuration import compose_scenario
from mill_yard.optimization.fleet import decompose, scenario_with_fleet
from mill_yard.optimization.pareto import held_out_baselines, validate_designs
from mill_yard.scenarios.log_yard_2010 import sample_arrivals

STUDY = Path("configs/optimization/fleet/3areas_quebec__training4days__mixed_fleets.yaml")
EXPERIMENTS = Path("configs/experiments/log_yard")
SWEEPS = Path("results/quebec/fleet_pareto")
REGIME = Path("results/quebec/regime_sweeps")
FLEETS = ("heavy2+light1", "heavy3", "heavy4", "heavy2+light2", "heavy3+light1", "heavy3+light2")
DOLLARS_PER_TRUCK_HOUR = 150.0
PRICE = 0.05


def peak_days(template, seeds):
    """Same construction as scripts/studies/regime_sweeps.py."""
    yard, _, initial = decompose(template)
    return {
        f"peak_seed_{seed}": compose_scenario(
            yard,
            sample_arrivals(seed, horizon=840, intensity=2.1),
            initial,
            wake_mode=template.wake_mode,
            wake_interval=template.wake_interval,
        )
        for seed in seeds
    }


def design_vector(problem, x_dict):
    return tuple(x_dict[v.name] for v in problem.variables)


def day_metrics(scenario, outcome):
    m = outcome.metrics
    done, open_ = m["completed_trucks"], m["unfinished_trucks"]
    wait = sum(t["waiting_time"] for t in done) + sum(t["waiting_time_so_far"] for t in open_)
    trucks = len(done) + len(open_)
    shortfall = sum(i.consumption_rate * m["starvation"][i.id] for i in scenario.infeeds)
    return {
        "trucks": trucks,
        "completed": len(done),
        "unfinished": len(open_),
        "wait_truck_min": wait,
        "wait_min_per_truck": wait / trucks,
        "cycle_min_per_completed_truck": fmean(t["total_time"] for t in done) if done else 0.0,
        "travel_km": m["loader_travel_distance_total"] / 1000,
        "shortfall_t": shortfall if shortfall > 1e-6 else 0.0,
    }


def part_a(study, original, validation, references, workers, out):
    rows, checks = [], []
    for label in FLEETS:
        fleet = next(f for f in study.fleets if f.label == label)
        problem = study.inner(fleet)
        saved = json.loads((SWEEPS / label / "pareto.json").read_text(encoding="utf-8"))
        solves = saved["solves"]
        designs = [design_vector(problem, s["x"]) for s in solves]
        for cohort, days in validation.items():
            base, points = validate_designs(
                problem,
                {k: scenario_with_fleet(d, study.catalogue, fleet) for k, d in days.items()},
                designs,
                workers=workers,
                baselines={k: references[k] for k in days},
            )
            for alpha, p in zip(
                ("baseline", *(s["alpha"] for s in solves)), (base, *points), strict=True
            ):
                rows.append(
                    {
                        "fleet": label,
                        "alpha": alpha,
                        "test_cohort": cohort,
                        "relative_wait": p.relative_wait,
                        "relative_travel": p.relative_travel,
                        "shortfall_t_per_day": p.shortfall_tonnes,
                        "unfinished_per_day": p.unfinished_trucks,
                        "balanced_score": p.objective(0.5, PRICE),
                    }
                )
            if cohort == "regular":
                for s, p in zip(solves, points, strict=True):
                    v = s["validation"]
                    checks.append(
                        max(
                            abs(p.relative_wait - v["relative_wait"]),
                            abs(p.relative_travel - v["relative_travel"]),
                            abs(p.shortfall_tonnes - v["shortfall_tonnes"]),
                        )
                    )
        print(f"(a) {label} done", flush=True)
    write_csv(out / "a_experiment1_optima_on_peak_validation.csv", rows)
    return rows, max(checks)


def part_b(original, validation, training, workers, out):
    fifo_params = load_policy_parameters("fifo", "configs/policies/fifo.yaml")
    saved = json.loads((SWEEPS / "heavy2+light1" / "pareto.json").read_text(encoding="utf-8"))
    optimum = design_vector(original, next(s for s in saved["solves"] if s["alpha"] == 0.5)["x"])
    baseline = tuple(v.baseline for v in original.variables)
    cohorts = {
        "regular_train": {k: d for k, d in training.items() if "reference_day" in k},
        "regular_validation": validation["regular"],
        "peak_day1": {k: d for k, d in training.items() if "peak_day" in k},
        "peak_validation": validation["peak"],
    }
    days = {k: d for cohort in cohorts.values() for k, d in cohort.items()}
    moved = original.with_scenarios(days)
    policies = {
        "fifo": [PolicyRun(d, "fifo", fifo_params) for d in days.values()],
        "empty-queue-first": [
            PolicyRun(d, "empty-queue-first", fifo_params) for d in days.values()
        ],
        "longest-queue-first": [
            PolicyRun(d, "longest-queue-first", fifo_params) for d in days.values()
        ],
        "feature-scored start": moved.jobs(baseline),
        "joint optimum (alpha 0.5)": moved.jobs(optimum),
    }
    rows = []
    with RunPool(workers) as pool:
        for name, jobs in policies.items():
            # Joint jobs are composed with the design's layout; keep their scenarios.
            outcomes = pool.map(jobs)
            for (day_id, cohort_name), job, outcome in zip(
                ((k, c) for c, ds in cohorts.items() for k in ds), jobs, outcomes, strict=True
            ):
                rows.append(
                    {"policy": name, "cohort": cohort_name, "day": day_id}
                    | day_metrics(job.scenario, outcome)
                )
            print(f"(b) {name} done", flush=True)
    write_csv(out / "b_policies_absolute_per_day.csv", rows)
    return rows, cohorts


def summarize_b(rows, cohorts):
    """Pooled per-truck means per cohort, and changes against FIFO."""
    summary = []
    for cohort in cohorts:
        fifo = [r for r in rows if r["policy"] == "fifo" and r["cohort"] == cohort]
        for policy in dict.fromkeys(r["policy"] for r in rows):
            sel = [r for r in rows if r["policy"] == policy and r["cohort"] == cohort]
            trucks = sum(r["trucks"] for r in sel)
            completed = sum(r["completed"] for r in sel)
            wait = sum(r["wait_truck_min"] for r in sel)
            cycle = sum(r["cycle_min_per_completed_truck"] * r["completed"] for r in sel)
            f_wait = sum(r["wait_truck_min"] for r in fifo)
            f_trucks = sum(r["trucks"] for r in fifo)
            f_cycle = sum(r["cycle_min_per_completed_truck"] * r["completed"] for r in fifo)
            f_completed = sum(r["completed"] for r in fifo)
            travel = fmean(r["travel_km"] for r in sel)
            f_travel = fmean(r["travel_km"] for r in fifo)
            saved_min_per_truck = f_wait / f_trucks - wait / trucks
            summary.append(
                {
                    "cohort": cohort,
                    "policy": policy,
                    "days": len(sel),
                    "wait_min_per_truck": wait / trucks,
                    "cycle_min_per_completed_truck": cycle / completed,
                    "travel_km_per_day": travel,
                    "shortfall_t_per_day": fmean(r["shortfall_t"] for r in sel),
                    "unfinished_per_day": fmean(r["unfinished"] for r in sel),
                    "wait_change_vs_fifo_pct": 100 * (wait / trucks / (f_wait / f_trucks) - 1),
                    "cycle_change_vs_fifo_pct": 100
                    * (cycle / completed / (f_cycle / f_completed) - 1),
                    "travel_change_vs_fifo_pct": 100 * (travel / f_travel - 1),
                    "wait_value_saved_usd_per_truck": saved_min_per_truck
                    / 60
                    * DOLLARS_PER_TRUCK_HOUR,
                    "wait_value_saved_usd_per_day": (f_wait - wait)
                    / len(sel)
                    / 60
                    * DOLLARS_PER_TRUCK_HOUR,
                    "fifo_wait_value_usd_per_day": f_wait / len(fifo) / 60 * DOLLARS_PER_TRUCK_HOUR,
                }
            )
    return summary


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    study = load_fleet_study(STUDY).study
    original = study.problem
    training = original.baseline_scenarios()
    (template,) = (d for k, d in training.items() if "peak_day" in k)
    validation = {
        "regular": {
            p.stem: load_scenario_files(p).load()
            for p in sorted(EXPERIMENTS.glob("3areas_quebec__*trucks_validation_day*_840min.yaml"))
        },
        "peak": peak_days(template, (201, 202, 203)),
    }
    references = held_out_baselines(
        original, {k: d for c in validation.values() for k, d in c.items()}, workers=args.workers
    )
    manifest = json.loads((REGIME / "manifest.json").read_text(encoding="utf-8"))
    ref_gap = max(
        abs(getattr(references[k], f) - manifest["fifo_references"][k][f])
        for k in references
        for f in ("truck_wait_minutes", "travel_metres", "shortfall_tonnes")
    )
    print(f"FIFO references vs regime manifest: max abs difference {ref_gap:.3g}", flush=True)

    _, reproduction = part_a(study, original, validation, references, args.workers, args.out)
    print(f"(a) regular-validation reproduction: max abs difference {reproduction:.3g}", flush=True)
    b_rows, cohorts = part_b(original, validation, training, args.workers, args.out)
    write_csv(args.out / "b_c_policy_summary.csv", summarize_b(b_rows, cohorts))
    (args.out / "checks.json").write_text(
        json.dumps(
            {"fifo_reference_gap": ref_gap, "regular_reproduction_gap": reproduction}, indent=2
        ),
        encoding="utf-8",
    )
    print(f"Saved results in {args.out}", flush=True)


if __name__ == "__main__":
    main()
