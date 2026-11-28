"""Registry of built-in policies for the CLI, desktop sessions, configs, and optimization.

Adding a policy means adding one ``PolicySpec`` here (and, if it has a parameter
file, a loader for its parameter type in ``config.policy``).
"""

from collections.abc import Callable
from dataclasses import dataclass

from mill_yard.policies.feature_scored import FeatureScoredParameters, FeatureScoredPolicy
from mill_yard.policies.fifo import FifoParameters, FifoPolicy
from mill_yard.policies.human_controlled import HumanControlledPolicy, TerminalHumanPolicy
from mill_yard.policies.queue_first import EmptyQueueFirstPolicy, LongestQueueFirstPolicy
from mill_yard.policies.random import RandomPolicy
from mill_yard.policies.scored import ScoredParameters, ScoredPolicy
from mill_yard.policies.threshold import ThresholdPolicy


@dataclass(frozen=True)
class PolicySpec:
    """How to build one named policy and which parameter type it accepts.

    ``build(parameters, seed, terminal)`` receives parameters of
    ``parameters_type`` or None for the defaults. ``operator`` marks the FIFO
    family that shares FifoParameters; ``automated`` is False for human control.
    """

    name: str
    build: Callable
    parameters_type: type | None = None
    operator: bool = False
    automated: bool = True


def _human(parameters, seed, terminal):
    return TerminalHumanPolicy() if terminal else HumanControlledPolicy()


# Order is the order shown in CLI choices and GUI menus.
POLICIES = {
    spec.name: spec
    for spec in (
        PolicySpec("threshold", lambda p, seed, terminal: ThresholdPolicy()),
        PolicySpec("random", lambda p, seed, terminal: RandomPolicy(seed)),
        PolicySpec("scored", lambda p, seed, terminal: ScoredPolicy(p), ScoredParameters),
        PolicySpec("human", _human, automated=False),
        PolicySpec(
            "feature-scored",
            lambda p, seed, terminal: FeatureScoredPolicy(p),
            FeatureScoredParameters,
        ),
        PolicySpec("fifo", lambda p, seed, terminal: FifoPolicy(p), FifoParameters, True),
        PolicySpec(
            "empty-queue-first",
            lambda p, seed, terminal: EmptyQueueFirstPolicy(p),
            FifoParameters,
            True,
        ),
        PolicySpec(
            "longest-queue-first",
            lambda p, seed, terminal: LongestQueueFirstPolicy(p),
            FifoParameters,
            True,
        ),
    )
}
POLICY_NAMES = tuple(POLICIES)
OPERATOR_POLICY_NAMES = tuple(name for name, spec in POLICIES.items() if spec.operator)
AUTOMATED_POLICY_NAMES = tuple(name for name, spec in POLICIES.items() if spec.automated)


def policy_spec(name) -> PolicySpec:
    try:
        return POLICIES[name]
    except KeyError:
        raise ValueError(f"Unknown policy: {name}") from None


def create_policy(name, *, seed=0, parameters=None, terminal=False):
    """Create a fresh policy; parameters of another policy's type are ignored.

    GUI policy switches pass the current parameters along, so a mismatched type
    means "use this policy's defaults".
    """
    spec = policy_spec(name)
    if spec.parameters_type is None or not isinstance(parameters, spec.parameters_type):
        parameters = None
    return spec.build(parameters, seed, terminal)
