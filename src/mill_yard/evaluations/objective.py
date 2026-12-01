"""Evaluate a completed simulation; lower objective scores are better.

Two objective forms share one score record:

- ``ObjectiveParameters`` divides each outcome by a fixed reference and takes a
  weighted mean. Its scales and preferences are illustrative, not calibrated.
- ``RelativeObjective`` divides truck wait and loader travel by a baseline
  policy's values on the same scenario (FIFO on the baseline design by default),
  weights them by a Pareto weight ``alpha``, and prices shortfall per tonne.

Keep an objective fixed when comparing designs on the same scenarios and horizon.
Both forms score raw totals, so a problem can re-score stored outcomes under a
different objective without simulating again.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from math import isfinite

from mill_yard.evaluations.metrics import summary
from mill_yard.simulation.result import YardResult


@dataclass(frozen=True)
class ObjectiveScore:
    """Raw totals and weighted contributions, retained to explain the score."""

    truck_wait_minutes: float
    travel_metres: float
    shortfall_tonnes: float
    wait_contribution: float
    distance_contribution: float
    shortfall_contribution: float

    @property
    def total(self) -> float:
        return self.wait_contribution + self.distance_contribution + self.shortfall_contribution


@dataclass(frozen=True)
class ObjectiveParameters:
    """Reference totals in truck-minutes, metres, and tonnes; relative preferences.

    The default references represent 60 total truck waiting minutes, 5 km of
    fleet travel, and 10 tonnes of unmet demand. Equal default preferences give
    equal importance to one reference unit of each outcome. Scores can exceed 1.
    """

    reference_wait: float = 60.0
    reference_distance: float = 5_000.0
    reference_shortfall: float = 10.0
    wait_weight: float = 1.0
    distance_weight: float = 1.0
    shortfall_weight: float = 1.0

    def __post_init__(self) -> None:
        for name in ("reference_wait", "reference_distance", "reference_shortfall"):
            value = getattr(self, name)
            if not isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        weights = (self.wait_weight, self.distance_weight, self.shortfall_weight)
        if any(not isfinite(w) or w < 0 for w in weights):
            raise ValueError("Objective weights must be finite and nonnegative")
        if not isfinite(sum(weights)) or sum(weights) <= 0:
            raise ValueError("Objective weights must have a finite positive sum")

    def score(self, wait, distance, shortfall, scenario_id=None) -> ObjectiveScore:
        """Score raw totals; the scenario does not matter for fixed references."""
        weight_total = self.wait_weight + self.distance_weight + self.shortfall_weight
        return ObjectiveScore(
            truck_wait_minutes=wait,
            travel_metres=distance,
            shortfall_tonnes=shortfall,
            wait_contribution=(self.wait_weight / weight_total) * wait / self.reference_wait,
            distance_contribution=(self.distance_weight / weight_total)
            * distance
            / self.reference_distance,
            shortfall_contribution=(self.shortfall_weight / weight_total)
            * shortfall
            / self.reference_shortfall,
        )

    def rescore(self, score: ObjectiveScore, scenario_id=None) -> ObjectiveScore:
        """Score another record's raw totals under these parameters."""
        return self.score(
            score.truck_wait_minutes, score.travel_metres, score.shortfall_tonnes, scenario_id
        )


@dataclass(frozen=True)
class BaselineTotals:
    """A baseline policy's mean totals on one scenario (over the problem's seeds)."""

    truck_wait_minutes: float
    travel_metres: float
    shortfall_tonnes: float = 0.0

    def __post_init__(self) -> None:
        for name in ("truck_wait_minutes", "travel_metres"):
            value = getattr(self, name)
            if not isfinite(value) or value <= 0:
                raise ValueError(
                    f"Baseline {name} must be finite and positive to normalize by it, got {value}"
                )
        if not isfinite(self.shortfall_tonnes) or self.shortfall_tonnes < 0:
            raise ValueError("Baseline shortfall must be finite and nonnegative")


@dataclass(frozen=True)
class RelativeObjective:
    """Baseline-relative wait and travel, a Pareto weight, and a shortfall price.

    For each run on scenario ``s``::

        total = alpha * W / W_s + (1 - alpha) * D / D_s + shortfall_price * S

    ``W_s`` and ``D_s`` are the baseline policy's truck wait and travel on ``s``,
    so a design that matches the baseline scores 1 (before shortfall) at any
    ``alpha``. ``shortfall_price`` is in objective units per tonne: 0.1 means a
    tonne of shortfall costs as much as 10% of the baseline's wait (at alpha=1).
    A large price acts like a constraint when zero shortfall is reachable and
    still ranks designs when it is not. Baselines must stay fixed while designs
    are compared (also across loader fleets), or the normalization moves with x.
    """

    alpha: float = 0.5
    shortfall_price: float = 1.0
    baselines: Mapping[str, BaselineTotals] = field(default_factory=dict)
    baseline_policy: str = "fifo"
    baseline_parameters: object = None  # Kept so baselines can be rebuilt on other days.

    def __post_init__(self) -> None:
        if not isfinite(self.alpha) or not 0 <= self.alpha <= 1:
            raise ValueError("alpha must lie in [0, 1]")
        if not isfinite(self.shortfall_price) or self.shortfall_price < 0:
            raise ValueError("shortfall_price must be finite and nonnegative")
        baselines = dict(self.baselines)
        if any(not isinstance(k, str) or not k for k in baselines):
            raise ValueError("Baseline scenario IDs must be nonempty strings")
        if any(not isinstance(v, BaselineTotals) for v in baselines.values()):
            raise ValueError("Baselines must be BaselineTotals")
        object.__setattr__(self, "baselines", baselines)

    def score(self, wait, distance, shortfall, scenario_id=None) -> ObjectiveScore:
        if scenario_id not in self.baselines:
            raise ValueError(f"The relative objective has no baseline for scenario {scenario_id}")
        baseline = self.baselines[scenario_id]
        return ObjectiveScore(
            truck_wait_minutes=wait,
            travel_metres=distance,
            shortfall_tonnes=shortfall,
            wait_contribution=self.alpha * wait / baseline.truck_wait_minutes,
            distance_contribution=(1 - self.alpha) * distance / baseline.travel_metres,
            shortfall_contribution=self.shortfall_price * shortfall,
        )

    def rescore(self, score: ObjectiveScore, scenario_id=None) -> ObjectiveScore:
        return self.score(
            score.truck_wait_minutes, score.travel_metres, score.shortfall_tonnes, scenario_id
        )


def evaluate_objective(
    result: YardResult, parameters: ObjectiveParameters | None = None
) -> ObjectiveScore:
    """Score outcomes at the run horizon, including unfinished trucks' wait so far.

    Shortfall uses each infeed's constant demand rate times its starvation time.
    Travel includes partial journeys at the horizon. No overtime or eventual
    waiting after the horizon is estimated. Travel is a yard-cost proxy, not dollars.
    """
    p = parameters or ObjectiveParameters()
    metrics = summary(result)
    wait = metrics["completed_truck_wait_total"] + metrics["unfinished_truck_wait_so_far"]
    distance = metrics["loader_travel_distance_total"]
    shortfall = sum(
        spec.consumption_rate * metrics["starvation"][spec.id] for spec in result.scenario.infeeds
    )
    return p.score(wait, distance, shortfall)
