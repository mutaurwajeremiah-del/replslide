from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def app() -> QApplication:
    """Provide one offscreen Qt application for widget tests."""
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _one_screen_present_answers_presenter_view(monkeypatch):
    """One-screen Present asks how to present (2.0.3) in a modal box nobody can click offscreen.
    Tests answer "Presenter View" unless they set their own answer on the window."""
    from ui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_ask_single_screen_present", lambda self: "presenter")


_shared_windows: list = []  # main windows kept open for a whole test module (``shared_win``)


def _belongs_to_shared_window(w) -> bool:
    while w is not None:
        if any(w is s for s in _shared_windows):
            return True
        w = w.parentWidget()
    return False


@pytest.fixture(autouse=True)
def _destroy_closed_windows():
    """Destroy windows a test closed. Closed top-levels otherwise stay alive for the whole
    session, and every stylesheet change re-polishes all of them, so later tests crawl."""
    yield
    qapp = QApplication.instance()
    if qapp is None:
        return
    import gc

    from PySide6.QtCore import QCoreApplication, QEvent

    for w in QApplication.topLevelWidgets():
        if not w.isVisible() and not _belongs_to_shared_window(w):
            w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


@pytest.fixture(autouse=True)
def _restore_exception_hooks():
    """Every test starts with the hooks it had before, and errors raised inside Qt callbacks
    are reported as warnings. A test that boots the app without uninstall_crash_hook() would
    otherwise leave the crash hook armed, and a later callback error opens its modal crash
    box, which nobody can close offscreen: the whole run hangs (seen in the v2.4 merge)."""
    import sys
    import threading
    import traceback
    import warnings

    prev_sys, prev_thread = sys.excepthook, threading.excepthook
    seen: list[str] = []

    def _record(exc_type, exc, tb) -> None:
        seen.append("".join(traceback.format_exception(exc_type, exc, tb)))

    sys.excepthook = _record
    try:
        yield
    finally:
        sys.excepthook, threading.excepthook = prev_sys, prev_thread
    for text in seen:
        warnings.warn(f"Error raised inside a Qt callback:\n{text}", RuntimeWarning, stacklevel=1)


class _ErrorLog:
    """Collects every ERROR log record (Qt slots log failures instead of raising)."""

    def __init__(self) -> None:
        import logging

        class _H(logging.Handler):
            def __init__(self, sink: list[str]) -> None:
                super().__init__(logging.ERROR)
                self.sink = sink

            def emit(self, record: logging.LogRecord) -> None:
                self.sink.append(self.format(record))

        self.records: list[str] = []
        self.handler = _H(self.records)


@pytest.fixture
def themed(app):
    """The app's own lettering and sizes, for tests that measure; put back afterwards."""
    from pathlib import Path

    from theme.palette import ThemeManager
    from theme.tokens import ThemeTokens

    before = app.styleSheet(), app.font(), app.palette()
    tokens = Path(__file__).resolve().parents[2] / "design" / "design_tokens.json"
    ThemeManager(app, ThemeTokens.load(tokens)).apply("dark")
    yield
    app.setStyleSheet(before[0])
    app.setFont(before[1])
    app.setPalette(before[2])


@pytest.fixture
def error_logs():
    """Every ERROR log record written during the test."""
    import logging

    log = _ErrorLog()
    logging.getLogger().addHandler(log.handler)
    yield log.records
    logging.getLogger().removeHandler(log.handler)


@pytest.fixture
def teacher_win(app, tmp_path, monkeypatch):
    """The real main window, offscreen, outline-only slides, the sample project open.
    ``teacher_win._seen`` records every warning, question and toast a teacher would see."""
    yield from _open_teacher_window(tmp_path, monkeypatch)


@pytest.fixture(scope="module")
def _shared_teacher_win(app, tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        for w in _open_teacher_window(tmp_path_factory.mktemp("shared"), patch):
            _shared_windows.append(w)
            try:
                yield w
            finally:
                _shared_windows.remove(w)


@pytest.fixture
def shared_win(_shared_teacher_win):
    """``teacher_win`` opened once for the module: quicker, for tests that put back what they
    change. Afterwards the projector is closed, the ink is gone and the Lab shows the code."""
    from contracts.enums import WorkbenchMode

    w = _shared_teacher_win
    w._seen.clear()
    yield w
    for ov in w._all_overlays():
        ov.set_armed(False)
        ov.set_spotlight_active(False)
        ov.clear_all()
    if w.stage_mode_window.isVisible():
        w.execute_command("view.stage_mode")
    w.workbench.editor.setVisible(True)
    w.workbench.set_mode(WorkbenchMode.CODE)
    QApplication.processEvents()


def _open_teacher_window(tmp_path, monkeypatch):
    import json
    import stat

    from PySide6.QtWidgets import QDialog, QMessageBox

    from application.workspace_controller import WorkspacePaths
    from bootstrap import create_application

    seen: list[str] = []

    def note(kind, ret):
        def f(*a, **_k):
            strs = [x for x in a if isinstance(x, str)]
            seen.append(f"{kind}: {' | '.join(strs[:2])}")
            return ret
        return staticmethod(f)

    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: 0)
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, note(name, QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(QMessageBox, "question", note("question", QMessageBox.StandardButton.SaveAll))
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text(
        json.dumps({"values": {"presentation.backend_order": "outline_only",
                               "general.detect_math_tools": False}, "version": 1}),
        encoding="utf-8",
    )
    paths = WorkspacePaths(config_dir=cfg, data_dir=tmp_path / "data", cache_dir=tmp_path / "cache",
                           log_dir=tmp_path / "logs")
    boot = create_application([], paths=paths)
    w = boot.window
    real_toast = w.toast.show_toast
    monkeypatch.setattr(w.toast, "show_toast",
                        lambda m, *a, **k: (seen.append(f"toast: {m}"), real_toast(m, *a, **k))[1])
    w.show()
    QApplication.processEvents()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    w._seen = seen
    w._boot = boot
    try:
        yield w
    finally:
        for p in tmp_path.rglob("*"):
            if p.is_file():
                try:
                    os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
        w.controller.presentation.end_show()
        w.close()
        boot.uninstall_crash_hook()
