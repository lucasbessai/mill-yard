"""Compare baseline policies on the illustrative deterministic traffic scenarios.

Run with: uv run python scripts/compare_traffic.py [--workers N]
"""

import argparse
from pathlib import Path

from mill_yard.config.loader import load_yard_scenario
from mill_yard.evaluations.runs import PolicyRun, run_all

# (label, registered policy, seed)
POLICIES = (
    ("threshold", "threshold", 0),
    ("fifo", "fifo", 0),
    ("scored", "scored", 0),
    ("feature_scored", "feature-scored", 0),
    ("random_seed_42", "random", 42),
)


def main() -> None:
    """Print cumulative waiting, starvation, incomplete trucks and travel."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1, help="Processes (0 = one per CPU)")
    args = parser.parse_args()
    paths = sorted(
        (Path(__file__).resolve().parents[1] / "configs/experiments/traffic").glob("*.yaml")
    )
    rows = [(path, label, name, seed) for path in paths for label, name, seed in POLICIES]
    scenarios = {path: load_yard_scenario(path) for path in paths}
    outcomes = run_all(
        [PolicyRun(scenarios[path], name, seed=seed) for path, _, name, seed in rows], args.workers
    )
    print("scenario,policy,wait_minutes,starvation_minutes,unfinished,travel_metres")
    for (path, label, _, _), outcome in zip(rows, outcomes, strict=True):
        metrics = outcome.metrics
        wait = metrics["completed_truck_wait_total"] + metrics["unfinished_truck_wait_so_far"]
        starvation = sum(metrics["starvation"].values())
        print(
            f"{path.stem},{label},{wait:.2f},{starvation:.2f},"
            f"{len(metrics['unfinished_trucks'])},{metrics['loader_travel_distance_total']:.2f}"
        )


if __name__ == "__main__":
    main()
