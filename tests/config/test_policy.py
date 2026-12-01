"""Feature policy YAML validation and reproducible defaults."""

from pathlib import Path

import pytest

from mill_yard.config.policy import (
    load_feature_policy_parameters,
    load_fifo_policy_parameters,
    load_policy_parameters,
)
from mill_yard.policies.feature_scored import FeatureScoredParameters
from mill_yard.policies.fifo import FifoParameters

FEATURE_HEADER = "kind: feature_scored_policy\nschema_version: 1\n"
FIFO_HEADER = "kind: fifo_policy\nschema_version: 1\n"


def test_example_feature_configuration_matches_python_defaults():
    path = Path(__file__).resolve().parents[2] / "configs/policies/feature_scored__v4_4weights.yaml"
    assert load_feature_policy_parameters(path) == FeatureScoredParameters()


def test_five_feature_and_legacy_examples_record_distinct_definitions():
    root = Path(__file__).resolve().parents[2] / "configs/policies"
    five = load_feature_policy_parameters(root / "feature_scored__v4_5weights.yaml")
    legacy = load_feature_policy_parameters(root / "legacy/feature_scored__v2_4weights.yaml")
    assert five.feature_version == 4
    assert five.weights.bay_release == 0.2
    assert legacy.feature_version == 2
    assert legacy.weights.bay_release == 0


def test_previous_local_queue_profiles_remain_available():
    root = Path(__file__).resolve().parents[2] / "configs/policies"
    for filename, release in (
        ("legacy/feature_scored__v3_4weights.yaml", 0),
        ("legacy/feature_scored__v3_5weights.yaml", 0.2),
    ):
        p = load_feature_policy_parameters(root / filename)
        assert p.feature_version == 3
        assert p.weights.bay_release == release


@pytest.mark.parametrize(
    "content",
    [
        "[]",
        FEATURE_HEADER + "other: 1",
        FEATURE_HEADER + "features: {typo: 2}",
        FEATURE_HEADER + "weights: {truck: 1}",
        FEATURE_HEADER + "features: {wait_reference: 0}",
        FEATURE_HEADER + "features: []",
        FEATURE_HEADER + "weights: {truck: .nan}",
        FEATURE_HEADER + "bad: [",
        "features: {wait_reference: 10}",  # Missing kind and schema_version.
        FIFO_HEADER + "low_fraction: 0.2",  # Another policy's kind.
        FEATURE_HEADER + "feature_version: 4\nfeature_version: 3",  # Duplicate key.
        FEATURE_HEADER + "search: greedy",
        FEATURE_HEADER + "search: beam\nbeam_width: 0",
    ],
)
def test_invalid_policy_yaml_is_rejected(tmp_path, content):
    path = tmp_path / "policy.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=r"Feature policy|Invalid feature"):
        load_feature_policy_parameters(path)


def test_fifo_example_configuration_matches_python_defaults():
    path = Path(__file__).resolve().parents[2] / "configs/policies/fifo.yaml"
    assert load_fifo_policy_parameters(path) == FifoParameters()


@pytest.mark.parametrize(
    "content",
    [
        "[]",
        FIFO_HEADER + "other: 1",
        FIFO_HEADER + "low_fraction: 0.8",
        FIFO_HEADER + "buffer_cycles: -1",
        FIFO_HEADER + "bad: [",
        "low_fraction: 0.2",  # Missing kind and schema_version.
    ],
)
def test_invalid_fifo_policy_yaml_is_rejected(tmp_path, content):
    path = tmp_path / "fifo.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=r"FIFO|Invalid FIFO"):
        load_fifo_policy_parameters(path)


def test_policy_parameters_follow_the_registry(tmp_path):
    scored = tmp_path / "scored.yaml"
    scored.write_text(
        "kind: scored_policy\nschema_version: 1\ntruck_weight: 3.0\n", encoding="utf-8"
    )
    assert load_policy_parameters("scored", scored).truck_weight == 3.0
    assert load_policy_parameters("longest-queue-first") == FifoParameters()
    assert load_policy_parameters("threshold") is None
    with pytest.raises(ValueError, match="does not take"):
        load_policy_parameters("random", scored)
    with pytest.raises(ValueError, match="Unknown policy"):
        load_policy_parameters("greedy")


def test_every_parameterized_policy_has_a_file_loader():
    from mill_yard.config.policy import PARAMETER_LOADERS
    from mill_yard.policies.factory import POLICIES

    for spec in POLICIES.values():
        if spec.parameters_type is not None:
            assert spec.parameters_type in PARAMETER_LOADERS, spec.name


def test_feature_search_settings_load(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text(FEATURE_HEADER + "search: beam\nbeam_width: 4\n", encoding="utf-8")
    parameters = load_feature_policy_parameters(path)
    assert (parameters.search, parameters.beam_width) == ("beam", 4)
    assert FeatureScoredParameters().search == "exhaustive"
