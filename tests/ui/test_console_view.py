from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtTest import QSignalSpy, QTest

from contracts.enums import RunState, StreamTag
from contracts.view_states import OutputLine, RunViewState
from ui.widgets.console_view import ConsoleView


def _format_at(view: ConsoleView, line: int, column: int) -> QTextCharFormat | None:
    block = view.output.document().findBlockByNumber(line)
    cursor = QTextCursor(view.output.document())
    cursor.setPosition(block.position() + column)
    return QTextCharFormat(cursor.charFormat())


def test_delta_stream_appends_only_new_sequence_numbers(app) -> None:
    view = ConsoleView()
    view.apply_run_state(
        RunViewState(output_stream=(OutputLine(1, StreamTag.STDOUT, "one"), OutputLine(2, StreamTag.STDOUT, "two")))
    )
    view._flush_output()
    view.apply_run_state(
        RunViewState(output_stream=(OutputLine(2, StreamTag.STDOUT, "two"), OutputLine(3, StreamTag.STDOUT, "three")))
    )
    view._flush_output()
    assert view.output.toPlainText() == "one\ntwo\nthree"


def test_streams_receive_distinct_text_formats(app) -> None:
    view = ConsoleView()
    view.set_colors({"text": "blue", "text-muted": "gray", "error": "red", "surface-sunken": "white", "border": "black", "accent": "green"})
    view.apply_run_state(
        RunViewState(
            output_stream=(
                OutputLine(1, StreamTag.STDOUT, "normal"),
                OutputLine(2, StreamTag.STDERR, "problem"),
                OutputLine(3, StreamTag.SYSTEM, "notice"),
            )
        )
    )
    view._flush_output()
    assert _format_at(view, 0, 0).foreground().color() == QColor("blue")
    assert _format_at(view, 1, 0).foreground().color() == QColor("red")
    assert _format_at(view, 2, 0).foreground().color() == QColor("gray")


def test_pending_text_is_replaced_and_completed_line_replaces_it(app) -> None:
    view = ConsoleView()
    view.apply_run_state(RunViewState(pending_text="hello"))
    view._flush_output()
    assert view.output.toPlainText() == "hello"
    view.apply_run_state(RunViewState(pending_text="hello world"))
    view._flush_output()
    assert view.output.toPlainText() == "hello world"
    view.apply_run_state(
        RunViewState(output_stream=(OutputLine(1, StreamTag.STDOUT, "hello world"),))
    )
    view._flush_output()
    assert view.output.toPlainText() == "hello world"


def test_input_is_enabled_only_while_running_and_enter_submits(app) -> None:
    view = ConsoleView()
    view.apply_run_state(RunViewState(state=RunState.FINISHED))
    assert not view.input.isEnabled() and not view.send_button.isEnabled()
    view.apply_run_state(RunViewState(state=RunState.RUNNING))
    assert view.input.isEnabled() and view.send_button.isEnabled()
    spy = QSignalSpy(view.input_submitted)
    view.input.setText("answer")
    QTest.keyClick(view.input, Qt.Key.Key_Return)
    assert spy.count() == 1
    assert spy.at(0)[0] == "answer"
    assert view.input.text() == ""


def test_output_history_is_bounded_at_fifty_thousand_blocks(app) -> None:
    view = ConsoleView()
    view.apply_run_state(
        RunViewState(
            output_stream=tuple(
                OutputLine(sequence, StreamTag.STDOUT, "line")
                for sequence in range(1, 60_001)
            )
        )
    )
    view._flush_output()
    assert view.output.document().blockCount() <= 50_000


def test_clear_resets_sequence_cursor_and_ctrl_d_requests_eof(app) -> None:
    view = ConsoleView()
    view.apply_run_state(RunViewState(output_stream=(OutputLine(8, StreamTag.STDOUT, "old"),)))
    view._flush_output()
    view.clear()
    view.apply_run_state(RunViewState(output_stream=(OutputLine(1, StreamTag.STDOUT, "new"),)))
    view._flush_output()
    assert view.output.toPlainText() == "new"
    eof = QSignalSpy(view.eof_requested)
    QTest.keyClick(view.input, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert eof.count() == 1


def test_console_source_has_no_hex_colour_literals() -> None:
    source = Path("ui/widgets/console_view.py").read_text(encoding="utf-8")
    assert re.search(r"#[0-9a-fA-F]{6}", source) is None


def test_compact_console_keeps_room_for_one_whole_line(app) -> None:
    """Live run A8: squeezed to its minimum (Compact panel, projector-size font) the output area
    was shorter than one line, so it scrolled past the last line and showed an empty row."""
    from PySide6.QtWidgets import QApplication

    for px in (14, 18, 30):
        view = ConsoleView()
        view.set_colors({"text": "white", "ed-bg": "black"})
        view.set_font_size(px)
        for text in ("5 5 3 1 4 2", "1 2 3 4 5"):
            view._append_line(text, StreamTag.STDOUT)
        view.waiting_label.setText("The program finished (exit code 0).")
        view.waiting_label.show()
        view.resize(800, view.minimumSizeHint().height())
        view.show()
        QApplication.processEvents()
        bar = view.output.verticalScrollBar()
        bar.setValue(bar.maximum())
        QApplication.processEvents()
        ed = view.output
        last = ed.blockBoundingGeometry(ed.document().lastBlock()).translated(ed.contentOffset())
        assert ed.firstVisibleBlock().isValid() and ed.firstVisibleBlock().text()
        assert last.top() >= 0 and last.bottom() <= ed.viewport().height(), px
        view.close()
