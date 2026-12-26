"""v2.9.1: every filled control keeps its round corners at the height it really has.

Qt draws square corners, without a word, when a style's radius is more than half the control.
"""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QRegion
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit, QWidget

from application import ribbon_map as ribbon_model



def _alone(w: QWidget) -> QImage:
    """The control by itself on nothing, as if the pointer were over it."""
    img = QImage(w.size(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    over = w.testAttribute(Qt.WidgetAttribute.WA_UnderMouse)
    w.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    w.render(img, QPoint(), QRegion(), QWidget.RenderFlag(0))
    w.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, over)
    return img


def square_controls(root: QWidget) -> list[str]:
    bad = []
    for w in root.findChildren(QWidget):
        if not isinstance(w, (QAbstractButton, QLabel, QLineEdit, QComboBox)) or not w.isVisibleTo(root):
            continue
        if w.width() < 12 or w.height() < 12 or w.height() > 60:
            continue
        img = _alone(w)
        right, bottom = w.width() - 1, w.height() - 1
        filled = img.pixelColor(w.width() // 2, 1).alpha() > 200 and img.pixelColor(w.width() // 2, bottom - 1).alpha() > 200
        corners = [img.pixelColor(x, y).alpha() > 200 for x in (0, right) for y in (0, bottom)]
        if filled and all(corners):
            bad.append(f"{type(w).__name__}#{w.objectName()} {w.width()}x{w.height()} {getattr(w, 'text', lambda: '')()!r}")
    return bad


@pytest.mark.parametrize("bottom", ["compact", "expanded"])
def test_the_main_window_has_no_square_controls(shared_win, bottom: str) -> None:
    shared_win.resize(1366, 768)
    shared_win._apply_bottom_preset(bottom)
    QApplication.processEvents()
    assert square_controls(shared_win) == []


@pytest.mark.parametrize("mode", ["NOTES", "BOARD", "IMAGE"])
def test_the_other_lab_views_have_no_square_controls(shared_win, mode: str) -> None:
    from contracts.enums import WorkbenchMode

    shared_win.workbench.set_mode(WorkbenchMode[mode])
    QApplication.processEvents()
    assert square_controls(shared_win.workbench) == []


@pytest.mark.parametrize("tab", [t.id for t in ribbon_model.TABS])
def test_the_ribbon_has_no_square_controls(shared_win, tab: str) -> None:
    chrome = shared_win.ribbon_chrome
    chrome._on_tab_clicked(tab)
    QApplication.processEvents()
    assert square_controls(chrome) == []
