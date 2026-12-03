"""How often does greedy (sequential) dispatch search choose a different set than exhaustive search?

The feature-scored policy chooses a whole set of (loader, job) pairs at each decision.
Exhaustive search scores every feasible set; the greedy "sequential" search adds the
pair that raises the joint score most until nothing improves. This study runs the
exhaustive policy on the Quebec reference days with the log-yard profile at its
baseline weights and, at every decision it visits, also asks the greedy search: does it
choose the same set, and how much joint score does its set lose? Each search is also
timed alone over a whole day.

Fleets: the yard's current fleet (2 heavy + 1 light) and heavy3+light1 on reference days
1-3, and heavy3+light2 timed on reference day 1 only (its exhaustive day takes minutes).
Decisions are deterministic; timings vary between runs.

    uv run python -u scripts/studies/dispatch_search.py --workers 6
"""

import argparse
import json
import subprocess
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from time import perf_counter

from mill_yard.config.fleet import load_fleet_study
from mill_yard.config.optimization import load_optimization_config
from mill_yard.optimization.fleet import scenario_with_fleet
from mill_yard.policies.feature_scored import FeatureScoredPolicy
from mill_yard.simulation.engine import run_yard

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml"
STUDY = ROOT / "configs/optimization/fleet/3areas_quebec__training4days__mixed_fleets.yaml"


def git_revision():
    revision = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True)
    dirty = subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT, check=False).returncode
    return revision.strip(), bool(dirty)


def key(assignments):
    return sorted(
        (
            a.loader_id,
            a.source_kind,
            a.source_id,
            a.destination_kind,
            a.destination_id,
            round(a.quantity, 9),
        )
        for a in assignments
    )


class Compare:
    """Dispatch with exhaustive search; at each decision also record the greedy choice."""

    def __init__(self, parameters):
        self.exhaustive = FeatureScoredPolicy(replace(parameters, search="exhaustive"))
        self.greedy = FeatureScoredPolicy(replace(parameters, search="sequential"))
        self.decisions = 0
        self.different = 0
        self.losses = []

    def choose(self, state, context):
        chosen = self.exhaustive.choose(deepcopy(state), context)
        other = self.greedy.choose(deepcopy(state), context)
        self.decisions += 1
        if key(chosen) != key(other):
            self.different += 1
            best = self.exhaustive.score_joint(chosen, deepcopy(state), context) if chosen else 0.0
            alt = self.exhaustive.score_joint(other, deepcopy(state), context) if other else 0.0
            self.losses.append(best - alt)
        return chosen

    def wake_levels(self, state, context):
        return self.exhaustive.wake_levels(state, context)


def compare(job):
    label, day, scenario, parameters = job
    policy = Compare(parameters)
    run_yard(scenario, policy, record="summary")
    return (
        label,
        day,
        {
            "decisions": policy.decisions,
            "different": policy.different,
            "score_losses": policy.losses,
        },
    )


def timed(job):
    label, day, scenario, parameters, search = job
    t0 = perf_counter()
    run_yard(scenario, FeatureScoredPolicy(replace(parameters, search=search)), record="summary")
    return label, day, search, perf_counter() - t0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output-dir", type=Path, default=Path("runs/dispatch-search"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    problem = load_optimization_config(CONFIG).problem
    parameters = problem.policy.policy_parameters(problem.baseline[len(problem.layout_indices) :])
    study = load_fleet_study(STUDY).study
    days = {k: v for k, v in problem.policy.scenarios.items() if "reference" in k}
    fleets = {"heavy2+light1 (current)": None, "heavy3+light1": {"heavy": 3, "light": 1}}

    def scenario_for(fleet, scenario):
        if fleet is None:
            return scenario
        return scenario_with_fleet(scenario, study.catalogue, study.catalogue.fleet(fleet))

    compare_jobs = [
        (label, day, scenario_for(fleet, scenario), parameters)
        for label, fleet in fleets.items()
        for day, scenario in days.items()
    ]
    timing_jobs = [
        (*job, search) for job in compare_jobs for search in ("exhaustive", "sequential")
    ]
    first_day = next(iter(days))
    big = scenario_for({"heavy": 3, "light": 2}, days[first_day])
    timing_jobs += [
        ("heavy3+light2", first_day, big, parameters, search)
        for search in ("exhaustive", "sequential")
    ]
    t0 = perf_counter()
    with ProcessPoolExecutor(args.workers) as pool:
        compared = list(pool.map(compare, compare_jobs))
        print(f"comparisons done ({perf_counter() - t0:.0f} s)", flush=True)
        times = list(pool.map(timed, timing_jobs))
    by_fleet = {}
    for label, day, data in compared:
        by_fleet.setdefault(label, {})[day] = data
    for label, day, search, seconds in times:
        by_fleet.setdefault(label, {}).setdefault(day, {})[f"seconds_{search}"] = seconds
    for label, per_day in by_fleet.items():
        for day, data in per_day.items():
            share = data["different"] / data["decisions"] if data.get("decisions") else None
            speed = data["seconds_exhaustive"] / data["seconds_sequential"]
            loss = max(data["score_losses"], default=0.0) if "score_losses" in data else None
            print(
                f"{label:24s} {day}: "
                + (
                    f"{data['different']}/{data['decisions']} different ({share:.1%}), "
                    f"largest score loss {loss:.4f}, "
                    if share is not None
                    else ""
                )
                + f"exhaustive {data['seconds_exhaustive']:.1f} s, "
                f"sequential {data['seconds_sequential']:.1f} s ({speed:.1f}x)",
                flush=True,
            )
    revision, dirty = git_revision()
    out = {
        "git_revision": revision,
        "git_dirty": dirty,
        "weights": asdict(parameters.weights),
        "fleets": by_fleet,
    }
    path = args.output_dir / "dispatch_search.json"
    path.write_text(json.dumps(out, indent=1))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
