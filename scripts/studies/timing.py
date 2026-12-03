"""How long does one simulated day take, and how does a batch scale with worker processes?

Times the joint Quebec problem's baseline design on each training day (three repeats
with the feature-scored policy, one with FIFO), then runs a fixed batch of 24
simulations (six seeded random feasible designs on the four training days) with 1 to
12 worker processes. Run it on an otherwise idle machine; only the timings vary
between runs.

    uv run python -u scripts/studies/timing.py
"""

import argparse
import json
import os
import platform
import random
import subprocess
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from mill_yard.config.optimization import load_optimization_config
from mill_yard.evaluations.runs import RunPool

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs/optimization/joint/3areas_quebec__training4days__3piles_4weights.yaml"


def git_revision():
    revision = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True)
    dirty = subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT, check=False).returncode
    return revision.strip(), bool(dirty)


def cpu_name():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 6, 8, 10, 12])
    parser.add_argument("--output-dir", type=Path, default=Path("runs/timing"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    problem = load_optimization_config(CONFIG).problem
    jobs = problem.jobs(problem.baseline)
    per_day = {}
    for day_id, job in zip(problem._days, jobs, strict=True):
        times = []
        for _ in range(3):
            t0 = perf_counter()
            job()
            times.append(perf_counter() - t0)
        per_day[day_id] = {"seconds": times, "trucks": len(job.scenario.arrivals)}
        print(f"{day_id}: {min(times):.2f} s ({len(job.scenario.arrivals)} trucks)", flush=True)
    fifo = {}
    for day_id, job in zip(problem._days, jobs, strict=True):
        fifo_job = replace(job, policy="fifo", parameters=problem.objective.baseline_parameters)
        t0 = perf_counter()
        fifo_job()
        fifo[day_id] = perf_counter() - t0

    rng = random.Random(3)
    designs = []
    while len(designs) < 6:
        x = tuple(rng.uniform(v.lower, v.upper) for v in problem.variables)
        if problem.jobs(x):  # feasible spacing
            designs.append(x)
    batch = [job for x in designs for job in problem.jobs(x)]
    scaling = {}
    for workers in args.workers:
        with RunPool(workers) as pool:
            pool.map(batch[:2])  # start the worker processes before timing
            t0 = perf_counter()
            pool.map(batch)
            scaling[workers] = perf_counter() - t0
        print(f"workers {workers}: {scaling[workers]:.1f} s for {len(batch)} runs", flush=True)

    revision, dirty = git_revision()
    path = args.output_dir / "timing.json"
    path.write_text(
        json.dumps(
            {
                "git_revision": revision,
                "git_dirty": dirty,
                "machine": {
                    "cpu": cpu_name(),
                    "logical_cpus": os.cpu_count(),
                    "python": platform.python_version(),
                    "platform": platform.platform(),
                },
                "feature_scored_per_day": per_day,
                "fifo_seconds": fifo,
                "batch_runs": len(batch),
                "parallel_seconds": scaling,
            },
            indent=1,
        )
    )
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
