"""Shared fixtures for the hard press: a headless ReplSlide window with no PowerPoint."""
from __future__ import annotations

import json
import logging
import os
import stat
import sys
import threading
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from application.workspace_controller import WorkspacePaths


@pytest.fixture(scope="session")
def app() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _destroy_closed_windows():
    yield
    if QApplication.instance() is None:
        return
    import gc

    for w in QApplication.topLevelWidgets():
        if not w.isVisible():
            w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


class _Records(list):
    """The error texts; .recorder is the hook that adds to them."""


class _ErrorLog(logging.Handler):
    def __init__(self, records: _Records) -> None:
        super().__init__(logging.ERROR)
        self.records = records

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(self.format(record))


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch):
    """Every ERROR log record AND every exception raised inside a Qt callback or a thread
    during the test."""
    records = _Records()
    h = _ErrorLog(records)
    logging.getLogger().addHandler(h)
    old_hook, old_thread_hook, old_unraisable = sys.excepthook, threading.excepthook, sys.unraisablehook

    def record(etype, value, tb):
        records.append("Exception in a Qt callback:\n" + "".join(traceback.format_exception(etype, value, tb)))

    def record_thread(args):
        record(args.exc_type, args.exc_value, args.exc_traceback)

    def record_unraisable(args):
        record(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = record
    threading.excepthook = record_thread
    sys.unraisablehook = record_unraisable

    real_single_shot = QTimer.singleShot

    def single_shot(*args, **kwargs):
        args = list(args)
        if args and callable(args[-1]) and not isinstance(args[-1], (str, bytes)):
            fn = args[-1]

            def guarded(*a, **k):
                try:
                    return fn(*a, **k)
                except BaseException:
                    record(*sys.exc_info())

            args[-1] = guarded
        return real_single_shot(*args, **kwargs)

    monkeypatch.setattr(QTimer, "singleShot", staticmethod(single_shot))
    records.recorder = record
    yield records
    sys.excepthook, threading.excepthook, sys.unraisablehook = old_hook, old_thread_hook, old_unraisable
    logging.getLogger().removeHandler(h)


@pytest.fixture
def win(app, errors, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The real main window, offscreen, outline-only slides, sample project open."""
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
        json.dumps({"values": {"presentation.backend_order": "outline_only"}, "version": 1}), encoding="utf-8"
    )
    paths = WorkspacePaths(config_dir=cfg, data_dir=tmp_path / "data", cache_dir=tmp_path / "cache",
                           log_dir=tmp_path / "logs")
    boot = create_application([], paths=paths)
    sys.excepthook = errors.recorder
    w = boot.window
    real_toast = w.toast.show_toast
    monkeypatch.setattr(w.toast, "show_toast", lambda m, *a, **k: (seen.append(f"toast: {m}"), real_toast(m, *a, **k))[1])
    w.show()
    QApplication.processEvents()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    w._seen = seen
    try:
        yield w
    finally:
        root = w.controller.projects.root
        if root is not None:
            for p in root.rglob("*"):
                if p.is_file():
                    os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
        w.controller.presentation.end_show()
        w.close()
        boot.uninstall_crash_hook()
        sys.excepthook = errors.recorder
