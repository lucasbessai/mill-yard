"""Versioned JSON and CSV records of optimization runs."""

import csv
import json
import platform
from dataclasses import asdict
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path

from mill_yard import __version__
from mill_yard.records.persistence import create_run_directory, source_revision

OPTIMIZATION_SCHEMA_VERSION = 1


def _finite(value):
    """JSON has no infinity; skipped (infeasible) objectives become null."""
    if isinstance(value, float) and not isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    return value


def _evaluation(problem, x, evaluation) -> dict:
    return {
        "x": dict(zip((v.name for v in problem.variables), x, strict=True)),
        "design": problem.describe(x),
        "objective": evaluation.objective,
        "violation": evaluation.violation,
        "feasible": evaluation.feasible,
        "details": dict(evaluation.details),
    }


def result_payload(problem, result, *, source=None) -> dict:
    """Everything needed to interpret or reproduce a run, without the history rows."""
    revision, dirty = source_revision()
    return _finite(
        {
            "schema_version": OPTIMIZATION_SCHEMA_VERSION,
            "created_utc": datetime.now(UTC).isoformat(),
            "package_version": __version__,
            "python": platform.python_version(),
            "git_revision": revision,
            "git_dirty": dirty,
            "problem_source": None if source is None else asdict(source),
            "problem": problem.metadata(),
            "variables": [asdict(v) for v in problem.variables],
            "solver": result.settings,
            "termination_reason": result.termination_reason,
            "message": result.message,
            "iterations": result.iterations,
            "evaluations": result.evaluations,
            "simulations": result.simulations,
            "calls": result.calls,
            "cache_hits": result.cache_hits,
            "runtime_seconds": result.runtime_seconds,
            "improvement_percent": result.improvement_percent,
            "baseline": _evaluation(problem, result.baseline_x, result.baseline),
            "best": _evaluation(problem, result.best_x, result.best),
        }
    )


def save_optimization(problem, result, directory="runs/optimization", *, source=None) -> Path:
    """Write ``optimization.json`` and an evaluation-by-evaluation ``history.csv``."""
    path = create_run_directory(directory)
    (path / "optimization.json").write_text(
        json.dumps(result_payload(problem, result, source=source), indent=2, allow_nan=False)
        + "\n",
        encoding="utf-8",
    )
    names = [v.name for v in problem.variables]
    with (path / "history.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "evaluation",
                *names,
                "objective",
                "violation",
                "best_objective",
                "best_violation",
                "simulations",
            ]
        )
        for point in result.history:
            writer.writerow(
                [
                    point.evaluation,
                    *point.x,
                    _finite(point.objective),
                    point.violation,
                    _finite(point.best_objective),
                    point.best_violation,
                    point.simulations,
                ]
            )
    return path
