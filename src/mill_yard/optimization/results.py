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
            "reused_designs": result.reused,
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


def save_fleet_study(study, evaluations, directory="runs/fleet", *, source=None) -> Path:
    """Write ``fleet_study.json`` (designs and solver payloads) and ``fleets.csv``."""
    path = create_run_directory(directory)
    revision, dirty = source_revision()
    fleets = []
    for item in evaluations:
        problem = study.inner(item.fleet)
        entry = {
            "fleet": item.fleet.as_dict(),
            "label": item.fleet.label,
            "relative_cost": item.cost,
            "baseline": _evaluation(problem, item.baseline_x, item.baseline),
            "best": _evaluation(problem, item.best_x, item.best),
        }
        if item.result is not None:
            entry["optimization"] = result_payload(problem, item.result)
        fleets.append(entry)
    payload = {
        "schema_version": OPTIMIZATION_SCHEMA_VERSION,
        "created_utc": datetime.now(UTC).isoformat(),
        "package_version": __version__,
        "git_revision": revision,
        "git_dirty": dirty,
        "study_source": None if source is None else asdict(source),
        "mode": study.mode,
        "catalogue": asdict(study.catalogue),
        "problem": study.problem.metadata(),
        "fleets": fleets,
    }
    (path / "fleet_study.json").write_text(
        json.dumps(_finite(payload), indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    rows = [item.row(study.inner(item.fleet)) for item in evaluations]
    with (path / "fleets.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(_finite(row) for row in rows)
    return path


def _point(problem, point) -> dict:
    return {
        "x": dict(zip((v.name for v in problem.variables), point.x, strict=True)),
        "design": problem.describe(point.x),
        "relative_wait": point.relative_wait,
        "relative_travel": point.relative_travel,
        "shortfall_tonnes": point.shortfall_tonnes,
        "unfinished_trucks": point.unfinished_trucks,
    }


def save_pareto(sweep, directory="runs/pareto", *, validation=None, source=None) -> Path:
    """Write ``pareto.json`` (optima, front, validation) and ``designs.csv`` (every design)."""
    path = create_run_directory(directory)
    revision, dirty = source_revision()
    problem = sweep.problem
    front = {p.x for p in sweep.front}
    solves = []
    for index, solve in enumerate(sweep.solves):
        entry = {
            "alpha": solve.alpha,
            "shortfall_price": solve.shortfall_price,
            "objective": solve.result.best.objective,
            "evaluations": solve.result.evaluations,
            "simulations": solve.result.simulations,
            "reused_designs": solve.result.reused,
            "termination_reason": solve.result.termination_reason,
            **_point(problem, solve.point),
        }
        if validation is not None:
            entry["validation"] = _point(problem, validation[1][index])
        solves.append(entry)
    payload = {
        "schema_version": OPTIMIZATION_SCHEMA_VERSION,
        "created_utc": datetime.now(UTC).isoformat(),
        "package_version": __version__,
        "git_revision": revision,
        "git_dirty": dirty,
        "problem_source": None if source is None else asdict(source),
        "problem": problem.metadata(),
        "variables": [asdict(v) for v in problem.variables],
        "simulations": sweep.simulations,
        "designs": len(sweep.points),
        "baseline": _point(problem, sweep.baseline),
        "solves": solves,
        "front": [_point(problem, p) for p in sweep.front],
        "validation_baseline": None if validation is None else _point(problem, validation[0]),
    }
    (path / "pareto.json").write_text(
        json.dumps(_finite(payload), indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    names = [v.name for v in problem.variables]
    with (path / "designs.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [*names, "relative_wait", "relative_travel", "shortfall_tonnes", "unfinished", "front"]
        )
        for p in sweep.points:
            writer.writerow(
                [
                    *p.x,
                    p.relative_wait,
                    p.relative_travel,
                    p.shortfall_tonnes,
                    p.unfinished_trucks,
                    p.x in front,
                ]
            )
    return path
