"""Strict YAML adapter for loader fleet studies.

A fleet study references an existing policy or layout optimization problem and
adds a loader catalogue and the fleets to enumerate. Relative paths resolve
against the study file.
"""

from dataclasses import dataclass, replace
from pathlib import Path

from mill_yard.config.loader import _typed
from mill_yard.config.optimization import (
    OptimizationConfig,
    _mapping,
    _relative,
    _solver,
    load_optimization_config,
)
from mill_yard.model.types import ConfigurationSource, Point
from mill_yard.optimization.fleet import FleetCatalogue, FleetStudy, LoaderType

LOADER_TYPE_FIELDS = {
    "name",
    "capacity",
    "speed",
    "pickup_rate",
    "deposit_rate",
    "parking",
    "relative_cost",
}


@dataclass(frozen=True)
class FleetStudyConfig:
    """A fleet study, the inner problem's configuration, and both files' provenance."""

    study: FleetStudy
    problem: OptimizationConfig
    source: ConfigurationSource


def _loader_type(item) -> LoaderType:
    if not isinstance(item, dict):
        raise ValueError("Each loader type must be a mapping")
    unknown = set(item) - LOADER_TYPE_FIELDS
    if unknown:
        raise ValueError(f"unknown loader type fields: {', '.join(sorted(unknown))}")
    parking = item.get("parking")
    if not isinstance(parking, list) or any(not isinstance(p, dict) for p in parking):
        raise ValueError("parking must be a list of {x, y} positions")
    return LoaderType(**{**item, "parking": tuple(Point(**p) for p in parking)})


def _counts(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must map loader type names to counts")
    return value


def load_fleet_study(path) -> FleetStudyConfig:
    """Load a fleet study and its inner problem, rejecting unknown fields.

    ``grid`` gives inclusive count ranges per type (``{heavy: [1, 3]}``) and
    ``fleets`` lists extra fleets; at least one is required. ``solver``, if
    present, replaces the inner problem's solver settings for ``mode: optimize``.
    """
    path = Path(path).expanduser().resolve()
    data, source = _typed(path, "fleet_study")
    try:
        problem = load_optimization_config(_relative(path.parent, data.pop("problem"), "problem"))
        types = data.pop("loader_types")
        if not isinstance(types, list):
            raise ValueError("loader_types must be a list")
        catalogue = FleetCatalogue(tuple(_loader_type(item) for item in types))
        grid = _counts(data.pop("grid", {}), "grid")
        ranges = {}
        for name, bounds in grid.items():
            if not isinstance(bounds, list) or len(bounds) != 2:
                raise ValueError("grid ranges must be [low, high]")
            ranges[name] = tuple(bounds)
        extra = data.pop("fleets", [])
        if not isinstance(extra, list):
            raise ValueError("fleets must be a list")
        fleets = (
            catalogue.grid(ranges, [_counts(f, "each fleet") for f in extra])
            if (ranges or extra)
            else ()
        )
        solver = problem.solver
        if "solver" in data:
            solver = _solver(_mapping(data, "solver"))
        study = FleetStudy(problem.problem, catalogue, fleets, data.pop("mode", "screen"), solver)
        if data:
            raise ValueError(f"unknown fields: {', '.join(sorted(data))}")
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid fleet_study {path}: {exc}") from exc
    return FleetStudyConfig(study, replace(problem, solver=solver), source)
