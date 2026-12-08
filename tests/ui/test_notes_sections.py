"""P2-17: '## Slide N' notes sections; Notes follow the Stage; 'Jump to slide N' chip."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from application.notes_sections import heading_line, insert_section, section_at_line, slide_sections
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import WorkbenchMode

NOTES = "# Week 3\nintro\n\n## Slide 2\nLoops.\n```\n## Slide 9 (inside code, ignored)\n```\n### slide 3 — pointers\nDeref.\n"


def test_section_parsing() -> None:
    assert [(s.slide, s.line) for s in slide_sections(NOTES)] == [(2, 3), (3, 8)]
    assert section_at_line(NOTES, 1) is None and section_at_line(NOTES, 4) == 2 and section_at_line(NOTES, 9) == 3
    assert heading_line(NOTES, 3) == 8 and heading_line(NOTES, 9) is None
    text, line = insert_section(NOTES, 1)
    assert line == 3 and text.splitlines()[3] == "## Slide 1"
    assert insert_section(NOTES, 2) == (NOTES, 3)


@pytest.fixture()
def win(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    try:
        yield boot, w
    finally:
        w.close()
        boot.uninstall_crash_hook()


def test_stage_advance_scrolls_notes_and_chip_jumps_back(win) -> None:
    boot, w = win
    nv = w.workbench.notes_view
    w.workbench.set_mode(WorkbenchMode.NOTES)
    nv.set_text("\n".join(["filler"] * 80) + "\n## Slide 2\nTwo\n" + "\n".join(["x"] * 80) + "\n## Slide 3\nThree\n")
    w.stage.canvas.setFocus()
    QApplication.processEvents()
    boot.controller.presentation.goto_slide(3)
    QApplication.processEvents()
    assert nv.caret_section() == 3
    assert nv.editor.verticalScrollBar().value() > 100
    assert not nv.jump_chip.isVisible()

    # Lecturer clicks into the slide-2 section: chip offers to bring the slides along.
    cur = nv.editor.textCursor()
    cur.setPosition(nv.editor.document().findBlockByNumber(81).position())
    nv.editor.setTextCursor(cur)
    QApplication.processEvents()
    assert nv.jump_chip.isVisible() and nv.jump_chip.text() == "Jump to slide 2"
    nv.jump_chip.click()
    QApplication.processEvents()
    assert boot.controller.presentation.view_state().slide_index == 2
    assert not nv.jump_chip.isVisible()


def test_follow_can_be_turned_off_and_add_section_command(win) -> None:
    boot, w = win
    nv = w.workbench.notes_view
    nv.set_text("top\n## Slide 2\nTwo\n")
    boot.controller.settings.set("notes.follow_slides", False)
    w.stage.canvas.setFocus()
    boot.controller.presentation.goto_slide(2)
    QApplication.processEvents()
    assert nv.caret_section() is None  # didn't move
    boot.controller.presentation.goto_slide(3)
    assert w.execute_command("notes.add_slide_section")
    assert "## Slide 3" in nv.text() and nv.caret_section() == 3
    assert w.workbench.mode is WorkbenchMode.NOTES
