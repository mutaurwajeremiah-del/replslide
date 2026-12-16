"""UI regression tests for problems found while reviewing the 2.0.1 branch."""
from __future__ import annotations

from PySide6.QtWidgets import QApplication


def _ink_width(img) -> int:
    """Width of the drawn content: columns that differ from the button's corner pixel."""
    bg = img.pixelColor(0, 0)
    cols = [
        x
        for x in range(img.width())
        if any(img.pixelColor(x, y) != bg for y in range(img.height()))
    ]
    return (max(cols) - min(cols) + 1) if cols else 0


def test_help_button_icon_is_not_squeezed_by_command_row_padding(teacher_win) -> None:
    """The command row's 10 px side padding shrank Help's 16 px icon to a dot in a 30 px button."""
    btn = teacher_win.ribbon_chrome.command_row.btn_help
    for _ in range(5):
        QApplication.processEvents()
    img = btn.grab().toImage()
    assert _ink_width(img) >= 12 * img.devicePixelRatio()
