"""Yard asset coordinates as an optimization subsystem.

The problem edits a ``YardDesign`` and recomposes it with each day's unchanged
truck schedule and the shared initial conditions, so every candidate passes the
same physical validation as a yard loaded from YAML. Loader starting positions
come from the initial conditions and do not follow moved assets.
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace
from itertools import combinations
from math import inf
from statistics import fmean

from mill_yard.evaluations.objective import ObjectiveParameters, RelativeObjective
from mill_yard.evaluations.runs import PolicyRun
from mill_yard.model.configuration import (
    InitialConditions,
    TruckSchedule,
    YardDesign,
    compose_scenario,
)
from mill_yard.model.scenario import YardScenario
from mill_yard.model.types import ConfigurationSource, Point
from mill_yard.optimization.problem import (
    DesignVariable,
    Evaluation,
    check_seeds,
    evaluate_serially,
)
from mill_yard.policies.factory import policy_spec

# Movable asset kinds and the YardDesign field holding them.
ASSET_GROUPS = {"pile": "piles", "stop": "stops", "infeed": "infeeds"}


@dataclass(frozen=True)
class MovableAsset:
    """One located yard asset whose x and y become design variables."""

    kind: str
    id: str
    x_bounds: tuple[float, float]
    y_bounds: tuple[float, float]

    def __post_init__(self):
        if self.kind not in ASSET_GROUPS:
            raise ValueError(f"Asset kind must be one of {', '.join(ASSET_GROUPS)}")
        object.__setattr__(self, "x_bounds", tuple(self.x_bounds))
        object.__setattr__(self, "y_bounds", tuple(self.y_bounds))


@dataclass(frozen=True)
class LayoutScenario:
    """One day of a layout problem: its schedule and run settings.

    Every day of a problem shares the problem's yard and initial conditions;
    only the arrivals, horizon, and wake settings differ.
    """

    id: str
    schedule: TruckSchedule
    horizon: float | None = None
    wake_mode: str = "interval"
    wake_interval: float = 5.0
    configuration_sources: tuple[ConfigurationSource, ...] = ()

    def compose(self, yard: YardDesign, initial: InitialConditions) -> YardScenario:
        scenario = compose_scenario(
            yard,
            self.schedule,
            initial,
            horizon=self.horizon,
            wake_mode=self.wake_mode,
            wake_interval=self.wake_interval,
        )
        return replace(scenario, configuration_sources=self.configuration_sources)


@dataclass(frozen=True)
class LayoutProblem:
    """Minimize the mean objective over one or more days by moving selected assets.

    Constraints keep every moved asset at least ``min_spacing`` metres from
    every other located asset (stops, piles, and infeeds). A design that
    violates spacing is not simulated; its objective is reported as infinite.
    The dispatch policy is fixed while the layout changes.

    The first day is given by ``schedule``, ``horizon``, the wake settings,
    ``configuration_sources``, and ``scenario_id``; ``additional_scenarios``
    adds more days on the same yard and initial conditions. Each design runs
    once per day and seed, and the objective is the mean over all of them. A
    ``RelativeObjective`` needs a baseline for every day's ID: the baseline
    policy on the baseline layout.
    """

    yard: YardDesign
    schedule: TruckSchedule
    initial: InitialConditions
    assets: tuple[MovableAsset, ...]
    policy: str = "fifo"
    policy_parameters: object = None
    seeds: tuple[int, ...] = (0,)
    min_spacing: float = 0.0
    objective: ObjectiveParameters | RelativeObjective = field(default_factory=ObjectiveParameters)
    horizon: float | None = None
    wake_mode: str = "interval"
    wake_interval: float = 5.0
    configuration_sources: tuple[ConfigurationSource, ...] = ()
    scenario_id: str = "scenario"
    additional_scenarios: tuple[LayoutScenario, ...] = ()
    kind: str = field(default="layout", init=False)

    def __post_init__(self):
        object.__setattr__(self, "assets", tuple(self.assets))
        if not self.assets:
            raise ValueError("Select at least one asset to move")
        keys = [(a.kind, a.id) for a in self.assets]
        if len(set(keys)) != len(keys):
            raise ValueError("Each asset can be selected once")
        locations = self._locations(self.yard)
        for asset in self.assets:
            if (asset.kind, asset.id) not in locations:
                raise ValueError(f"The yard has no {asset.kind} '{asset.id}'")
        if not policy_spec(self.policy).automated:
            raise ValueError("Layout optimization requires an automated policy")
        object.__setattr__(self, "seeds", check_seeds(self.seeds))
        if self.min_spacing < 0:
            raise ValueError("min_spacing must be nonnegative")
        object.__setattr__(self, "additional_scenarios", tuple(self.additional_scenarios))
        ids = [day.id for day in self.layout_scenarios]
        if len(set(ids)) != len(ids):
            raise ValueError("Layout scenario IDs must be unique")
        variables = []
        for asset in self.assets:
            location = locations[(asset.kind, asset.id)]
            variables.append(
                DesignVariable(f"{asset.kind}.{asset.id}.x", *asset.x_bounds, location.x)
            )
            variables.append(
                DesignVariable(f"{asset.kind}.{asset.id}.y", *asset.y_bounds, location.y)
            )
        object.__setattr__(self, "_variables", tuple(variables))
        moved = set(keys)
        object.__setattr__(
            self,
            "_pairs",
            tuple(
                (first, second)
                for first, second in combinations(locations, 2)
                if first in moved or second in moved
            )
            if self.min_spacing > 0
            else (),
        )
        # Fail now, not on the first evaluation, if any baseline day cannot compose.
        self.scenarios(self.baseline)

    @staticmethod
    def _locations(yard) -> dict[tuple[str, str], Point]:
        return {
            (kind, item.id): item.location
            for kind, group in ASSET_GROUPS.items()
            for item in getattr(yard, group)
        }

    @property
    def variables(self) -> tuple[DesignVariable, ...]:
        return self._variables

    @property
    def baseline(self) -> tuple[float, ...]:
        return tuple(v.baseline for v in self.variables)

    @property
    def constraint_count(self) -> int:
        return len(self._pairs)

    def moved_locations(self, x) -> dict[tuple[str, str], Point]:
        x = tuple(x)
        if len(x) != len(self.variables):
            raise ValueError(f"Expected {len(self.variables)} coordinates, got {len(x)}")
        return {
            (a.kind, a.id): Point(float(x[2 * i]), float(x[2 * i + 1]))
            for i, a in enumerate(self.assets)
        }

    def yard_design(self, x) -> YardDesign:
        """Return the yard with selected assets moved; validation runs on creation."""
        moved = self.moved_locations(x)
        changes = {
            group: tuple(
                replace(item, location=moved.get((kind, item.id), item.location))
                for item in getattr(self.yard, group)
            )
            for kind, group in ASSET_GROUPS.items()
        }
        return replace(self.yard, **changes)

    @property
    def layout_scenarios(self) -> tuple[LayoutScenario, ...]:
        """Every day's inputs, the first one built from the problem's own fields."""
        first = LayoutScenario(
            self.scenario_id,
            self.schedule,
            self.horizon,
            self.wake_mode,
            self.wake_interval,
            self.configuration_sources,
        )
        return (first, *self.additional_scenarios)

    def scenario(self, x) -> YardScenario:
        """The first day with the candidate layout."""
        return self.layout_scenarios[0].compose(self.yard_design(x), self.initial)

    def scenarios(self, x) -> dict[str, YardScenario]:
        """Every day with the candidate layout, by ID."""
        yard = self.yard_design(x)
        return {day.id: day.compose(yard, self.initial) for day in self.layout_scenarios}

    def constraints(self, x) -> tuple[float, ...]:
        """Spacing shortfalls in metres; zero or negative means the pair is feasible."""
        locations = self._locations(self.yard) | self.moved_locations(x)
        return tuple(
            self.min_spacing - locations[a].distance_to(locations[b]) for a, b in self._pairs
        )

    def jobs(self, x) -> list[PolicyRun]:
        if any(value > 0 for value in self.constraints(x)):
            return []  # Infeasible spacing: not simulated.
        return [
            PolicyRun(scenario, self.policy, self.policy_parameters, seed)
            for scenario in self.scenarios(x).values()
            for seed in self.seeds
        ]

    def reduce(self, x, outcomes) -> Evaluation:
        constraints = self.constraints(x)
        if not outcomes:
            return Evaluation(inf, constraints, {"simulated": False})
        # Jobs run day by day, each day once per seed (see jobs).
        components = ("truck_wait_minutes", "travel_metres", "shortfall_tonnes")
        per_day, totals = {}, []
        for index, day in enumerate(self.layout_scenarios):
            group = outcomes[index * len(self.seeds) : (index + 1) * len(self.seeds)]
            scores = [self.objective.rescore(o.score, day.id) for o in group]
            totals.extend(s.total for s in scores)
            per_day[day.id] = {
                "objective": fmean(s.total for s in scores),
                **{name: fmean(getattr(s, name) for s in scores) for name in components},
                "unfinished_trucks": fmean(o.unfinished_trucks for o in group),
            }
        details = {
            "simulated": True,
            **{
                name: fmean(day[name] for day in per_day.values())
                for name in (*components, "unfinished_trucks")
            },
        }
        if self.additional_scenarios:
            details["scenarios"] = per_day  # One-day problems keep their original details.
        return Evaluation(fmean(totals), constraints, details, simulations=len(outcomes))

    def evaluate(self, x) -> Evaluation:
        return evaluate_serially(self, x)

    def baseline_scenarios(self) -> dict[str, YardScenario]:
        return self.scenarios(self.baseline)

    def with_objective(self, objective) -> "LayoutProblem":
        return replace(self, objective=objective)

    def with_layout_scenarios(self, scenarios: Sequence[LayoutScenario]) -> "LayoutProblem":
        """The same layout problem on other days of the same yard (the first leads)."""
        first, *rest = scenarios
        return replace(
            self,
            schedule=first.schedule,
            horizon=first.horizon,
            wake_mode=first.wake_mode,
            wake_interval=first.wake_interval,
            configuration_sources=first.configuration_sources,
            scenario_id=first.id,
            additional_scenarios=tuple(rest),
        )

    def describe(self, x) -> dict:
        return {
            "locations": {
                f"{kind}.{asset_id}": {"x": point.x, "y": point.y}
                for (kind, asset_id), point in self.moved_locations(x).items()
            }
        }

    def metadata(self) -> dict:
        return {
            "kind": self.kind,
            "assets": [asdict(a) for a in self.assets],
            "policy": self.policy,
            "policy_parameters": None
            if self.policy_parameters is None
            else asdict(self.policy_parameters),
            "seeds": list(self.seeds),
            "min_spacing": self.min_spacing,
            "objective": asdict(self.objective),
            "scenarios": [day.id for day in self.layout_scenarios],
            "configuration_sources": [
                asdict(source)
                for source in dict.fromkeys(
                    source for day in self.layout_scenarios for source in day.configuration_sources
                )
            ],
        }
