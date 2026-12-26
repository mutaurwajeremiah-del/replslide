"""B0 regression tests: Section 3.0 naming scheme and 3-way setting independence."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application import ribbon_map as rm
from contracts.enums import WorkbenchMode
from ui.labels import shell as shell_labels


def _flush() -> None:
    for _ in range(4):
        QApplication.processEvents()


def test_labels_init_exact_docstring() -> None:
    init_path = Path(__file__).resolve().parents[2] / "ui" / "labels" / "__init__.py"
    text = init_path.read_text(encoding="utf-8").strip()
    assert text == '"""User-facing names, one module per area. Source: v2.x Build File section 3.0."""'


def test_shell_names_and_no_navigation_collisions() -> None:
    assert shell_labels.RIBBON_TABS == ("Home", "Code", "Insert", "Slide Show", "Classroom", "Tools")
    assert shell_labels.WORKBENCH_MODES == ("Code", "Notes", "Whiteboard", "Image")
    assert shell_labels.LAYOUT_OPTIONS == ("Split", "Code only", "Slides only", "Custom")
    assert "Projector Preset" not in shell_labels.LAYOUT_OPTIONS
    assert shell_labels.WORKSPACE_PICKER_LABEL == "Set up for:"
    assert shell_labels.WORKSPACE_PROFILES == (
        "Writing code",
        "Preparing a lesson",
        "Board work",
        "Rehearsing",
        "Debugging",
    )
    assert shell_labels.navigation_label_collisions() == []
    assert [t.label for t in rm.TABS] == list(shell_labels.RIBBON_TABS)
    layout_group = next(g for g in rm.HOME_TAB.groups if g.id == "layout")
    assert [it.label for it in layout_group.items] == list(shell_labels.LAYOUT_OPTIONS)
    wb_group = next(g for g in rm.HOME_TAB.groups if g.id == "workbench")
    assert [it.label for it in wb_group.items] == list(shell_labels.WORKBENCH_MODES)
    students_group = next(g for g in rm.HOME_TAB.groups if g.id == "students_see")
    assert students_group.caption == shell_labels.STUDENTS_SEE_LABEL


def test_workbench_layout_and_students_see_are_independent(teacher_win) -> None:
    w = teacher_win

    def layout_state() -> tuple[bool, bool, str]:
        return (
            not w.workbench.isHidden(),
            not w.stage.isHidden(),
            str(w.controller.settings.get("view.layout_preset") or ""),
        )

    def students_see() -> str:
        return str(w.controller.settings.get("display.projector_source") or "")

    # 1. Start from known state
    w.execute_command("bench.mode_code")
    w.execute_command("view.restore_split")
    w.execute_command("projector.show_slides")
    _flush()
    assert w.workbench.mode is WorkbenchMode.CODE
    assert students_see() == "slides"
    assert layout_state()[:2] == (True, True)

    # 2. Changing Layout leaves Workbench and Students see unchanged
    w.execute_command("view.max_workbench")
    _flush()
    assert layout_state()[:2] == (True, False)
    assert w.workbench.mode is WorkbenchMode.CODE
    assert students_see() == "slides"

    w.execute_command("view.max_stage")
    _flush()
    assert layout_state()[:2] == (False, True)
    assert w.workbench.mode is WorkbenchMode.CODE
    assert students_see() == "slides"

    w.execute_command("view.layout_live_coding")
    _flush()
    assert layout_state() == (True, True, "live_coding")
    assert w.workbench.mode is WorkbenchMode.CODE
    assert students_see() == "slides"

    # 3. Changing Workbench leaves Layout and Students see unchanged
    before_layout = layout_state()
    w.execute_command("bench.mode_notes")
    _flush()
    assert w.workbench.mode is WorkbenchMode.NOTES
    assert layout_state() == before_layout
    assert students_see() == "slides"

    w.execute_command("bench.mode_board")
    _flush()
    assert w.workbench.mode is WorkbenchMode.BOARD
    assert layout_state() == before_layout
    assert students_see() == "slides"

    # 4. Changing Students see leaves Workbench and Layout unchanged
    before_layout = layout_state()
    w.execute_command("projector.show_code")
    _flush()
    assert students_see() == "code"
    assert w.workbench.mode is WorkbenchMode.BOARD
    assert layout_state() == before_layout

    w.execute_command("projector.show_whiteboard")
    _flush()
    assert students_see() == "whiteboard"
    assert w.workbench.mode is WorkbenchMode.BOARD
    assert layout_state() == before_layout

    w.execute_command("view.stage_mode")
    _flush()
