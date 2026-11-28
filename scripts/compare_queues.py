"""Compare deterministic FIFO, empty-queue-first, and longest-queue-first rules."""

import argparse
from pathlib import Path

from mill_yard.config.loader import load_yard_scenario
from mill_yard.evaluations.runs import PolicyRun, run_all
from mill_yard.policies.factory import OPERATOR_POLICY_NAMES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1, help="Processes (0 = one per CPU)")
    args = parser.parse_args()
    paths = sorted(
        (Path(__file__).resolve().parents[1] / "configs/experiments/queues").glob("*.yaml")
    )
    rows = [(path, name) for path in paths for name in OPERATOR_POLICY_NAMES]
    scenarios = {path: load_yard_scenario(path) for path in paths}
    outcomes = run_all(
        [PolicyRun(scenarios[path], name, validate=True) for path, name in rows], args.workers
    )
    print(
        "scenario,policy,wait_total,wait_p95_so_far,wait_max_so_far,starvation,travel_metres,unfinished"
    )
    for (path, name), outcome in zip(rows, outcomes, strict=True):
        m = outcome.metrics
        wait = m["completed_truck_wait_total"] + m["unfinished_truck_wait_so_far"]
        print(
            f"{path.stem},{name},{wait:.2f},{m['truck_wait_so_far_p95']:.2f},"
            f"{m['truck_wait_so_far_max']:.2f},{sum(m['starvation'].values()):.2f},"
            f"{m['loader_travel_distance_total']:.2f},{outcome.unfinished_trucks}"
        )


if __name__ == "__main__":
    main()
