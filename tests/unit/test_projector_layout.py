from __future__ import annotations

from application.projector_layout import (
    FOLLOW,
    PROJECTOR_SOURCES,
    next_source,
    normalize_source,
    resolve_layout,
)
from contracts.enums import FocusZone, WorkbenchMode
from contracts.settings_schema import SETTINGS_TABLE


def _layout(setting, zone=None, mode=WorkbenchMode.CODE, has_slides=True):
    return resolve_layout(setting, zone=zone, workbench_mode=mode, has_slides=has_slides)


def test_setting_choices_match_the_sources() -> None:
    spec = next(s for s in SETTINGS_TABLE if s.key == "display.projector_source")
    assert tuple(spec.choices) == PROJECTOR_SOURCES
    assert spec.default == FOLLOW


def test_follow_me_tracks_the_surface_in_use() -> None:
    assert _layout(FOLLOW, FocusZone.STAGE).source == "slides"
    assert _layout(FOLLOW, FocusZone.WORKBENCH, WorkbenchMode.CODE).mirror == "code"
    assert _layout(FOLLOW, FocusZone.WORKBENCH, WorkbenchMode.BOARD).mirror == "whiteboard"
    assert _layout(FOLLOW, FocusZone.WORKBENCH, WorkbenchMode.IMAGE).mirror == "image"
    assert _layout(FOLLOW, FocusZone.BOTTOM_PANEL).mirror == "code_output"


def test_speaker_notes_are_never_projected() -> None:
    lay = _layout(FOLLOW, FocusZone.WORKBENCH, WorkbenchMode.NOTES)
    assert lay.source == "slides" and lay.mirror is None
    lay = _layout(FOLLOW, FocusZone.WORKBENCH, WorkbenchMode.NOTES, has_slides=False)
    assert lay.mirror == "code"


def test_split_layouts_have_both_regions() -> None:
    lay = _layout("slides_code")
    assert lay.slides and lay.mirror == "code" and lay.split
    lay = _layout("slides_whiteboard")
    assert lay.slides and lay.mirror == "whiteboard"
    assert not _layout("slides").split


def test_without_a_deck_slide_layouts_drop_the_empty_slide_frame() -> None:
    assert _layout("slides", has_slides=False).source == "code"
    lay = _layout("slides_whiteboard", has_slides=False)
    assert not lay.slides and lay.mirror == "whiteboard"


def test_next_source_cycles_and_bad_values_become_follow() -> None:
    seen = [FOLLOW]
    for _ in range(len(PROJECTOR_SOURCES)):
        seen.append(next_source(seen[-1]))
    assert seen[-1] == FOLLOW and set(seen) == set(PROJECTOR_SOURCES)
    assert normalize_source("nonsense") == FOLLOW
    assert normalize_source(None) == FOLLOW


def test_output_only_has_no_slides_and_its_own_surface() -> None:
    lay = _layout("output")
    assert lay.source == "output" and not lay.slides and lay.mirror == "output"
    assert _layout("output", has_slides=False).mirror == "output"
    assert next_source("code_output") == "output"
