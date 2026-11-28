"""Feature-scored dispatch weights as an optimization subsystem."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from statistics import fmean

from mill_yard.evaluations.objective import ObjectiveParameters, evaluate_objective
from mill_yard.model.scenario import YardScenario
from mill_yard.optimization.problem import DesignVariable, Evaluation
from mill_yard.optimization.weight_space import FeatureWeightSpace
from mill_yard.policies.feature_scored import FeatureScoredParameters, FeatureScoredPolicy
from mill_yard.simulation.engine import run_yard


@dataclass(frozen=True)
class PolicyWeightProblem:
    """Minimize the mean objective of one weight vector across fixed scenarios.

    The design vector holds stick-breaking coordinates in [0, 1] (see
    ``FeatureWeightSpace.from_unit_coordinates``). Feature definitions and the
    feature version stay fixed; only trainable weights change. The baseline is
    the weight vector in ``parameters``. Every scenario keeps its own horizon and
    the mean gives each scenario equal importance.
    """

    scenarios: Mapping[str, YardScenario]
    parameters: FeatureScoredParameters = field(default_factory=FeatureScoredParameters)
    weight_space: FeatureWeightSpace = field(default_factory=FeatureWeightSpace)
    objective: ObjectiveParameters = field(default_factory=ObjectiveParameters)
    kind: str = field(default="policy_weights", init=False)

    def __post_init__(self):
        scenarios = dict(self.scenarios)
        if not scenarios or any(not isinstance(k, str) or not k for k in scenarios):
            raise ValueError("Provide at least one scenario with a nonempty ID")
        if any(not isinstance(v, YardScenario) for v in scenarios.values()):
            raise ValueError("Every scenario must be a YardScenario")
        if self.weight_space.unit_dimension == 0:
            raise ValueError("The weight space needs at least two trainable weights")
        if self.parameters.feature_version == 2 and (
            "bay_release" in self.weight_space.trainable_weights
        ):
            raise ValueError("Feature version 2 cannot train the bay_release weight")
        object.__setattr__(self, "scenarios", scenarios)
        baseline = self.weight_space.to_unit_coordinates(self.parameters.weights)
        names = self.weight_space.trainable_weights
        object.__setattr__(
            self,
            "_variables",
            tuple(
                DesignVariable(f"stick_{name}", 0.0, 1.0, value)
                for name, value in zip(names, baseline, strict=False)
            ),
        )

    @property
    def variables(self) -> tuple[DesignVariable, ...]:
        return self._variables

    @property
    def constraint_count(self) -> int:
        return 0

    def policy_parameters(self, x) -> FeatureScoredParameters:
        """Runtime policy parameters for a design vector."""
        return replace(self.parameters, weights=self.weight_space.from_unit_coordinates(x))

    def evaluate(self, x) -> Evaluation:
        parameters = self.policy_parameters(x)
        scores = {}
        for scenario_id, scenario in self.scenarios.items():
            result = run_yard(scenario, FeatureScoredPolicy(parameters), record="summary")
            scores[scenario_id] = evaluate_objective(result, self.objective)
        return Evaluation(
            fmean(score.total for score in scores.values()),
            details={
                "weights": asdict(parameters.weights),
                "scenarios": {
                    k: {"objective": score.total, **asdict(score)} for k, score in scores.items()
                },
            },
            simulations=len(scores),
        )

    def describe(self, x) -> dict:
        return {"weights": asdict(self.weight_space.from_unit_coordinates(x))}

    def metadata(self) -> dict:
        return {
            "kind": self.kind,
            "scenarios": {
                k: [asdict(source) for source in v.configuration_sources]
                for k, v in self.scenarios.items()
            },
            "weight_space": self.weight_space.metadata(),
            "policy_parameters": asdict(self.parameters),
            "objective": asdict(self.objective),
        }
