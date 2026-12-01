"""Strict YAML adapters for optimization problem definitions.

A problem file references existing experiments, policy settings, and weight
spaces rather than copying them. Relative paths resolve against the problem file.
"""

from dataclasses import dataclass
from pathlib import Path

from mill_yard.config.loader import (
    _read,
    _typed,
    load_initial_conditions,
    load_scenario_files,
    load_truck_schedule,
    load_yard_design,
)
from mill_yard.config.policy import load_feature_weight_space, load_policy_parameters
from mill_yard.evaluations.objective import ObjectiveParameters
from mill_yard.model.types import ConfigurationSource
from mill_yard.optimization.layout import LayoutProblem, MovableAsset
from mill_yard.optimization.parameter_space import FieldSpace
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.solve import (
    CoordinateSettings,
    DifferentialEvolutionSettings,
    OmadsSettings,
    SolverSettings,
)

PROBLEM_KINDS = ("policy_optimization", "layout_optimization")


@dataclass(frozen=True)
class OptimizationConfig:
    """A loaded problem, its solver settings, and the problem file's provenance."""

    problem: PolicyParameterProblem | LayoutProblem
    solver: SolverSettings
    source: ConfigurationSource


def _relative(base, value, label):
    if not isinstance(value, str) or not value:
        raise ValueError(f"{label} must be a nonempty relative or absolute path")
    return (base / value).resolve()


def _mapping(data, key):
    value = data.pop(key, None) or {}
    if not isinstance(value, dict):
        raise ValueError(f"{key} must be a mapping")
    return value


def _solver(data) -> SolverSettings:
    data = dict(data)
    methods = {
        "omads": OmadsSettings,
        "coordinate": CoordinateSettings,
        "de": DifferentialEvolutionSettings,
    }
    options = {name: cls(**_mapping(data, name)) for name, cls in methods.items()}
    return SolverSettings(**data, **options)


def _seeds(data):
    seeds = data.pop("seeds", [0])
    if not isinstance(seeds, list):
        raise ValueError("seeds must be a list of integers")
    return tuple(seeds)


def _policy_settings(path, data):
    policy = data.pop("policy", None)
    policy_config = data.pop("policy_config", None)
    config = (
        None if policy_config is None else _relative(path.parent, policy_config, "policy_config")
    )
    return policy, load_policy_parameters(policy, config)


def _policy_problem(path, data):
    paths = data.pop("experiments")
    if not isinstance(paths, list) or not paths:
        raise ValueError("experiments must be a nonempty list")
    scenarios = {}
    for value in paths:
        experiment = _relative(path.parent, value, "experiment")
        if experiment.stem in scenarios:
            raise ValueError(f"Experiment names must be unique: {experiment.stem}")
        scenarios[experiment.stem] = load_scenario_files(experiment).load()
    data.setdefault("policy", "feature-scored")
    policy, parameters = _policy_settings(path, data)
    weight_space = data.pop("weight_space", None)
    bounds = data.pop("parameter_bounds", None)
    if weight_space is not None and bounds is not None:
        raise ValueError("Choose weight_space or parameter_bounds, not both")
    if bounds is not None and not isinstance(bounds, dict):
        raise ValueError("parameter_bounds must map field names to [lower, upper]")
    space = (
        load_feature_weight_space(_relative(path.parent, weight_space, "weight_space"))
        if weight_space is not None
        else FieldSpace(bounds)
        if bounds is not None
        else None
    )
    return PolicyParameterProblem(
        scenarios,
        policy,
        parameters,
        space,
        ObjectiveParameters(**_mapping(data, "objective")),
        _seeds(data),
    )


def _layout_problem(path, data):
    experiment_paths = data.pop("experiments", None)
    if experiment_paths is None:
        experiment_paths = [data.pop("experiment")]
    if not isinstance(experiment_paths, list) or not experiment_paths:
        raise ValueError("experiments must be a nonempty list")
    files_list = [
        load_scenario_files(_relative(path.parent, value, "experiment"))
        for value in experiment_paths
    ]
    if any(files.legacy is not None for files in files_list):
        raise ValueError("Layout optimization needs an experiment with separate yard files")
    bases = [files.load() for files in files_list]
    base = bases[0]
    for scenario in bases[1:]:
        if (
            (scenario.stops, scenario.piles, scenario.infeeds, scenario.loaders,
             scenario.unloading_areas)
            != (base.stops, base.piles, base.infeeds, base.loaders, base.unloading_areas)
            or (scenario.horizon, scenario.wake_mode, scenario.wake_interval)
            != (base.horizon, base.wake_mode, base.wake_interval)
        ):
            raise ValueError("Layout experiments must share yard, initial conditions, and run settings")
    bounds = _mapping(data, "bounds")
    if set(bounds) - {"x", "y"}:
        raise ValueError("bounds permits x and y")
    assets = data.pop("assets")
    if not isinstance(assets, list):
        raise ValueError("assets must be a list")
    movable = []
    for item in assets:
        if not isinstance(item, dict) or set(item) - {"kind", "id", "x", "y"}:
            raise ValueError("Each asset permits kind, id, and optional x/y bounds")
        movable.append(
            MovableAsset(
                item["kind"],
                item["id"],
                item.get("x", bounds.get("x")),
                item.get("y", bounds.get("y")),
            )
        )
    data.setdefault("policy", "fifo")
    policy, parameters = _policy_settings(path, data)
    return LayoutProblem(
        yard=load_yard_design(files_list[0].yard),
        schedule=load_truck_schedule(files_list[0].truck_schedule),
        initial=load_initial_conditions(files_list[0].initial_conditions),
        assets=tuple(movable),
        additional_schedules=tuple(
            load_truck_schedule(item.truck_schedule) for item in files_list[1:]
        ),
        policy=policy,
        policy_parameters=parameters,
        seeds=_seeds(data),
        min_spacing=float(data.pop("min_spacing", 0.0)),
        objective=ObjectiveParameters(**_mapping(data, "objective")),
        horizon=base.horizon,
        wake_mode=base.wake_mode,
        wake_interval=base.wake_interval,
        configuration_sources=tuple(
            source for scenario in bases for source in scenario.configuration_sources
        ),
    )


def load_optimization_config(path) -> OptimizationConfig:
    """Load a policy or layout optimization problem, rejecting unknown fields."""
    path = Path(path).expanduser().resolve()
    kind = _read(path)[0].get("kind")
    if kind not in PROBLEM_KINDS:
        raise ValueError(f"{path}: kind must be one of {', '.join(PROBLEM_KINDS)}")
    data, kind_source = _typed(path, kind)
    try:
        solver = _solver(_mapping(data, "solver"))
        builder = _policy_problem if kind_source.kind == "policy_optimization" else _layout_problem
        problem = builder(path, data)
        if data:
            raise ValueError(f"unknown fields: {', '.join(sorted(data))}")
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {kind_source.kind} {path}: {exc}") from exc
    return OptimizationConfig(problem, solver, kind_source)
