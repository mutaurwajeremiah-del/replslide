"""Found by driving every v2.x feature in the running app."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QListWidget, QListWidgetItem

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_an_unticked_list_item_shows_its_empty_box(teacher_win, theme) -> None:
    w = teacher_win
    w.controller.settings.set("appearance.theme", theme)
    w._apply_all_settings_and_theme()
    assert w.controller.settings.get("appearance.theme") == theme
    lst = QListWidget(w)
    for state in (Qt.CheckState.Unchecked, None):  # with a box, and without one to compare
        it = QListWidgetItem("")
        if state is not None:
            it.setCheckState(state)
        lst.addItem(it)
    lst.resize(200, 120)
    lst.show()
    QApplication.processEvents()
    img = lst.viewport().grab().toImage()

    def spread(row: int) -> int:
        r = lst.visualItemRect(lst.item(row))
        greys = [img.pixelColor(x, y).lightness() for x in range(r.left() + 2, r.left() + 34) for y in range(r.top() + 2, r.bottom() - 1)]
        return max(greys) - min(greys)

    assert (img.pixelColor(150, 100).lightness() < 90) == (theme == "dark")  # the theme really changed
    assert spread(0) > spread(1) + 20


@pytest.mark.parametrize("dead", ["Session menu", "Project → Attach", "Edit → Language Server", "Tools → Start", "Tools -> Start"])
def test_no_message_sends_people_to_a_menu_that_does_not_exist(dead) -> None:
    found = [str(p.relative_to(ROOT)) for folder in ("ui", "application") for p in (ROOT / folder).rglob("*.py")
             if dead in p.read_text(encoding="utf-8")]
    assert found == []
