from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QWidget

from domain.suggestion import Suggestion
from ui.widgets.ghost_text import GhostText, ProvenanceChip


def suggestion() -> Suggestion:
    return Suggestion(
        text="_sorted(items)",
        full="sorted(items)",
        provenance_file=r"refs\sort_ref.c",
        provenance_line=42,
        reason="Matched a function signature in the reference.",
        score=0.9,
        components={"prefix_match": 1.0},
    )


def test_provenance_chip_text_tooltip_visibility_and_accessibility(app) -> None:
    chip = ProvenanceChip()
    assert not chip.isVisible()
    item = suggestion()
    chip.set_suggestion(item)
    assert chip.text() == "ref: sort_ref.c:42"
    assert chip.toolTip() == item.reason
    assert chip.isVisible()
    assert chip.accessibleName() == r"Reference source refs\sort_ref.c line 42"
    chip.set_suggestion(None)
    assert not chip.isVisible()


def test_provenance_chip_click_emits_file_and_line(app) -> None:
    chip = ProvenanceChip()
    item = suggestion()
    received: list[tuple[str, int]] = []
    chip.open_requested.connect(lambda path, line: received.append((path, line)))
    chip.set_suggestion(item)
    chip.click()
    assert received == [(item.provenance_file, item.provenance_line)]


def test_ghost_text_state_can_be_set_and_cleared() -> None:
    ghost = GhostText()
    assert ghost.active is False
    ghost.set("completion", 3, 8)
    assert ghost.active is True
    ghost.clear()
    assert ghost.active is False
