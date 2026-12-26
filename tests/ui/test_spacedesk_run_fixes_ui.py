"""UI defects found in the 2026-12-09 Spacedesk live run (chart labels, projector caption,
Presenter View placement, laptop terminal tail)."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from contracts.enums import RunEnd, RunState, StreamTag
from contracts.view_states import OutputLine, RunSummary, RunViewState
from ui.chart_style import format_compact_n, sig3
from ui.dialogs.complexity_studio import _fmt_bytes, _fmt_ms
from ui.presenter_window import fit_client_rect
from ui.widgets.console_view import ConsoleView


# -- 5: the chart's y axis read "e+03 ms" (scientific notation, clipped on the left) -------


def test_axis_labels_never_use_scientific_notation() -> None:
    assert _fmt_ms(1e9) == "1 s"
    assert _fmt_ms(2.5e9) == "2.5 s"
    assert _fmt_ms(999e6) == "999 ms"
    assert _fmt_ms(5e3) == "5 µs"
    assert _fmt_bytes(1000 * 1024) == "1000 KB"
    assert format_compact_n(999_999) == "1M"
    assert sig3(1234.0) == "1234" and sig3(0.5) == "0.5"
    for v in (1e3, 1.2e4, 3e6, 7.5e9, 1e12, 123456.0):
        for text in (_fmt_ms(v), _fmt_bytes(v), format_compact_n(v)):
            assert "e+" not in text and "e-" not in text, text


# -- 6: a long Studio caption pushed the projector wider than its screen ------------------


def test_long_projector_caption_wraps_instead_of_widening_the_window(tmp_path: Path, app) -> None:
    from application.workspace_controller import WorkspacePaths
    from bootstrap import create_application

    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    pw = w.stage_mode_window
    try:
        w.execute_command("projector.show_code")
        QApplication.processEvents()
        names = [f"src/implementation_number_{i}_with_a_long_name.py" for i in range(6)]
        chips = "&nbsp; vs &nbsp;".join(w._file_chip(n) for n in names)
        pw.set_caption(f"{chips} &nbsp;&mdash; runtime against input size")
        QApplication.processEvents()
        assert pw.caption.isVisible()
        assert pw.caption.wordWrap()
        assert pw.minimumSizeHint().width() < 800, "the caption must not set the window's minimum width"
        pw.resize(640, 480)
        QApplication.processEvents()
        assert pw.width() <= 640
    finally:
        pw.close()
        w.close()
        boot.uninstall_crash_hook()


# -- 7: after "Whole app" the Presenter View came back ~22 px lower, bottom row clipped ----


def test_presenter_view_frame_fits_inside_the_free_screen_area() -> None:
    target = QRect(0, 0, 1280, 680)
    # A framed window: 8 px borders and a 31 px title bar around the client area.
    client = QRect(8, 31, 400, 300)
    frame = QRect(0, 0, 416, 339)
    fitted = fit_client_rect(target, frame, client)
    assert fitted == QRect(8, 31, 1280 - 16, 680 - 39)
    outer = fitted.adjusted(-8, -31, 8, 8)
    assert outer == target, "the title bar and bottom border stay inside the laptop's free area"
    # Before the window has a native frame the two rectangles coincide: use the target as is.
    assert fit_client_rect(target, client, client) == target


def test_presenter_view_returns_from_whole_app_inside_the_laptop_screen(tmp_path: Path, app) -> None:
    from application.presenter_view import ScreenInfo
    from application.workspace_controller import WorkspacePaths
    from bootstrap import create_application
    from ui.presenter_window import PresenterCoordinator

    laptop = ScreenInfo("laptop", True, (0, 0, 1366, 728))
    proj = ScreenInfo("proj", False, (1366, 0, 1280, 720))
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    win.show()
    win.home_view.btn_sample.click()
    QApplication.processEvents()
    smw = win.stage_mode_window
    try:
        win.presenter.view.close()
        coord = PresenterCoordinator(win, screens=lambda: [laptop, proj], stage_screen=lambda: "proj")
        win.presenter = coord
        smw.enter_on_geometry(QRect(1366, 0, 1280, 720))
        QApplication.processEvents()
        first = coord.view.frameGeometry()
        coord.view.show_bar.my_screen["app"].click()
        QApplication.processEvents()
        assert not coord.view.isVisible()
        win.execute_command("view.presenter_view")  # Ctrl+Alt+V
        QApplication.processEvents()
        assert coord.view.isVisible()
        again = coord.view.frameGeometry()
        assert QRect(0, 0, 1366, 728).contains(again), again
        assert again == first, "same place as the first time it opened"
    finally:
        smw.close()
        win.close()
        boot.uninstall_crash_hook()


# -- 8: the laptop terminal hid the program's last printed line when the run ended ---------


def _last_line_visible(view: ConsoleView) -> bool:
    out = view.output
    last = out.document().lastBlock()
    while last.isValid() and not last.text():
        last = last.previous()
    rect = out.blockBoundingGeometry(last).translated(out.contentOffset())
    return rect.bottom() <= out.viewport().height() + 1 and rect.top() >= 0


def test_console_keeps_the_last_printed_line_in_view_when_the_run_ends(app) -> None:
    view = ConsoleView()
    view.resize(520, 150)  # the Compact layout's short terminal
    view.show()
    QApplication.processEvents()
    lines = tuple(OutputLine(i + 1, StreamTag.STDOUT, f"line {i}") for i in range(12))
    lines += (OutputLine(13, StreamTag.STDIN_ECHO, "5 3 9 1"),)
    view.apply_run_state(RunViewState(state=RunState.RUNNING, output_stream=lines))
    view._flush_output()
    QApplication.processEvents()
    view.apply_run_state(
        RunViewState(
            state=RunState.FINISHED,
            output_stream=(OutputLine(14, StreamTag.STDOUT, "1 3 5 9"),),
            summary=RunSummary(RunEnd.EXIT_CODE, 0, "The program finished (exit code 0) in 0.04 s."),
        )
    )
    view._flush_output()
    QApplication.processEvents()
    QApplication.processEvents()
    assert view.waiting_label.isVisible()
    assert view.output.document().lastBlock().text() == "1 3 5 9"
    assert _last_line_visible(view), "the program's last printed line must stay on screen"
    view.close()
