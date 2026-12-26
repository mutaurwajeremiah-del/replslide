"""A0: presenter names come from one module, word for word as the v2.x Build File section 3.0."""
from __future__ import annotations

from pathlib import Path

import ui.labels
from application.projector_layout import PROJECTOR_SOURCES, SOURCE_LABELS
from ui.labels import presenter as L

_INIT_LINE = '"""User-facing names, one module per area. Source: v2.x Build File section 3.0."""'


def test_package_init_is_the_one_shared_line() -> None:
    text = Path(ui.labels.__file__).read_text(encoding="utf-8")
    assert text.strip() == _INIT_LINE  # identical in all three lanes, so it merges cleanly


def test_projector_and_laptop_choices_match_section_3_0() -> None:
    assert L.STUDENTS_SEE == "Students see"
    assert L.MY_SCREEN == "My screen"
    assert list(L.STUDENTS_SEE_CHOICES.values()) == [
        "Follow me", "Slides", "Code", "Code and output", "Output",
        "Whiteboard", "Picture", "Slides and code", "Slides and whiteboard",
    ]
    assert tuple(L.STUDENTS_SEE_CHOICES) == PROJECTOR_SOURCES
    assert L.STUDENTS_SEE_CHOICES == SOURCE_LABELS  # the projector's own menu says the same
    assert list(L.MY_SCREEN_CHOICES.values()) == ["Presenter View", "Whole app", "Code only"]
    assert L.students_see("Slides") == "Students see: Slides"
    assert L.my_screen("Code only") == "My screen: Code only"


def test_badge_heading_scenes_activities_buttons() -> None:
    assert (L.FOLLOWING_YOU, L.FIXED) == ("Following you", "Fixed")
    assert L.preview_heading("HDMI-1") == "Students see now - Projector (HDMI-1)"
    assert [s for s in L.SCENES.values()] == ["Explain", "Show code", "Run it", "Board"]
    assert [a for a in L.ACTIVITIES.values()] == ["Poll", "Pause and predict"]
    assert L.BACK_TO_SLIDES == "Back to slides"
    assert L.run_cue("Run bubble sort") == "Run cue: Run bubble sort"
    assert (L.END_SHOW, L.KEEP_PRESENTING) == ("End show", "Keep presenting")
    assert L.SHOW_ON_LAPTOP == "Show on laptop"
    assert L.PROJECTOR_DISCONNECTED == "Projector disconnected. Your screen is still working."
    assert L.projector_chip("HDMI-1") == "Projector: HDMI-1, connected"


def test_no_banned_words() -> None:
    """Never "Primary", "Shows:", "Control:", "Apply Cue" or "Confirm End Show" (sections 2.1, 3.0)."""
    texts = [v for k, v in vars(L).items() if k.isupper() and isinstance(v, str)]
    texts += [v for k, v in vars(L).items() if k.isupper() and isinstance(v, dict) for v in v.values()]
    for t in texts:
        for banned in ("Primary", "Shows:", "Control:", "Apply Cue", "Confirm End Show"):
            assert banned not in t, (banned, t)
