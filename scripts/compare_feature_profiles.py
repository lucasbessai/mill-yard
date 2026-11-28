"""Compare untuned four/five-feature profiles with physical invariant checks."""

import argparse
from pathlib import Path

from mill_yard.config.loader import load_yard_scenario
from mill_yard.config.policy import load_feature_policy_parameters
from mill_yard.evaluations.runs import PolicyRun, run_all


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenarios", nargs="*", type=Path)
    parser.add_argument("--include-legacy", action="store_true")
    parser.add_argument(
        "--include-version-3",
        action="store_true",
        help="Also compare profiles without area waiting urgency",
    )
    parser.add_argument("--workers", type=int, default=1, help="Processes (0 = one per CPU)")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    paths = args.scenarios or sorted((root / "configs/experiments/queues").glob("*.yaml"))
    profiles = ["feature_scored__v4_4weights", "feature_scored__v4_5weights"]
    if args.include_version_3:
        profiles.extend(
            ["legacy/feature_scored__v3_4weights", "legacy/feature_scored__v3_5weights"]
        )
    if args.include_legacy:
        profiles.append("legacy/feature_scored__v2_4weights")
    parameters = {
        p: load_feature_policy_parameters(root / f"configs/policies/{p}.yaml") for p in profiles
    }
    rows = [(path, profile) for path in paths for profile in profiles]
    scenarios = {path: load_yard_scenario(path) for path in paths}
    runs = [
        PolicyRun(scenarios[path], "feature-scored", parameters[profile], validate=True)
        for path, profile in rows
    ]
    print("scenario,profile,wait_total,starvation,travel_metres,unfinished,seconds", flush=True)
    for (path, profile), outcome in zip(rows, run_all(runs, args.workers), strict=True):
        metrics = outcome.metrics
        wait = metrics["completed_truck_wait_total"] + metrics["unfinished_truck_wait_so_far"]
        print(
            f"{path.stem},{profile},{wait:.2f},{sum(metrics['starvation'].values()):.2f},"
            f"{metrics['loader_travel_distance_total']:.2f},{outcome.unfinished_trucks},"
            f"{outcome.seconds:.2f}",
            flush=True,
        )


if __name__ == "__main__":
    main()
