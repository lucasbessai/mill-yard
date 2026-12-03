"""The GIF recorder runs headless and shows the same states as playback."""

from dataclasses import asdict, replace
from functools import partial

import pytest
import yaml
from PIL import Image

from mill_yard.cli import main
from mill_yard.gui.animation import Pane, record_gif
from mill_yard.gui.session import SimulationSession
from mill_yard.model.types import Point
from mill_yard.policies.factory import create_policy
from mill_yard.policies.human_controlled import HumanControlledPolicy
from mill_yard.policies.threshold import ThresholdPolicy


def test_advance_to_places_display_time_exactly_and_caps_at_horizon(multi_area_yard):
    session = SimulationSession(multi_area_yard, ThresholdPolicy, validate=True)
    for time in (0.5, 7.25, 30):
        session.advance_to(time)
        assert session.display_time == pytest.approx(time)
        assert session.simulation.state.time <= time
    session.advance_to(10_000)
    assert session.simulation.finished
    assert session.display_time == multi_area_yard.horizon
    session.close()


def test_advance_to_stops_for_operator_input(tiny_yard):
    session = SimulationSession(tiny_yard, HumanControlledPolicy)
    session.advance_to(5)
    assert session.decision is not None
    assert session.display_time == 0
    session.close()


def test_record_gif_writes_every_frame_and_holds_the_last(multi_area_yard, tmp_path):
    path = tmp_path / "run.gif"
    pane = Pane(multi_area_yard, ThresholdPolicy, "Threshold", "threshold")
    frames = record_gif([pane], path, title="Two areas", end=30, speed=10, fps=2, width=640)
    assert frames == 7  # 0, 5, ..., 30
    with Image.open(path) as image:
        assert image.width == 640
        assert image.n_frames == frames
        image.seek(frames - 1)
        assert image.info["duration"] >= 2000


def test_record_gif_compares_panes_and_marks_moved_piles(multi_area_yard, tmp_path):
    moved = replace(
        multi_area_yard,
        piles=tuple(replace(p, location=Point(p.location.x, 40)) for p in multi_area_yard.piles),
    )
    panes = [
        Pane(multi_area_yard, ThresholdPolicy, "Original", "original"),
        Pane(
            moved,
            partial(create_policy, "longest-queue-first"),
            "Moved pile",
            "moved",
            reference=multi_area_yard,
        ),
    ]
    path = tmp_path / "compare.gif"
    assert record_gif(panes, path, title="Compare", start=10, end=20, speed=10, fps=1) == 2
    with Image.open(path) as image:
        assert image.n_frames == 2


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"start": 5, "end": 5}, "window"),
        ({"speed": 0}, "positive"),
        ({"width": 100}, "width"),
    ],
)
def test_record_gif_rejects_bad_settings(multi_area_yard, tmp_path, options, message):
    pane = Pane(multi_area_yard, ThresholdPolicy, "Threshold", "threshold")
    with pytest.raises(ValueError, match=message):
        record_gif([pane], tmp_path / "x.gif", title="x", **options)


def test_record_gif_needs_an_automated_policy(tiny_yard, tmp_path):
    pane = Pane(tiny_yard, HumanControlledPolicy, "Human", "human")
    with pytest.raises(ValueError, match="automated"):
        record_gif([pane], tmp_path / "x.gif", title="x")


def test_gui_command_records_a_gif_without_a_window(multi_area_yard, tmp_path, capsys):
    scenario = tmp_path / "yard.yaml"
    scenario.write_text(yaml.safe_dump(asdict(multi_area_yard)), encoding="utf-8")
    path = tmp_path / "out.gif"
    arguments = ["gui", str(scenario), "--policy", "fifo", "--gif", str(path)]
    assert main([*arguments, "--gif-window", "0", "20", "--speed", "10", "--gif-fps", "1"]) == 0
    assert "Wrote 3 frames" in capsys.readouterr().out
    with Image.open(path) as image:
        assert image.n_frames == 3


@pytest.mark.parametrize(
    "arguments",
    [
        ["gui", "example.yaml", "--human", "--gif", "out.gif"],
        ["gui", "example.yaml", "--gif-fps", "5"],
    ],
)
def test_gui_gif_options_are_checked(arguments):
    with pytest.raises(SystemExit) as error:
        main(arguments)
    assert error.value.code == 2
