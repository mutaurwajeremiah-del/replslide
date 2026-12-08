"""Bullet builds, generated-deck completeness, run metrics formatting and stage reveal."""
from __future__ import annotations

import zipfile

import pytest

pytest.importorskip("PySide6")

from application.workspace_controller import write_minimal_pptx
from contracts.enums import BackendMode, SessionState
from contracts.view_states import PresentationViewState, SlideSummary
from core.units import format_bytes, format_duration
from infrastructure.powerpoint.static_backend import StdlibOutlineBackend


def _deck(tmp_path):
    return write_minimal_pptx(
        tmp_path / "builds.pptx",
        [("Intro", ("a", "b"), "n1"), ("Builds", ("one", "two", "three"), "n2")],
        bullet_builds=True,
    )


def test_generated_deck_has_parts_powerpoint_requires(tmp_path) -> None:
    with zipfile.ZipFile(_deck(tmp_path)) as zf:
        names = set(zf.namelist())
        assert {"ppt/theme/theme1.xml", "ppt/theme/theme2.xml", "ppt/notesMasters/notesMaster1.xml"} <= names
        assert "ppt/notesSlides/_rels/notesSlide1.xml.rels" in names
        assert "notesMasterIdLst" in zf.read("ppt/presentation.xml").decode("utf-8")
        assert "theme1.xml" in zf.read("ppt/slideMasters/_rels/slideMaster1.xml.rels").decode("utf-8")
        slide2 = zf.read("ppt/slides/slide2.xml").decode("utf-8")
        assert slide2.count('nodeType="clickEffect"') == 3
        assert "<p:fade/>" in slide2


def test_outline_backend_steps_through_bullet_builds(tmp_path) -> None:
    backend = StdlibOutlineBackend()
    backend.open_deck(_deck(tmp_path))
    backend.start_show(from_slide=None, windowed=True)
    trail = []
    for step in range(5):
        if step:
            backend.next()
        snap = backend.read_state()
        trail.append((snap.slide, snap.click_index, snap.click_count))
    assert trail == [(1, 0, 0), (2, 0, 3), (2, 1, 3), (2, 2, 3), (2, 3, 3)]
    backend.previous()  # un-builds the last bullet before leaving the slide
    snap = backend.read_state()
    assert (snap.slide, snap.click_index) == (2, 2)


def test_units_formatting() -> None:
    assert format_bytes(812 * 1024) == "812 KB"
    assert format_bytes(int(3.4 * 1024 * 1024)) == "3.4 MB"
    assert format_duration(0.0124) == "12.4 ms"
    assert format_duration(1.234) == "1.23 s"


def test_stage_reveals_bullets_by_step_and_animates_new_one(app) -> None:
    from ui.panes.stage_pane import _StageCanvas

    canvas = _StageCanvas()
    canvas.resize(640, 360)
    canvas.show()
    slides = (SlideSummary(1, "Builds", ("one", "two", "three"), "", build_steps=3),)
    base = dict(
        deck_name="d.pptx", slides=slides, slide_index=1, slide_count=1,
        backend_mode=BackendMode.OUTLINE_ONLY, session_state=SessionState.RUNNING, step_count=3,
    )
    canvas.apply_state(PresentationViewState(step_index=0, **base))
    assert canvas.visible_bullet_count() == 0
    canvas.apply_state(PresentationViewState(step_index=1, **base))
    assert canvas.visible_bullet_count() == 1
    assert canvas._build_from == 0 and canvas._build_t < 1.0  # the reveal is animating
    canvas.set_reduced_motion(True)
    assert canvas._build_t == 1.0
    canvas.apply_state(PresentationViewState(step_index=3, **base))
    assert canvas.visible_bullet_count() == 3 and canvas._build_t == 1.0  # no motion when reduced
    # Unknown step info shows every bullet.
    canvas.apply_state(PresentationViewState(step_index=None, **{**base, "step_count": None}))
    assert canvas.visible_bullet_count() == 3
    canvas.close()
