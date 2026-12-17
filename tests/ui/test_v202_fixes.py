"""Regression tests for problems found in the 2.0.1 hardware pass (fixed in 2.0.2)."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.presenter_view import SlidePeek
from ui.presenter_window import PresenterWindow


def test_presenter_slide_previews_have_screen_reader_names() -> None:
    """UIA showed the current/next slide previews as unnamed images: a screen reader said only "image"."""
    _ = QApplication.instance() or QApplication([])
    pw = PresenterWindow()
    try:
        # v2.1 A1 replaced the "current slide" peek with the live "Students see now" picture.
        assert pw.preview.image.accessibleName() == "Picture of what the projector shows"
        assert pw.next.image.accessibleName() == "Next slide preview"
        pw.next.show_peek(SlidePeek(slide=2, step=None, title="Bubble Sort", thumbnail_path="", caption="Slide 2 of 4"))
        assert pw.next.image.accessibleDescription() == "Slide 2 of 4 — Bubble Sort"
        pw.next.show_peek(None)
        assert pw.next.image.accessibleDescription() == "No slide"
    finally:
        pw.close()
        pw.deleteLater()
