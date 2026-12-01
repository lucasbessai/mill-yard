"""Yard asset coordinates as an optimization subsystem.

The problem edits a ``YardDesign`` and recomposes it with the unchanged truck
schedule and initial conditions, so every candidate passes the same physical
validation as a yard loaded from YAML. Loader starting positions come from the
initial conditions and do not follow moved assets.
"""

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
class LayoutProblem:
    """Minimize one scenario's objective over selected asset locations.

    Constraints keep every moved asset at least ``min_spacing`` metres from
    every other located asset (stops, piles, and infeeds). A design that
    violates spacing is not simulated; its objective is reported as infinite.
    The dispatch policy is fixed while the layout changes. Each design runs
    once per seed and reports the mean. A ``RelativeObjective`` needs a baseline
    for ``scenario_id``: the policy on the baseline layout.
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
        # Fail now, not on the first evaluation, if the baseline cannot compose.
        self.scenario(self.baseline)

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

    def scenario(self, x) -> YardScenario:
        scenario = compose_scenario(
            self.yard_design(x),
            self.schedule,
            self.initial,
            horizon=self.horizon,
            wake_mode=self.wake_mode,
            wake_interval=self.wake_interval,
        )
        return replace(scenario, configuration_sources=self.configuration_sources)

    def constraints(self, x) -> tuple[float, ...]:
        """Spacing shortfalls in metres; zero or negative means the pair is feasible."""
        locations = self._locations(self.yard) | self.moved_locations(x)
        return tuple(
            self.min_spacing - locations[a].distance_to(locations[b]) for a, b in self._pairs
        )

    def jobs(self, x) -> list[PolicyRun]:
        if any(value > 0 for value in self.constraints(x)):
            return []  # Infeasible spacing: not simulated.
        scenario = self.scenario(x)
        return [
            PolicyRun(scenario, self.policy, self.policy_parameters, seed) for seed in self.seeds
        ]

    def reduce(self, x, outcomes) -> Evaluation:
        constraints = self.constraints(x)
        if not outcomes:
            return Evaluation(inf, constraints, {"simulated": False})
        scores = [self.objective.rescore(o.score, self.scenario_id) for o in outcomes]
        components = {
            name: fmean(getattr(s, name) for s in scores)
            for name in ("truck_wait_minutes", "travel_metres", "shortfall_tonnes")
        }
        return Evaluation(
            fmean(s.total for s in scores),
            constraints,
            {
                "simulated": True,
                **components,
                "unfinished_trucks": fmean(o.unfinished_trucks for o in outcomes),
            },
            simulations=len(outcomes),
        )

    def evaluate(self, x) -> Evaluation:
        return evaluate_serially(self, x)

    def baseline_scenarios(self) -> dict[str, YardScenario]:
        return {self.scenario_id: self.scenario(self.baseline)}

    def with_objective(self, objective) -> "LayoutProblem":
        return replace(self, objective=objective)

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
            "configuration_sources": [asdict(s) for s in self.configuration_sources],
        }
