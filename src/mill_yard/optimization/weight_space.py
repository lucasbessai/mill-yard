"""Named trainable/fixed policy weights, independent of optimization algorithms."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from math import isclose, isfinite
from types import MappingProxyType

from mill_yard.optimization.problem import DesignVariable
from mill_yard.policies.features import FeatureWeights


@dataclass(frozen=True)
class FeatureWeightSpace:
    """An optimizer sees only trainable names; fixed weights are inserted later.

    As a ParameterSpace it decodes into FeatureScoredParameters: every point of the
    unit cube is a valid simplex vector, so it adds no constraints.
    """

    constraint_count = 0  # Class constant, not a dataclass field.

    trainable_weights: tuple[str, ...] = ("truck", "mill", "inventory", "cost")
    fixed_weights: Mapping[str, float] = field(default_factory=lambda: {"bay_release": 0.0})

    def __post_init__(self):
        names = {f.name for f in fields(FeatureWeights)}
        trainable, fixed = tuple(self.trainable_weights), dict(self.fixed_weights)
        if (
            len(set(trainable)) != len(trainable)
            or set(trainable) & fixed.keys()
            or set(trainable) | fixed.keys() != names
        ):
            raise ValueError("Every feature weight must appear exactly once as trainable or fixed")
        if any(not isfinite(v) or v < 0 for v in fixed.values()):
            raise ValueError("Fixed weights must be finite and nonnegative")
        total = sum(fixed.values())
        if (
            total > 1
            or (trainable and total == 1)
            or (not trainable and not isclose(total, 1, abs_tol=1e-9))
        ):
            raise ValueError("Fixed weights must leave a positive trainable budget or sum to one")
        object.__setattr__(self, "trainable_weights", trainable)
        object.__setattr__(self, "fixed_weights", MappingProxyType(fixed))

    @property
    def trainable_budget(self):
        return 1.0 - sum(self.fixed_weights.values())

    def build_weights(self, values: Mapping[str, float]) -> FeatureWeights:
        """Require exact trainable names and the remaining simplex budget."""
        if set(values) != set(self.trainable_weights):
            raise ValueError("Supply exactly the trainable weight names")
        return FeatureWeights(**dict(self.fixed_weights), **dict(values))

    def from_vector(self, values) -> FeatureWeights:
        """Decode using the explicit profile order; no silent renormalization."""
        values = tuple(values)
        if len(values) != len(self.trainable_weights):
            raise ValueError("Weight vector length must match trainable_weights")
        return self.build_weights(dict(zip(self.trainable_weights, values, strict=True)))

    @property
    def unit_dimension(self):
        """Number of unit-cube coordinates that parameterize the trainable simplex."""
        return max(0, len(self.trainable_weights) - 1)

    def from_unit_coordinates(self, coordinates) -> FeatureWeights:
        """Stick-break coordinates in [0, 1] into trainable weights on the budget.

        Coordinate k takes that share of what the earlier weights left over; the
        last trainable weight receives the remainder. Every point of the cube is a
        valid policy, so box-constrained optimizers need no simplex constraint.
        """
        coordinates = tuple(float(value) for value in coordinates)
        if len(coordinates) != self.unit_dimension:
            raise ValueError(f"Expected {self.unit_dimension} unit coordinates")
        if any(not isfinite(value) or not 0 <= value <= 1 for value in coordinates):
            raise ValueError("Unit coordinates must be finite and within [0, 1]")
        if not self.trainable_weights:
            return self.build_weights({})
        remaining, values = self.trainable_budget, []
        for value in coordinates:
            values.append(remaining * value)
            remaining -= values[-1]
        values.append(remaining)
        return self.build_weights(dict(zip(self.trainable_weights, values, strict=True)))

    def to_unit_coordinates(self, weights: FeatureWeights) -> tuple[float, ...]:
        """Invert stick breaking; fixed weights must match this space exactly."""
        for name, value in self.fixed_weights.items():
            if not isclose(getattr(weights, name), value, abs_tol=1e-9):
                raise ValueError(f"Weight {name} must equal its fixed value {value}")
        remaining, coordinates = self.trainable_budget, []
        for name in self.trainable_weights[:-1]:
            value = getattr(weights, name)
            coordinates.append(min(1.0, value / remaining) if remaining > 1e-12 else 0.0)
            remaining = max(0.0, remaining - value)
        return tuple(coordinates)

    def variables(self, base) -> tuple[DesignVariable, ...]:
        """Stick-breaking coordinates, starting from the base parameters' weights."""
        if self.unit_dimension == 0:
            raise ValueError("The weight space needs at least two trainable weights")
        if base.feature_version == 2 and "bay_release" in self.trainable_weights:
            raise ValueError("Feature version 2 cannot train the bay_release weight")
        baseline = self.to_unit_coordinates(base.weights)
        return tuple(
            DesignVariable(f"stick_{name}", 0.0, 1.0, value)
            for name, value in zip(self.trainable_weights, baseline, strict=False)
        )

    def decode(self, x, base):
        return replace(base, weights=self.from_unit_coordinates(x))

    def describe(self, x, base) -> dict:
        return {"weights": asdict(self.from_unit_coordinates(x))}

    def metadata(self):
        return {
            "type": "feature_weights",
            "trainable_weights": list(self.trainable_weights),
            "fixed_weights": dict(self.fixed_weights),
            "trainable_budget": self.trainable_budget,
        }
