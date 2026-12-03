"""Split each fleet's loader travel and work by loader and job type.

The fleet sweeps saved only fleet-wide travel. Simulations are deterministic, so
this script re-runs each saved design (the baseline and every alpha optimum) on
the training and validation days and records, per loader:

- travel in km, split into truck-to-pile carries, mill retrievals (pile to
  infeed), and driving to the next job's source (empty);
- tonnes delivered and jobs completed, by job type.

Partial legs at the horizon are counted in the total but not the split.
Results are means per day over each day set.

    uv run python scripts/studies/fleet_loader_breakdown.py --workers 8
"""

import argparse
import csv
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from mill_yard.config.fleet import load_fleet_study
from mill_yard.config.loader import load_scenario_files
from mill_yard.evaluations.metrics import summary
from mill_yard.optimization.fleet import scenario_with_fleet
from mill_yard.policies.factory import create_policy
from mill_yard.simulation.engine import run_yard

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results/quebec/fleet_pareto"
STUDY = ROOT / "configs/optimization/fleet/3areas_quebec__training4days__mixed_fleets.yaml"
VALIDATION = [
    ROOT / f"configs/experiments/log_yard/3areas_quebec__{name}_840min.yaml"
    for name in (
        "081trucks_validation_day1",
        "078trucks_validation_day2",
        "075trucks_validation_day3",
    )
]
KINDS = {("truck", "pile"): "truck_to_pile", ("pile", "infeed"): "pile_to_infeed"}


def simulate(job):
    """One design on one day: per-loader travel and work by job type."""
    key, scenario, policy, parameters = job
    result = run_yard(scenario, create_policy(policy, parameters=parameters), record="events")
    current = {}
    rows = defaultdict(lambda: defaultdict(float))
    for event in result.events:
        name = event["event"]
        if name == "decision":
            for a in event["assignments"]:
                current[a["loader_id"]] = KINDS[(a["source_kind"], a["destination_kind"])]
        elif name == "travel_complete":
            loader = event["loader"]
            leg = "empty" if event["phase"] == "travel_to_source" else current[loader]
            rows[loader][f"km_{leg}"] += event["distance"] / 1000
        elif name == "deposit_complete":
            loader = event["loader"]
            rows[loader][f"tonnes_{current[loader]}"] += event["quantity"]
            rows[loader][f"jobs_{current[loader]}"] += 1
    for loader_id, data in summary(result)["loaders"].items():
        rows[loader_id]["km_total"] = data["total_travel_distance"] / 1000
    return key, {loader: dict(values) for loader, values in rows.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    study = load_fleet_study(STUDY).study
    fleets = {f.label: f for f in study.fleets}
    held_out = {p.stem: load_scenario_files(p).load() for p in VALIDATION}
    jobs = []
    for folder in sorted(p for p in RESULTS.iterdir() if p.is_dir()):
        fleet = fleets[folder.name]
        problem = study.inner(fleet)
        data = json.loads((folder / "pareto.json").read_text(encoding="utf-8"))
        names = [v["name"] for v in data["variables"]]
        designs = {"baseline": data["baseline"]["x"]}
        designs |= {f"alpha_{s['alpha']:g}": s["x"] for s in data["solves"]}
        days = {k: scenario_with_fleet(v, study.catalogue, fleet) for k, v in held_out.items()}
        validation = problem.with_scenarios(days)
        for label, values in designs.items():
            x = tuple(values[n] for n in names)
            parameters = problem.policy.policy_parameters(x[len(problem.layout.variables) :])
            for day_set, source in (("training", problem), ("validation", validation)):
                for day, scenario in source.scenarios(x).items():
                    key = (folder.name, label, day_set, day)
                    jobs.append((key, scenario, problem.policy.policy, parameters))
    print(f"{len(jobs)} simulations")
    with ProcessPoolExecutor(args.workers) as pool:
        results = dict(pool.map(simulate, jobs, chunksize=2))

    # Mean per day over each day set, per loader.
    grouped = defaultdict(lambda: defaultdict(list))
    for (fleet, design, day_set, _), loaders in results.items():
        for loader, values in loaders.items():
            grouped[(fleet, design, day_set, loader)]["_"].append(values)
    fields = [
        "km_total",
        "km_truck_to_pile",
        "km_pile_to_infeed",
        "km_empty",
        "tonnes_truck_to_pile",
        "tonnes_pile_to_infeed",
        "jobs_truck_to_pile",
        "jobs_pile_to_infeed",
    ]
    rows = []
    for (fleet, design, day_set, loader), bucket in sorted(grouped.items()):
        days = bucket["_"]
        row = {
            "fleet": fleet,
            "design": design,
            "days": day_set,
            "loader": loader,
            "type": loader.split("_")[0],
        }
        for name in fields:
            row[name] = round(sum(d.get(name, 0.0) for d in days) / len(days), 3)
        tonnes = row["tonnes_truck_to_pile"] + row["tonnes_pile_to_infeed"]
        row["km_per_tonne"] = round(row["km_total"] / tonnes, 4) if tonnes else None
        rows.append(row)
    path = RESULTS / "loader_breakdown.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {path.relative_to(ROOT)} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
