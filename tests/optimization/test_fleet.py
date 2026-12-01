"""Loader fleets: catalogue, recomposition, inner problems, and studies."""

from dataclasses import replace
from pathlib import Path

import pytest

from mill_yard.config.fleet import load_fleet_study
from mill_yard.model.configuration import (
    InfeedDesign,
    InitialConditions,
    InitialStock,
    LoaderDesign,
    LoaderStart,
    PileDesign,
    ScheduledArrival,
    TruckSchedule,
    YardDesign,
    compose_scenario,
)
from mill_yard.model.scenario import StopSpec
from mill_yard.model.types import Point
from mill_yard.optimization.fleet import (
    FleetCatalogue,
    FleetStudy,
    LoaderType,
    decompose,
    problem_with_fleet,
    scenario_with_fleet,
)
from mill_yard.optimization.layout import LayoutProblem, MovableAsset
from mill_yard.optimization.policy import PolicyParameterProblem
from mill_yard.optimization.problem import with_relative_objective
from mill_yard.optimization.solve import SolverSettings

ROOT = Path(__file__).resolve().parents[2]


def catalogue(**kwargs):
    heavy = LoaderType("heavy", 10, 50, 5, 5, (Point(0, 0), Point(10, 0), Point(20, 0)), 1.5)
    light = LoaderType("light", 5, 80, 4, 4, (Point(0, 10),), kwargs.get("light_cost", 1.0))
    return FleetCatalogue((heavy, light))


@pytest.fixture
def layout():
    yard = YardDesign(
        stops=(StopSpec("bay", Point(0, 0), 2),),
        piles=(PileDesign("p1", Point(50, 0), 200), PileDesign("p2", Point(50, 40), 200)),
        infeeds=(InfeedDesign("mill", Point(100, 0), 50, 1, 10, 30, 2),),
        loaders=(LoaderDesign("l1", 10, 50, 5, 5),),
    )
    schedule = TruckSchedule(60, tuple(ScheduledArrival(t, 20, f"t{t}") for t in (0, 10, 20, 30)))
    initial = InitialConditions(
        piles=(InitialStock("p1", 40),),
        infeeds=(InitialStock("mill", 20),),
        loaders=(LoaderStart("l1", Point(0, 0)),),
    )
    return LayoutProblem(
        yard, schedule, initial, (MovableAsset("pile", "p1", (0, 150), (-50, 50)),), min_spacing=10
    )


def test_fleets_are_counts_in_catalogue_order():
    fleet = catalogue().fleet({"light": 1, "heavy": 2})
    assert fleet.counts == (("heavy", 2), ("light", 1))
    assert (fleet.label, fleet.size) == ("heavy2+light1", 3)
    assert catalogue().cost(fleet) == pytest.approx(4.0)
    assert catalogue(light_cost=None).cost(fleet) is None
    assert catalogue(light_cost=None).cost(catalogue().fleet({"heavy": 1})) == 1.5


@pytest.mark.parametrize(
    ("counts", "message"),
    [
        ({"medium": 1}, "Unknown"),
        ({"light": 2}, "parking"),
        ({"heavy": 0}, "at least one"),
        ({"heavy": 1.5}, "nonnegative integer"),
    ],
)
def test_invalid_fleets_are_rejected(counts, message):
    with pytest.raises(ValueError, match=message):
        catalogue().fleet(counts)


def test_loader_types_validate_their_names_and_costs():
    with pytest.raises(ValueError, match="underscore"):
        LoaderType("big_one", 10, 50, 5, 5, (Point(0, 0),))
    with pytest.raises(ValueError, match="relative_cost"):
        LoaderType("big", 10, 50, 5, 5, (Point(0, 0),), 0)
    with pytest.raises(ValueError, match="parking"):
        LoaderType("big", 10, 50, 5, 5, ())


def test_grid_enumerates_ranges_then_extra_fleets_without_duplicates():
    fleets = catalogue().grid({"heavy": (0, 2), "light": (0, 1)}, [{"heavy": 1}, {"heavy": 3}])
    assert [f.label for f in fleets] == [
        "light1",
        "heavy1",
        "heavy1+light1",
        "heavy2",
        "heavy2+light1",
        "heavy3",
    ]
    with pytest.raises(ValueError, match="low <= high"):
        catalogue().grid({"heavy": (2, 1)})


def test_loaders_are_named_by_type_and_park_by_index():
    loaders, starts = catalogue().loaders(catalogue().fleet({"heavy": 2, "light": 1}))
    assert [x.id for x in loaders] == ["heavy_1", "heavy_2", "light_1"]
    assert [s.location for s in starts] == [Point(0, 0), Point(10, 0), Point(0, 10)]
    assert loaders[2].speed == 80


def test_decompose_and_recompose_is_lossless(tiny_yard, multi_area_yard):
    for scenario in (tiny_yard, multi_area_yard):
        yard, schedule, initial = decompose(scenario)
        composed = compose_scenario(
            yard,
            schedule,
            initial,
            wake_mode=scenario.wake_mode,
            wake_interval=scenario.wake_interval,
        )
        assert composed == scenario


def test_scenario_with_fleet_only_replaces_loaders(multi_area_yard):
    fleet = catalogue().fleet({"heavy": 3})
    changed = scenario_with_fleet(multi_area_yard, catalogue(), fleet)
    assert [x.id for x in changed.loaders] == ["heavy_1", "heavy_2", "heavy_3"]
    assert replace(changed, loaders=multi_area_yard.loaders) == multi_area_yard


