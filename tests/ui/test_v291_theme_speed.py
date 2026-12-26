"""2.9.1: a click on an accent colour or a theme must not freeze the window for seconds."""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication


def _pump() -> None:
    for _ in range(4):
        QApplication.processEvents()


def test_a_new_accent_is_much_faster_than_swapping_the_sheet_and_looks_the_same(shared_win) -> None:
    w, app = shared_win, QApplication.instance()
    w.pages.setCurrentIndex(1)
    _pump()
    settings = w.controller.settings
    try:
        settings.set("appearance.accent", "green")
        start = time.perf_counter()
        w._apply_all_settings_and_theme()
        quick = time.perf_counter() - start
        _pump()
        picture = w.grab().toImage()

        sheet = app.styleSheet()
        assert sheet
        start = time.perf_counter()
        app.setStyleSheet(sheet + "/* the plain way */")
        plain = time.perf_counter() - start
        _pump()
        assert w.grab().toImage() == picture
        assert quick < plain * 0.7, (quick, plain)
    finally:
        settings.reset("appearance.accent")
        w._apply_all_settings_and_theme()
