"""Per-truck waits, cycle times and travel for FIFO and the optimized dispatch designs.

Every policy and design the final report cites is simulated on the Quebec training
days (reference days 1-3, peak day 1) and the three validation days, and each day set is
summarized per truck, pooling all trucks of its days:

- wait: time in the yard minus time being unloaded; for trucks still present at the
  horizon, the wait so far (the measure the objective uses);
- mean, 95th percentile (linear interpolation, as in evaluations.metrics) and maximum wait;
- cycle: time in the yard of completed trucks;
- loader travel (km/day), shortfall (t/day), and unfinished trucks per day.

FIFO is also summarized per day (the log yard plausibility check), and its travel on
reference day 1 is split into loaded carries, mill retrievals and empty driving.

Designs are read from saved results (the solver comparison, the fleet sweep and the
cost-weight bound study), so run those first. Deterministic.

    uv run python -u scripts/studies/wait_statistics.py --workers 11
"""

import argparse
import json
import subprocess
from collections import defaultdict
from math import floor
from pathlib import Path
from statistics import fmean

from mill_yard.config.loader import load_scenario_files
from mill_yard.config.optimization import load_optimization_config
from mill_yard.evaluations.metrics import summary
from mill_yard.evaluations.runs import PolicyRun, RunPool
from mill_yard.policies.factory import create_policy
from mill_yard.simulation.engine import run_yard

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml"
RESULTS = ROOT / "results/quebec"
VALIDATION = [
    ROOT / f"configs/experiments/log_yard/3areas_quebec__{name}_840min.yaml"
    for name in (
        "081trucks_validation_day1",
        "078trucks_validation_day2",
        "075trucks_validation_day3",
    )
]
PEAK = "3areas_quebec__133trucks_peak_day1_840min"
KINDS = {("truck", "pile"): "truck_to_pile", ("pile", "infeed"): "pile_to_infeed"}


def git_revision():
    revision = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True)
    dirty = subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT, check=False).returncode
    return revision.strip(), bool(dirty)


def percentile(values, q):
    values = sorted(values)
    if not values:
        return 0.0
    index = (len(values) - 1) * q
    low = floor(index)
    return values[low] + (values[min(low + 1, len(values) - 1)] - values[low]) * (index - low)


def designs(problem):
    """Named designs as (policy, x or None); None means the baseline layout with FIFO."""
    names = [v.name for v in problem.variables]

    def saved(path, key="x"):
        data = json.loads((RESULTS / path).read_text())
        return tuple(data[key])

    sweep = json.loads((RESULTS / "fleet_pareto/heavy2+light1/pareto.json").read_text())
    sweep_x = next(s["x"] for s in sweep["solves"] if s["alpha"] == 0.5)
    bound = json.loads((RESULTS / "cost_weight_bound/bound_check.json").read_text())
    out = {
        "FIFO": None,
        "Feature-scored, baseline weights": problem.baseline,
        "Policy only, coordinate search": saved("solver_comparison/policy.json"),
    }
    for seed in (42, 1, 2):
        path = RESULTS / f"solver_comparison/policy_omads{seed}.json"
        if path.exists():
            out[f"Policy only, OMADS seed {seed}"] = saved(path)
    out["Joint, coordinate search"] = saved("solver_comparison/cs.json")
    out["Joint, sweep optimum (alpha 0.5)"] = tuple(sweep_x[n] for n in names)
    out["Bound design (0.40, 0.60, 0, 0)"] = tuple(bound["baseline layout, u=(0.4,1,0)"]["x"])
    return out


def day_sets(problem):
    held_out = {p.stem: load_scenario_files(p).load() for p in VALIDATION}
    training = list(problem.policy.scenarios)
    return (
        problem,
        problem.with_scenarios(held_out),
        {
            "training_regular": [d for d in training if d != PEAK],
            "training_peak": [PEAK],
            "validation": list(held_out),
        },
    )


