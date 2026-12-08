from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent, QTextCursor
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from application.suggestion_machine import TabKind, TabOutcome
from domain.language_profile import C_PROFILE, PYTHON_PROFILE
from domain.suggestion import Suggestion
from ui.widgets.code_editor import CodeEditor


class _Machine:
    def __init__(self, outcomes: list[TabOutcome] | None = None) -> None:
        self.outcomes = list(outcomes or [])
        self.shown = None
        self.tab_calls = 0

    def on_tab(self, snapshot):
        self.tab_calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else TabOutcome(TabKind.INDENT)
        if outcome.kind == TabKind.SHOW_SUGGESTION:
            self.shown = outcome.suggestion
        elif outcome.kind == TabKind.ACCEPT_SUGGESTION:
            self.shown = None
        return outcome

    def on_escape(self) -> bool:
        if self.shown is None:
            return False
        self.shown = None
        return True

    def notify(self, snapshot) -> None:
        return None

    def invalidate(self, reason: str) -> None:
        self.shown = None


def _suggestion() -> Suggestion:
    return Suggestion(
        text="_sorted(items)",
        full="sorted(items)",
        provenance_file="sort_ref.c",
        provenance_line=42,
        reason="Matched a reference function.",
        score=0.9,
        components={"prefix_match": 1.0},
    )


def _press(editor: CodeEditor, key: Qt.Key, text: str, modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> None:
    QApplication.sendEvent(editor, QKeyEvent(QEvent.Type.KeyPress, key, modifiers, text))
    QApplication.sendEvent(editor, QKeyEvent(QEvent.Type.KeyRelease, key, modifiers, text))


def test_enter_indents_after_c_brace_and_python_colon(app) -> None:
    c_editor = CodeEditor(C_PROFILE)
    c_editor.setPlainText("if (ready) {")
    c_editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(c_editor, Qt.Key.Key_Return)
    assert c_editor.toPlainText() == "if (ready) {\n    "

    py_editor = CodeEditor(PYTHON_PROFILE)
    py_editor.setPlainText("def run():")
    py_editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(py_editor, Qt.Key.Key_Return)
    assert py_editor.toPlainText() == "def run():\n    "


def test_auto_close_overtype_and_backspace_pair(app) -> None:
    editor = CodeEditor(C_PROFILE)
    editor.setFocus()
    _press(editor, Qt.Key.Key_ParenLeft, "(")
    assert editor.toPlainText() == "()"
    assert editor.textCursor().position() == 1
    _press(editor, Qt.Key.Key_Backspace, "\b")
    assert editor.toPlainText() == ""

    editor.setPlainText(")")
    editor.moveCursor(QTextCursor.MoveOperation.Start)
    _press(editor, Qt.Key.Key_ParenRight, ")", Qt.KeyboardModifier.ShiftModifier)
    assert editor.toPlainText() == ")"
    assert editor.textCursor().position() == 1


def test_tab_indents_or_shows_and_accepts_one_undoable_suggestion(app) -> None:
    plain = CodeEditor(PYTHON_PROFILE)
    plain.setFocus()
    QTest.keyClick(plain, Qt.Key.Key_Tab)
    assert plain.toPlainText() == "    "

    suggestion = _suggestion()
    machine = _Machine(
        [
            TabOutcome(TabKind.SHOW_SUGGESTION, suggestion),
            TabOutcome(TabKind.ACCEPT_SUGGESTION, suggestion),
        ]
    )
    editor = CodeEditor(C_PROFILE, machine)
    editor.setPlainText("items")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.toPlainText() == "items"
    assert editor.ghost.active
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.toPlainText() == "items_sorted(items)"
    editor.undo()
    assert editor.toPlainText() == "items"


def test_escape_dismisses_ghost_and_selection_tab_indents_lines(app) -> None:
    suggestion = _suggestion()
    machine = _Machine([TabOutcome(TabKind.SHOW_SUGGESTION, suggestion)])
    editor = CodeEditor(C_PROFILE, machine)
    editor.setPlainText("value")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.ghost.active
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    assert not editor.ghost.active

    editor = CodeEditor(PYTHON_PROFILE)
    editor.setPlainText("one\ntwo")
    cursor = editor.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(len(editor.toPlainText()), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.toPlainText() == "    one\n    two"


def test_ime_preedit_passes_tab_to_qt_without_calling_machine(app) -> None:
    machine = _Machine()
    editor = CodeEditor(PYTHON_PROFILE, machine)
    editor.inputMethodEvent(QInputMethodEvent("composing", []))
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert machine.tab_calls == 0


def test_zoom_clamps_emits_and_keeps_document_text(app) -> None:
    editor = CodeEditor(C_PROFILE)
    editor.setPlainText("keep this source")
    emitted = QSignalSpy(editor.font_size_changed)
    editor.zoom_to(100)
    assert editor._font_size == 40
    editor.zoom_to(2)
    assert editor._font_size == 10
    editor.zoom_reset()
    assert editor._font_size == 16
    assert emitted.count() == 3
    assert editor.toPlainText() == "keep this source"


def test_find_replace_all_is_one_undo_step(app) -> None:
    editor = CodeEditor(PYTHON_PROFILE)
    original = "one ONE one"
    editor.setPlainText(original)
    assert editor.find_all_count("one") == 3
    assert editor.find_all_count("one", case_sensitive=True) == 2
    assert editor.find_all_count("one", whole_word=True) == 3
    assert editor.replace_all("one", "x") == 3
    assert editor.toPlainText() == "x x x"
    editor.undo()
    assert editor.toPlainText() == original
    assert editor.find_next("ONE")


def test_gutter_expands_for_more_digits_and_reference_mode_is_read_only(app) -> None:
    editor = CodeEditor(C_PROFILE)
    three_digits = editor.line_number_area_width()
    editor.setPlainText("line\n" * 1000)
    assert editor.line_number_area_width() > three_digits
    attempted = QSignalSpy(editor.read_only_edit_attempted)
    editor.set_reference_mode(True)
    assert editor.isReadOnly()
    editor.setFocus()
    _press(editor, Qt.Key.Key_A, "a")
    assert attempted.count() == 1
    assert "a" not in editor.toPlainText()


def test_comment_toggle_is_one_undoable_edit(app) -> None:
    editor = CodeEditor(C_PROFILE)
    editor.setPlainText("    int a;\n    int b;")
    cursor = editor.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(len(editor.toPlainText()), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    editor.toggle_comment()
    assert "// int a;" in editor.toPlainText()
    editor.undo()
    assert editor.toPlainText() == "    int a;\n    int b;"


def test_code_editor_source_has_no_hex_colour_literals() -> None:
    source = Path("ui/widgets/code_editor.py").read_text(encoding="utf-8")
    assert re.search(r"#[0-9a-fA-F]{6}", source) is None