def test_a_matching_fleet_reproduces_the_original_problem(layout):
    same = FleetCatalogue((LoaderType("a", 10, 50, 5, 5, (Point(0, 0),)),))
    rebuilt = problem_with_fleet(layout, same, same.fleet({"a": 1}))
    assert rebuilt.yard.loaders[0].id == "a_1"
    for x in ((50.0, 0.0), (90.0, 30.0)):
        assert rebuilt.evaluate(x).objective == layout.evaluate(x).objective


def test_fleets_keep_the_reference_objective(layout, tiny_yard):
    relative = with_relative_objective(layout, 0.5)
    bigger = problem_with_fleet(relative, catalogue(), catalogue().fleet({"heavy": 2}))
    assert bigger.objective == relative.objective
    assert len(bigger.yard.loaders) == 2
    policy = PolicyParameterProblem({"tiny": tiny_yard})
    rebuilt = problem_with_fleet(policy, catalogue(), catalogue().fleet({"light": 1}))
    assert [x.id for x in rebuilt.scenarios["tiny"].loaders] == ["light_1"]


def test_screening_matches_direct_evaluation_and_worker_count(layout):
    fleets = catalogue().grid({"heavy": (1, 2), "light": (0, 1)})
    results = [
        FleetStudy(layout, catalogue(), fleets, settings=SolverSettings(workers=w)).run()
        for w in (1, 2)
    ]
    assert [r.fleet for r in results[0]] == list(fleets)
    direct = [problem_with_fleet(layout, catalogue(), f).evaluate(layout.baseline) for f in fleets]
    for result in results:
        assert [r.best.objective for r in result] == [e.objective for e in direct]
    row = results[0][0].row(layout)
    assert (row["fleet"], row["heavy"], row["light"], row["loaders"]) == ("heavy1", 1, 0, 1)


def test_optimize_mode_solves_each_fleet(layout):
    fleets = catalogue().grid({"heavy": (1, 2)})
    settings = SolverSettings(method="coordinate", budget=5)
    results = FleetStudy(layout, catalogue(), fleets, "optimize", settings).run()
    assert all(r.result is not None and r.result.evaluations <= 5 for r in results)
    assert all(r.best.rank <= r.baseline.rank for r in results)


def test_study_rejects_bad_settings(layout):
    with pytest.raises(ValueError, match="screen or optimize"):
        FleetStudy(layout, catalogue(), catalogue().grid({"heavy": (1, 1)}), "sweep")
    with pytest.raises(ValueError, match="at least one fleet"):
        FleetStudy(layout, catalogue(), ())


EXPERIMENT = (
    ROOT / "configs/experiments/validation/1area_multi_mill__004trucks_mixed_stock_120min.yaml"
)
PROBLEM = """kind: layout_optimization
schema_version: 1
experiment: EXPERIMENT
assets: [{kind: pile, id: pile-1}]
bounds: {x: [-50, 250], y: [-50, 100]}
objective: {mode: relative, alpha: 0.5}
"""
STUDY = """kind: fleet_study
schema_version: 1
problem: problem.yaml
loader_types:
  - {name: big, capacity: 20, speed: 60, pickup_rate: 5, deposit_rate: 5,
     parking: [{x: 0, y: 0}, {x: 10, y: 0}]}
  - {name: small, capacity: 10, speed: 90, pickup_rate: 4, deposit_rate: 4,
     parking: [{x: 0, y: 10}], relative_cost: 0.6}
grid: {big: [1, 2]}
fleets: [{small: 1}]
"""


def write_study(tmp_path, study=STUDY):
    (tmp_path / "problem.yaml").write_text(
        PROBLEM.replace("EXPERIMENT", EXPERIMENT.as_posix()), encoding="utf-8"
    )
    path = tmp_path / "study.yaml"
    path.write_text(study, encoding="utf-8")
    return path


def test_fleet_study_yaml_builds_the_study(tmp_path):
    config = load_fleet_study(write_study(tmp_path))
    study = config.study
    assert [f.label for f in study.fleets] == ["big1", "big2", "small1"]
    assert study.mode == "screen"
    assert study.catalogue.types[1].relative_cost == 0.6
    assert study.problem.objective.alpha == 0.5
    assert config.problem.source.kind == "layout_optimization"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("grid: {big: [1, 2]}", "grid: {big: [1, 2]}\ntypo: 1"), "unknown fields: typo"),
        (("grid: {big: [1, 2]}", "grid: {big: 1}"), r"\[low, high\]"),
        (("relative_cost: 0.6", "relative_cost: 0.6, colour: red"), "loader type fields"),
        (("grid: {big: [1, 2]}\nfleets: [{small: 1}]", ""), "at least one fleet"),
        (("[{small: 1}]", "[{small: 2}]"), "parking"),
    ],
)
def test_invalid_fleet_studies_are_rejected(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        load_fleet_study(write_study(tmp_path, STUDY.replace(*change)))


@pytest.mark.parametrize(
    "path", sorted((ROOT / "configs/optimization/fleet").glob("*.yaml")), ids=lambda p: p.stem
)
def test_bundled_fleet_studies_load(path):
    study = load_fleet_study(path).study
    labels = [f.label for f in study.fleets]
    assert "heavy2+light1" in labels
    assert all(f.size >= 1 for f in study.fleets)


def test_fleet_command_prints_one_row_per_fleet(tmp_path, capsys):
    from mill_yard.cli import main

    assert main(["fleet", str(write_study(tmp_path)), "--quiet"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].split()[:3] == ["fleet", "loaders", "relative_cost"]
    assert [line.split()[0] for line in lines[1:]] == ["big1", "big2", "small1"]
