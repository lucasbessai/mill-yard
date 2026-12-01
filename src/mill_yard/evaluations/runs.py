"""Picklable simulation jobs and an order-preserving serial or process-parallel runner.

A ``PolicyRun`` is the unit of work shared by optimization problems and the
comparison scripts: one registered policy, one scenario, one seed, one score.
Runs are independent, so ``RunPool`` can execute them in worker processes; the
results are identical to a serial run and come back in submission order.

The seed is the policy's seed today (only ``random`` uses it). When stochastic
scenario samplers are added (``mill_yard.scenarios``), the same seed should also
drive the sample, so a fixed seed list gives common random numbers across designs.
"""

import os
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from statistics import fmean
from time import perf_counter

from mill_yard.evaluations.metrics import summary
from mill_yard.evaluations.objective import (
    BaselineTotals,
    ObjectiveParameters,
    ObjectiveScore,
    evaluate_objective,
)
from mill_yard.model.scenario import YardScenario
from mill_yard.policies.factory import create_policy, policy_spec
from mill_yard.simulation.engine import run_yard


@dataclass(frozen=True)
class RunOutcome:
    """Objective score, the full metrics summary, and wall-clock time of one run."""

    score: ObjectiveScore
    metrics: dict
    unfinished_trucks: int
    seconds: float


@dataclass(frozen=True)
class PolicyRun:
    """Simulate one automated policy on one scenario to its horizon and score it."""

    scenario: YardScenario
    policy: str
    parameters: object = None
    seed: int = 0
    objective: ObjectiveParameters = field(default_factory=ObjectiveParameters)
    validate: bool = False

    def __post_init__(self):
        if not policy_spec(self.policy).automated:
            raise ValueError(f"Policy {self.policy} needs an operator and cannot run unattended")

    def __call__(self) -> RunOutcome:
        start = perf_counter()
        policy = create_policy(self.policy, seed=self.seed, parameters=self.parameters)
        result = run_yard(self.scenario, policy, record="summary", validate=self.validate)
        return RunOutcome(
            evaluate_objective(result, self.objective),
            summary(result),
            len(result.state.trucks),
            perf_counter() - start,
        )


def _execute(run: PolicyRun) -> RunOutcome:
    return run()


def resolve_workers(workers: int) -> int:
    """Validate a worker count; 0 means one worker per CPU."""
    if type(workers) is not int or workers < 0:
        raise ValueError("workers must be a nonnegative integer (0 uses every CPU)")
    return workers or os.cpu_count() or 1


class RunPool:
    """Execute PolicyRuns in order, serially or in a reusable process pool.

    Use as a context manager so worker processes are shut down. With one worker
    no processes are started, which keeps tracebacks and profiling simple.
    """

    def __init__(self, workers: int = 1):
        self.workers = resolve_workers(workers)
        self._executor = None

    def __enter__(self):
        if self.workers > 1:
            self._executor = ProcessPoolExecutor(max_workers=self.workers)
        return self

    def __exit__(self, *exc):
        if self._executor is not None:
            self._executor.shutdown(cancel_futures=True)
            self._executor = None

    def map(self, runs) -> list[RunOutcome]:
        runs = list(runs)
        if self._executor is None or len(runs) < 2:
            return [run() for run in runs]
        return list(self._executor.map(_execute, runs))


def run_all(runs, workers: int = 1) -> list[RunOutcome]:
    """Convenience wrapper: execute runs once with a temporary pool."""
    with RunPool(workers) as pool:
        return pool.map(runs)


def baseline_totals(
    scenarios: Mapping[str, YardScenario],
    policy: str = "fifo",
    parameters=None,
    seeds=(0,),
    workers: int = 1,
) -> dict[str, BaselineTotals]:
    """Run a baseline policy on each scenario and seed; return mean totals per scenario."""
    runs = [
        PolicyRun(scenario, policy, parameters, seed)
        for scenario in scenarios.values()
        for seed in seeds
    ]
    outcomes = run_all(runs, workers)
    totals = {}
    for index, scenario_id in enumerate(scenarios):
        scores = [o.score for o in outcomes[index * len(seeds) : (index + 1) * len(seeds)]]
        totals[scenario_id] = BaselineTotals(
            fmean(s.truck_wait_minutes for s in scores),
            fmean(s.travel_metres for s in scores),
            fmean(s.shortfall_tonnes for s in scores),
        )
    return totals
