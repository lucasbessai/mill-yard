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
from mill_yard.evaluations.objective import BaselineTotals, ObjectiveParameters
from mill_yard.model.types import ConfigurationSource
from mill_yard.optimization.joint import JointProblem
from mill_yard.optimization.layout import LayoutProblem, LayoutScenario, MovableAsset
from mill_yard.optimization.parameter_space import FieldSpace
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.problem import with_relative_objective
from mill_yard.optimization.solve import (
    CoordinateSettings,
    DifferentialEvolutionSettings,
    OmadsSettings,
    SlsqpSettings,
    SolverSettings,
)

PROBLEM_KINDS = ("policy_optimization", "layout_optimization", "joint_optimization")


@dataclass(frozen=True)
class OptimizationConfig:
    """A loaded problem, its solver settings, and the problem file's provenance."""

    problem: PolicyParameterProblem | LayoutProblem | JointProblem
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
        "slsqp": SlsqpSettings,
    }
    options = {name: cls(**_mapping(data, name)) for name, cls in methods.items()}
    return SolverSettings(**data, **options)


def _objective(data):
    """Split the objective block into fixed parameters or relative settings.

    ``mode: weighted`` (the default) gives ObjectiveParameters. ``mode: relative``
    returns the settings for ``_relative_objective``, which needs the problem.
    """
    objective = _mapping(data, "objective")
    mode = objective.pop("mode", "weighted")
    if mode == "weighted":
        return ObjectiveParameters(**objective), None
    if mode != "relative":
        raise ValueError("objective mode must be weighted or relative")
    allowed = {"alpha", "shortfall_price", "baseline_policy", "baseline_policy_config", "baselines"}
    unknown = set(objective) - allowed
    if unknown:
        raise ValueError(f"unknown relative objective fields: {', '.join(sorted(unknown))}")
    return ObjectiveParameters(), objective


def _relative_objective(path, problem, settings, workers):
    """Apply relative settings: explicit baselines, or run the baseline policy now."""
    settings = dict(settings)
    policy = settings.pop("baseline_policy", "fifo")
    config = settings.pop("baseline_policy_config", None)
    baselines = settings.pop("baselines", None)
    if baselines is not None:
        if not isinstance(baselines, dict) or any(
            not isinstance(v, dict) for v in baselines.values()
        ):
            raise ValueError("baselines must map scenario IDs to totals")
        baselines = {k: BaselineTotals(**v) for k, v in baselines.items()}
    parameters = load_policy_parameters(
        policy, None if config is None else _relative(path.parent, config, "baseline_policy_config")
    )
    return with_relative_objective(
        problem,
        settings.pop("alpha", 0.5),
        settings.pop("shortfall_price", 1.0),
        baseline_policy=policy,
        baseline_parameters=parameters,
        baselines=baselines,
        workers=workers,
    )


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


def _experiment_files(path, paths):
    """Each listed experiment's file selection, by file stem (the scenario ID)."""
    if not isinstance(paths, list) or not paths:
        raise ValueError("experiments must be a nonempty list")
    files = {}
    for value in paths:
        experiment = _relative(path.parent, value, "experiment")
        if experiment.stem in files:
            raise ValueError(f"Experiment names must be unique: {experiment.stem}")
        files[experiment.stem] = load_scenario_files(experiment)
    return files


def _policy_problem(path, data):
    scenarios = {
        name: files.load()
        for name, files in _experiment_files(path, data.pop("experiments", None)).items()
    }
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
    objective, relative = _objective(data)
    problem = PolicyParameterProblem(scenarios, policy, parameters, space, objective, _seeds(data))
    return problem, relative


def _layout_days(path, data):
    """The layout problem's days: one ``experiment`` or a list of ``experiments``.

    A single experiment keeps the scenario ID ``scenario``; listed experiments are
    identified by their file stems, as in a policy problem. Every day must use the
    same yard and initial conditions files.
    """
    if ("experiment" in data) == ("experiments" in data):
        raise ValueError("Give exactly one of experiment or experiments")
    if "experiment" in data:
        experiment = _relative(path.parent, data.pop("experiment"), "experiment")
        selections = {"scenario": load_scenario_files(experiment)}
    else:
        selections = _experiment_files(path, data.pop("experiments"))
    first = next(iter(selections.values()))
    days = []
    for day_id, files in selections.items():
        if files.legacy is not None:
            raise ValueError("Layout optimization needs experiments with separate yard files")
        if (files.yard, files.initial_conditions) != (first.yard, first.initial_conditions):
            raise ValueError(
                f"Layout experiments must share yard and initial conditions files: {day_id}"
            )
        base = files.load()
        days.append(
            LayoutScenario(
                day_id,
                load_truck_schedule(files.truck_schedule),
                base.horizon,
                base.wake_mode,
                base.wake_interval,
                base.configuration_sources,
            )
        )
    return first, days


def _layout_problem(path, data):
    files, days = _layout_days(path, data)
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
    objective, relative = _objective(data)
    first, *additional = days
    problem = LayoutProblem(
        yard=load_yard_design(files.yard),
        schedule=first.schedule,
        initial=load_initial_conditions(files.initial_conditions),
        assets=tuple(movable),
        policy=policy,
        policy_parameters=parameters,
        seeds=_seeds(data),
        min_spacing=float(data.pop("min_spacing", 0.0)),
        objective=objective,
        horizon=first.horizon,
        wake_mode=first.wake_mode,
        wake_interval=first.wake_interval,
        configuration_sources=first.configuration_sources,
        scenario_id=first.id,
        additional_scenarios=tuple(additional),
    )
    return problem, relative


def _joint_problem(path, data):
    """Layout assets and policy parameters together on every listed day.

    The first experiment supplies the yard and initial conditions that every day
    must share; ``assets``, ``bounds``, and ``min_spacing`` work as in a layout
    problem, and the remaining fields as in a policy problem.
    """
    paths = data.get("experiments")
    if not isinstance(paths, list) or not paths:
        raise ValueError("experiments must be a nonempty list")
    layout_data = {"experiment": paths[0]}
    for key in ("assets", "bounds", "min_spacing"):
        if key in data:
            layout_data[key] = data.pop(key)
    layout, _ = _layout_problem(path, layout_data)
    if layout_data:
        raise ValueError(f"unknown fields: {', '.join(sorted(layout_data))}")
    policy, relative = _policy_problem(path, data)
    return JointProblem(layout, policy, policy.objective, policy.seeds), relative


def load_optimization_config(path) -> OptimizationConfig:
    """Load a policy or layout optimization problem, rejecting unknown fields.

    A relative objective without explicit ``baselines`` runs the baseline policy
    on the baseline design while loading (with the solver's worker count).
    """
    path = Path(path).expanduser().resolve()
    kind = _read(path)[0].get("kind")
    if kind not in PROBLEM_KINDS:
        raise ValueError(f"{path}: kind must be one of {', '.join(PROBLEM_KINDS)}")
    data, kind_source = _typed(path, kind)
    try:
        solver = _solver(_mapping(data, "solver"))
        builder = {
            "policy_optimization": _policy_problem,
            "layout_optimization": _layout_problem,
            "joint_optimization": _joint_problem,
        }[kind_source.kind]
        problem, relative = builder(path, data)
        if data:
            raise ValueError(f"unknown fields: {', '.join(sorted(data))}")
        if relative is not None:
            problem = _relative_objective(path, problem, relative, solver.workers)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {kind_source.kind} {path}: {exc}") from exc
    return OptimizationConfig(problem, solver, kind_source)