def summarize(outcomes):
    waits, cycles, travel, shortfall, unfinished, trucks = [], [], [], [], [], []
    for o in outcomes:
        m = o.metrics
        waits += [t["waiting_time"] for t in m["completed_trucks"]]
        waits += [t["waiting_time_so_far"] for t in m["unfinished_trucks"]]
        cycles += [t["total_time"] for t in m["completed_trucks"]]
        travel.append(m["loader_travel_distance_total"] / 1000)
        shortfall.append(o.score.shortfall_tonnes)
        unfinished.append(len(m["unfinished_trucks"]))
        trucks.append(len(m["completed_trucks"]) + len(m["unfinished_trucks"]))
    return {
        "days": len(outcomes),
        "trucks": sum(trucks),
        "wait_mean": fmean(waits),
        "wait_p95": percentile(waits, 0.95),
        "wait_max": max(waits),
        "cycle_mean_completed": fmean(cycles),
        "travel_km_per_day": fmean(travel),
        "shortfall_t_per_day": fmean(shortfall) if fmean(shortfall) > 1e-6 else 0.0,
        "unfinished_per_day": fmean(unfinished),
    }


def travel_split(scenario, parameters):
    """FIFO's travel on one day split into loaded carries, retrievals, and empty driving."""
    result = run_yard(scenario, create_policy("fifo", parameters=parameters), record="events")
    current, km = {}, defaultdict(float)
    for event in result.events:
        if event["event"] == "decision":
            for a in event["assignments"]:
                current[a["loader_id"]] = KINDS[(a["source_kind"], a["destination_kind"])]
        elif event["event"] == "travel_complete":
            leg = "empty" if event["phase"] == "travel_to_source" else current[event["loader"]]
            km[leg] += event["distance"] / 1000
    km["total_including_partial_legs"] = summary(result)["loader_travel_distance_total"] / 1000
    return dict(km)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4, help="Processes (0 = one per CPU)")
    parser.add_argument("--output-dir", type=Path, default=Path("runs/wait-statistics"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    problem = load_optimization_config(CONFIG).problem
    training, validation, sets = day_sets(problem)
    fifo = problem.objective.baseline_parameters
    named = designs(problem)
    jobs, keys = [], []
    for name, x in named.items():
        for source in (training, validation):
            layout_x = source.baseline if x is None else x
            for day, scenario in source.scenarios(layout_x).items():
                if x is None:
                    jobs.append(PolicyRun(scenario, "fifo", fifo))
                else:
                    parameters = source.policy.policy_parameters(x[len(source.layout_indices) :])
                    jobs.append(PolicyRun(scenario, source.policy.policy, parameters))
                keys.append((name, day))
    print(f"{len(jobs)} simulations", flush=True)
    with RunPool(args.workers) as pool:
        outcomes = dict(zip(keys, pool.map(jobs), strict=True))

    table = {}
    for name in named:
        table[name] = {
            label: summarize([outcomes[(name, day)] for day in days])
            for label, days in sets.items()
        }
        row = table[name]["validation"]
        print(
            f"{name:36s} validation: wait {row['wait_mean']:.1f} (p95 {row['wait_p95']:.1f}) "
            f"min/truck, cycle {row['cycle_mean_completed']:.1f}, travel "
            f"{row['travel_km_per_day']:.1f} km/day, shortfall {row['shortfall_t_per_day']:.2f}",
            flush=True,
        )
    fifo_days = {
        day: summarize([outcomes[("FIFO", day)]]) for days in sets.values() for day in days
    }
    split_day = sets["training_regular"][0]
    split = travel_split(training.scenarios(training.baseline)[split_day], fifo)
    revision, dirty = git_revision()
    out = {
        "git_revision": revision,
        "git_dirty": dirty,
        "day_sets": sets,
        "designs": {k: (None if v is None else list(v)) for k, v in named.items()},
        "pooled": table,
        "fifo_per_day": fifo_days,
        "fifo_travel_split": {"day": split_day, "km": split},
    }
    path = args.output_dir / "wait_statistics.json"
    path.write_text(json.dumps(out, indent=1))
    print(f"FIFO travel split on {split_day}: {split}")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
