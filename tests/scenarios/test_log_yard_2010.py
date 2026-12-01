"""Truck arrivals sampled from the 2010 Quebec log yard data."""

import importlib.util
from pathlib import Path
from statistics import mean

import pytest

from mill_yard.config.loader import load_truck_schedule
from mill_yard.scenarios.log_yard_2010 import (
    DIRT_INTERARRIVAL,
    FLATBED,
    burr_quantile,
    empirical_mean,
    empirical_quantile,
    expected_trucks,
    sample_arrivals,
)

ROOT = Path(__file__).resolve().parents[2]


def _generator():
    path = ROOT / "scripts/generate_log_yard_schedules.py"
    spec = importlib.util.spec_from_file_location("generate_log_yard_schedules", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_samples_are_deterministic_sorted_and_area_tagged():
    first, second = sample_arrivals(7), sample_arrivals(7)
    assert first == second
    assert first != sample_arrivals(8)
    times = [a.time for a in first.arrivals]
    assert times == sorted(times)
    assert all(0 <= t < 840 for t in times)
    assert len({a.id for a in first.arrivals}) == len(first.arrivals)
    assert {a.area_id for a in first.arrivals} <= {"west", "north", "scale"}
    assert {a.id.rstrip("0123456789") for a in first.arrivals} <= {"std", "hvy", "lt"}


def test_daily_volume_matches_the_papers_reference_week():
    # 481 trucks in the paper's 7-day reference week: about 69 per day.
    counts = [len(sample_arrivals(seed).arrivals) for seed in range(60)]
    assert 62 < mean(counts) < 75
    assert expected_trucks() == pytest.approx(66.7, abs=0.5)
    peak = [len(sample_arrivals(seed, intensity=2.1).arrivals) for seed in range(30)]
    assert 125 < mean(peak) < 155  # "up to 140 log trucks per day"


def test_arrival_window_and_intensity_bound_the_sample():
    schedule = sample_arrivals(3, horizon=840, arrival_window=600)
    assert schedule.horizon == 840
    assert max(a.time for a in schedule.arrivals) < 600
    with pytest.raises(ValueError, match="intensity"):
        sample_arrivals(3, intensity=0)


def test_distribution_helpers():
    assert empirical_quantile(FLATBED, 0.0) == 22  # Initial mass at the first point.
    assert empirical_quantile(FLATBED, 1.0) == 35
    assert empirical_quantile(((0, 0.0), (10, 1.0)), 0.25) == pytest.approx(2.5)
    assert empirical_mean(((0, 0.0), (10, 1.0))) == pytest.approx(5)
    assert empirical_mean(DIRT_INTERARRIVAL) == pytest.approx(26.1, abs=0.1)
    # Burr XII median: scale * (2^(1/k) - 1)^(1/alpha), about 37.8 t here.
    assert burr_quantile(0.5, 4.16, 13.12, 42.99) == pytest.approx(37.8, abs=0.1)


@pytest.mark.parametrize("day", _generator().DEFAULT_DAYS, ids=lambda d: d[0])
def test_checked_in_schedules_match_the_generator(day):
    pattern, seed, horizon, intensity, _ = day
    expected = sample_arrivals(seed, horizon=horizon, intensity=intensity)
    name = f"3areas_quebec__{len(expected.arrivals):03d}trucks_{pattern}_{horizon:03.0f}min"
    loaded = load_truck_schedule(ROOT / f"configs/truck_schedules/{name}.yaml")
    assert loaded.horizon == expected.horizon
    assert loaded.arrivals == expected.arrivals
