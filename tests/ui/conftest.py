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
        if not w.isVisible():
            w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
