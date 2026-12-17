from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from ui.main_window import _reserve_button_label_widths


def test_single_screen_present_buttons_fit_their_labels(app) -> None:
    box = QMessageBox()
    for label in ("Slides only", "Presenter View (notes)", "Stay in ReplSlide"):
        box.addButton(label, QMessageBox.ButtonRole.AcceptRole)

    _reserve_button_label_widths(box.buttons())
    box.adjustSize()
    box.show()
    app.processEvents()

    assert {button.text() for button in box.buttons()} == {
        "Slides only",
        "Presenter View (notes)",
        "Stay in ReplSlide",
    }
    for button in box.buttons():
        text_width = button.fontMetrics().horizontalAdvance(button.text())
        assert button.width() >= text_width + 32
    box.close()
