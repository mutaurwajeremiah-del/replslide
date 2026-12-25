"""2.9.1, plan 2.8: the drawing's floating tools on the whiteboard. Same tools as the ribbon's, nothing new."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from contracts.enums import WorkbenchMode


@pytest.fixture
def wb(shared_win):
    w = shared_win
    w.showNormal()
    w.setGeometry(0, 0, 1366, 736)
    w.pages.setCurrentIndex(1)
    w.workbench.set_mode(WorkbenchMode.BOARD)
    for _ in range(4):
        QApplication.processEvents()
    yield w.workbench
    w.workbench._wb_tool_buttons["pen"].click()
    w.workbench.wb_color_combo.setCurrentIndex(0)
    w.workbench.set_mode(WorkbenchMode.CODE)


def test_the_bar_floats_centred_at_the_bottom_of_the_board(wb) -> None:
    bar, host = wb.board_bar, wb.wb_host
    assert bar.isVisible() and bar.height() == 44
    assert abs(bar.geometry().center().x() - host.geometry().center().x()) <= 1
    assert host.geometry().bottom() - bar.geometry().bottom() == 12
    assert wb.whiteboard.width() == host.width(), "it takes no room from the board"


def test_students_never_see_the_bar(wb) -> None:
    """The projector and the phones get a picture of wb_host."""
    assert not wb.wb_host.isAncestorOf(wb.board_bar)


def test_its_tools_are_the_ribbons_tools(wb) -> None:
    bar = wb.board_bar
    assert list(bar.tools) == ["pen", "highlighter", "eraser", "rect", "stamp"]
    bar.tools["eraser"].click()
    assert wb._wb_tool_buttons["eraser"].isChecked() and wb.whiteboard._tool == "eraser"
    assert bar.tools["eraser"].isChecked() and not bar.tools["pen"].isChecked()
    wb._wb_tool_buttons["rect"].click()
    assert bar.tools["rect"].isChecked() and not bar.tools["eraser"].isChecked()
    wb._wb_tool_buttons["ellipse"].click()
    assert not any(b.isChecked() for b in bar.tools.values()), "chosen in the ribbon, not on the bar"
    bar.tools["pen"].click()
    bar.tools["pen"].click()
    assert bar.tools["pen"].isChecked(), "a second press keeps the tool"


def test_ink_colours_match_in_both_places(wb) -> None:
    bar = wb.board_bar
    assert len(bar.inks) == len(wb._wb_swatches)
    bar.inks[2].click()
    assert wb.wb_color_combo.currentIndex() == 2 and wb._wb_swatches[2][0].isChecked()
    wb._wb_swatches[1][0].click()
    assert bar.inks[1].isChecked() and not bar.inks[2].isChecked()


def test_every_button_has_a_name_and_a_tip(wb) -> None:
    for b in wb.board_bar.buttons():
        assert b.accessibleName() and b.toolTip()
        assert b.width() >= 24 and b.height() >= 24


def test_the_bar_steps_aside_when_the_board_is_too_narrow(wb) -> None:
    area = wb.wb_host.geometry()
    wb.board_bar.place(area)
    assert not wb.board_bar.isHidden()
    wb.board_bar.place(QRect(0, 0, wb.board_bar.sizeHint().width(), area.height()))
    assert wb.board_bar.isHidden(), "the ribbon still has every tool"
    wb.board_bar.place(area)


def test_notes_lie_on_the_panel_without_a_colour_of_their_own(shared_win) -> None:
    """The panel's soft light runs on behind the text and its preview."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QImage, QRegion
    from PySide6.QtWidgets import QWidget

    w = shared_win
    w.pages.setCurrentIndex(1)
    w.workbench.set_mode(WorkbenchMode.NOTES)
    notes = w.workbench.notes_view
    notes.set_mode("split")
    for _ in range(4):
        QApplication.processEvents()
    for part in (notes.editor, notes.preview):
        im = QImage(part.size(), QImage.Format.Format_ARGB32)
        im.fill(0)
        part.render(im, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        assert im.pixelColor(part.width() - 30, part.height() - 6).alpha() == 0, part.objectName()
    w.workbench.set_mode(WorkbenchMode.CODE)
