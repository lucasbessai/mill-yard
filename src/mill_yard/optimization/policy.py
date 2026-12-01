"""Dispatch-policy parameters as an optimization subsystem."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from math import inf
from statistics import fmean

from mill_yard.evaluations.objective import ObjectiveParameters, RelativeObjective
from mill_yard.evaluations.runs import PolicyRun
from mill_yard.model.scenario import YardScenario
from mill_yard.optimization.problem import Evaluation, check_seeds, evaluate_serially
from mill_yard.optimization.weight_space import FeatureWeightSpace
from mill_yard.policies.factory import policy_spec
from mill_yard.policies.feature_scored import FeatureScoredParameters


@dataclass(frozen=True)
class PolicyParameterProblem:
    """Minimize one parameter set's mean objective across scenarios and seeds.

    ``space`` (a ParameterSpace) turns the design vector into runtime parameters
    around ``parameters``, which also supplies every fixed value and the
    baseline. Feature-scored defaults to the four-weight FeatureWeightSpace;
    other parameterized policies need an explicit space (usually FieldSpace).
    Each scenario and seed counts equally in the mean. A fixed seed list gives
    every design the same random numbers. ``objective`` may be fixed-reference
    (``ObjectiveParameters``) or baseline-relative (``RelativeObjective``, keyed
    by scenario ID); jobs record raw totals and ``reduce`` scores them.
    """

    scenarios: Mapping[str, YardScenario]
    policy: str = "feature-scored"
    parameters: object = None
    space: object = None
    objective: ObjectiveParameters | RelativeObjective = field(default_factory=ObjectiveParameters)
    seeds: tuple[int, ...] = (0,)
    kind: str = field(default="policy_parameters", init=False)

    def __post_init__(self):
        scenarios = dict(self.scenarios)
        if not scenarios or any(not isinstance(k, str) or not k for k in scenarios):
            raise ValueError("Provide at least one scenario with a nonempty ID")
        if any(not isinstance(v, YardScenario) for v in scenarios.values()):
            raise ValueError("Every scenario must be a YardScenario")
        spec = policy_spec(self.policy)
        if not spec.automated or spec.parameters_type is None:
            raise ValueError(f"Policy {self.policy} has no parameters to optimize")
        parameters = self.parameters or spec.parameters_type()
        if not isinstance(parameters, spec.parameters_type):
            raise ValueError(f"{self.policy} needs {spec.parameters_type.__name__}")
        space = self.space
        if space is None:
            if spec.parameters_type is not FeatureScoredParameters:
                raise ValueError(f"Choose the {self.policy} parameters to optimize")
            space = FeatureWeightSpace()
        if isinstance(space, FeatureWeightSpace) and spec.parameters_type is not (
            FeatureScoredParameters
        ):
            raise ValueError("A feature weight space applies only to feature-scored")
        object.__setattr__(self, "scenarios", scenarios)
        object.__setattr__(self, "parameters", parameters)
        object.__setattr__(self, "space", space)
        object.__setattr__(self, "seeds", check_seeds(self.seeds))
        object.__setattr__(self, "_variables", space.variables(parameters))

    @property
    def variables(self):
        return self._variables

    @property
    def constraint_count(self) -> int:
        return self.space.constraint_count

    def policy_parameters(self, x):
        """Runtime parameters for a design vector (ValueError if the space rejects it)."""
        return self.space.decode(tuple(x), self.parameters)

    def jobs(self, x) -> list[PolicyRun]:
        try:
            parameters = self.policy_parameters(x)
        except ValueError:
            return []  # Rejected by the parameter class: reported as infeasible.
        return [
            PolicyRun(scenario, self.policy, parameters, seed)
            for scenario in self.scenarios.values()
            for seed in self.seeds
        ]

    def reduce(self, x, outcomes) -> Evaluation:
        if not outcomes:
            return Evaluation(inf, (1.0,) * self.constraint_count, {"valid": False})
        per_scenario, totals = {}, []
        for index, scenario_id in enumerate(self.scenarios):
            group = outcomes[index * len(self.seeds) : (index + 1) * len(self.seeds)]
            scores = [self.objective.rescore(o.score, scenario_id) for o in group]
            totals.extend(s.total for s in scores)
            per_scenario[scenario_id] = {
                "objective": fmean(s.total for s in scores),
                **{name: fmean(getattr(s, name) for s in scores) for name in asdict(scores[0])},
                "unfinished_trucks": fmean(o.unfinished_trucks for o in group),
            }
        raw = ("truck_wait_minutes", "travel_metres", "shortfall_tonnes", "unfinished_trucks")
        return Evaluation(
            fmean(totals),
            (0.0,) * self.constraint_count,
            {
                "valid": True,
                **self.describe(x),
                **{name: fmean(v[name] for v in per_scenario.values()) for name in raw},
                "scenarios": per_scenario,
            },
            simulations=len(outcomes),
        )

    def evaluate(self, x) -> Evaluation:
        return evaluate_serially(self, x)

    def describe(self, x) -> dict:
        return self.space.describe(tuple(x), self.parameters)

    def baseline_scenarios(self) -> dict[str, YardScenario]:
        """Scenarios do not depend on policy parameters."""
        return dict(self.scenarios)

    def with_objective(self, objective) -> "PolicyParameterProblem":
        return replace(self, objective=objective)

    def with_scenarios(self, scenarios) -> "PolicyParameterProblem":
        """The same parameters on other days (for example, held-out validation days)."""
        return replace(self, scenarios=scenarios)

    def metadata(self) -> dict:
        return {
            "kind": self.kind,
            "policy": self.policy,
            "scenarios": {
                k: [asdict(source) for source in v.configuration_sources]
                for k, v in self.scenarios.items()
            },
            "seeds": list(self.seeds),
            "space": self.space.metadata(),
            "policy_parameters": asdict(self.parameters),
            "objective": asdict(self.objective),
        }
