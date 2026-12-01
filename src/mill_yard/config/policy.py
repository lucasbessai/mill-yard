"""Strict YAML loading for policy parameters and optimization weight spaces.

Every file declares ``kind`` and ``schema_version: 1`` and is read with the same
duplicate-key-rejecting loader as scenario inputs.
"""

from mill_yard.config.loader import _typed
from mill_yard.optimization.weight_space import FeatureWeightSpace
from mill_yard.policies.factory import policy_spec
from mill_yard.policies.feature_scored import FeatureScoredParameters
from mill_yard.policies.features import FeatureParameters, FeatureWeights
from mill_yard.policies.fifo import FifoParameters
from mill_yard.policies.scored import ScoredParameters


def _load(path, kind, label, build):
    try:
        data, _ = _typed(path, kind)
        return build(data)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"Invalid {label} config {path}: {exc}") from exc


def _feature(data):
    allowed = {"weights", "features", "feature_version", "search", "beam_width"}
    if set(data) - allowed:
        raise ValueError(
            "Feature policy config permits weights, features, feature_version, search, "
            "and beam_width"
        )
    return FeatureScoredParameters(
        weights=FeatureWeights(**data.get("weights", {})),
        features=FeatureParameters(**data.get("features", {})),
        feature_version=data.get("feature_version", 4),
        search=data.get("search", "exhaustive"),
        beam_width=data.get("beam_width", 8),
    )


def load_feature_policy_parameters(path) -> FeatureScoredParameters:
    """Load weights/features, rejecting misspelled fields rather than ignoring them."""
    return _load(path, "feature_scored_policy", "feature policy", _feature)


def load_fifo_policy_parameters(path) -> FifoParameters:
    """Load the FIFO-family baseline rules with strict field validation."""
    return _load(path, "fifo_policy", "FIFO policy", lambda data: FifoParameters(**data))


def load_scored_policy_parameters(path) -> ScoredParameters:
    """Load the original scored policy's weights and reference times."""
    return _load(path, "scored_policy", "scored policy", lambda data: ScoredParameters(**data))


# Parameter type -> file loader; keyed by type so every registered policy that
# shares a parameter type (the FIFO family) shares its file format.
PARAMETER_LOADERS = {
    FeatureScoredParameters: load_feature_policy_parameters,
    FifoParameters: load_fifo_policy_parameters,
    ScoredParameters: load_scored_policy_parameters,
}


def load_policy_parameters(name, path=None):
    """Return runtime parameters for a registered policy and optional YAML file.

    Without a file, parameterized policies get their defaults and the others get
    None, which create_policy treats as the policy's defaults.
    """
    spec = policy_spec(name)
    if spec.parameters_type is None:
        if path is not None:
            raise ValueError(f"Policy {name} does not take a configuration file")
        return None
    if path is None:
        return spec.parameters_type()
    return PARAMETER_LOADERS[spec.parameters_type](path)


def _weight_space(data):
    if set(data) != {"trainable_weights", "fixed_weights"}:
        raise ValueError("Expected trainable_weights and fixed_weights")
    if not isinstance(data["trainable_weights"], list) or not isinstance(
        data["fixed_weights"], dict
    ):
        raise ValueError("Expected a trainable list and fixed mapping")
    return FeatureWeightSpace(**data)


def load_feature_weight_space(path) -> FeatureWeightSpace:
    """Load an optimization search space separately from runtime policy settings."""
    return _load(path, "feature_weight_space", "feature weight space", _weight_space)
