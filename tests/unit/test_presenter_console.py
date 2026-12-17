"""v2.1 Presenter console, Qt-free rules: badge, slide jump, timer readout, output names, scenes."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import application.presenter_view as pv
from application.presenter_view import (
    ShowSnapshot,
    badge_for,
    parse_slide_jump,
    slide_picture_peek,
    timer_readout,
)
from application.projector_names import OutputInfo, name_outputs
from application.teaching_scenes import BUILT_IN_SCENES, Scene, active_scene, load_scenes
from contracts.view_states import PresentationViewState, TimerState


def test_current_peek_is_gone_and_the_slide_picture_is_only_a_named_fallback() -> None:
    # 2.1 item 1: "Current slide" lied while the projector showed code. The function that
    # produced it is renamed to say what it is: a picture of the slide, not the projector.
    assert not hasattr(pv, "current_peek")
    st = PresentationViewState(deck_name="d", slide_index=2, slide_count=4, step_index=1, step_count=2)
    assert slide_picture_peek(st).caption == "Slide 2 of 4 · build 1 of 2"
    assert slide_picture_peek(PresentationViewState()) is None


def test_badge_fixed_unless_follow_me() -> None:
    assert badge_for("follow") == "following"
    assert badge_for("") == "following"  # unset = the default "follow" setting
    for src in ("slides", "code", "code_output", "output", "whiteboard", "image", "slides_code"):
        assert badge_for(src) == "fixed"


@pytest.mark.parametrize(
    "typed,count,expected",
    [("7", 30, 7), ("25", 30, 25), ("025", 30, 25), ("31", 30, None), ("0", 30, None),
     ("", 30, None), ("x", 30, None), ("12345", 99999, None)],
)
def test_parse_slide_jump(typed: str, count: int, expected) -> None:
    assert parse_slide_jump(typed, count) == expected


def test_timer_readout_elapsed_remaining_target() -> None:
    r = timer_readout(TimerState(elapsed_s=12 * 60 + 3))
    assert (r.elapsed, r.remaining, r.target, r.over) == ("12:03", None, None, False)
    r = timer_readout(TimerState(elapsed_s=10 * 60, target_s=50 * 60))
    assert (r.elapsed, r.remaining, r.target, r.over) == ("10:00", "40:00", "50:00", False)
    r = timer_readout(TimerState(elapsed_s=52 * 60, target_s=50 * 60))
    assert (r.remaining, r.over) == ("02:00", True)


def test_show_snapshot_is_plain_data() -> None:
    snap = ShowSnapshot(source="code_output", mode="app", slide=12, step=1)
    assert snap == ShowSnapshot("code_output", "app", 12, 1)


# -- output names: the projector is named by its connector, never "Primary"

def test_outputs_are_named_by_connector_and_numbered_per_kind() -> None:
    names = name_outputs([
        OutputInfo("\\\\.\\DISPLAY1", 0x80000000, "Chimei Innolux"),  # internal panel
        OutputInfo("\\\\.\\DISPLAY2", 5, "EPSON PJ"),  # HDMI
        OutputInfo("\\\\.\\DISPLAY3", 5, ""),  # a second HDMI
        OutputInfo("\\\\.\\DISPLAY4", 10, "DELL"),  # DisplayPort
        OutputInfo("\\\\.\\DISPLAY5", 0, ""),  # VGA (HD15)
        OutputInfo("\\\\.\\DISPLAY6", 15, ""),  # Miracast
        OutputInfo("\\\\.\\DISPLAY7", 16, "spacedesk"),  # indirect display driver
        OutputInfo("\\\\.\\DISPLAY8", -1, ""),  # unknown, no name
    ])
    assert names["\\\\.\\DISPLAY1"] == "Built-in display"
    assert names["\\\\.\\DISPLAY2"] == "HDMI-1"
    assert names["\\\\.\\DISPLAY3"] == "HDMI-2"
    assert names["\\\\.\\DISPLAY4"] == "DisplayPort-1"
    assert names["\\\\.\\DISPLAY5"] == "VGA-1"
    assert names["\\\\.\\DISPLAY6"] == "Wireless-1"
    assert names["\\\\.\\DISPLAY7"] == "spacedesk"
    assert names["\\\\.\\DISPLAY8"] == "Screen 8"
    assert not any("Primary" in n for n in names.values())


# -- Teaching Scenes

def test_built_in_scenes_are_the_four_from_section_3_1_9() -> None:
    assert [(s.id, s.projector, s.laptop) for s in BUILT_IN_SCENES] == [
        ("explain", "slides", "slides"),
        ("show_code", "slides_code", "code"),
        ("run_it", "code_output", "app"),
        ("board", "whiteboard", "app"),
    ]
    assert load_scenes() == BUILT_IN_SCENES  # resources/presenter/scenes.json holds the same


def test_scenes_json_is_validated(tmp_path: Path) -> None:
    good = tmp_path / "s.json"
    good.write_text(json.dumps({"version": 1, "scenes": [
        {"id": "explain", "projector": "slides", "laptop": "slides"},
        {"id": "bad", "projector": "nonsense", "laptop": "slides"},
        {"id": "bad2", "projector": "code", "laptop": "nowhere"},
    ]}), encoding="utf-8")
    assert load_scenes(good) == (Scene("explain", "slides", "slides"),)
    broken = tmp_path / "b.json"
    broken.write_text("{not json", encoding="utf-8")
    assert load_scenes(broken) == BUILT_IN_SCENES
    assert load_scenes(tmp_path / "missing.json") == BUILT_IN_SCENES


def test_active_scene_is_the_one_matching_both_screens() -> None:
    assert active_scene(BUILT_IN_SCENES, "slides_code", "code") == "show_code"
    assert active_scene(BUILT_IN_SCENES, "slides_code", "app") is None
    assert active_scene(BUILT_IN_SCENES, "follow", "slides") is None  # Follow me is no scene
