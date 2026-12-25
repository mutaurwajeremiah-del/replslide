"""2.9.1, plan 1.5 and 1.6: the accent dots and the glow switch in Settings > Appearance."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QWidget

from ui import chrome
from ui.dialogs.settings_dialog import SettingsDialog
from ui.widgets.controls import AccentPicker, Switch

ACCENTS = ("blue", "purple", "green", "amber", "coral", "ivory")


@pytest.fixture
def dlg(shared_win):
    w = shared_win
    d = SettingsDialog(w.controller.settings, on_changed=lambda _k: w._apply_all_settings_and_theme(), parent=w)
    d.show_category("Appearance")
    d.show()
    QApplication.processEvents()
    yield d
    for key in ("appearance.accent", "appearance.background_glow"):
        w.controller.settings.reset(key)
    d.close()
    w._apply_all_settings_and_theme()


def _control(d, key):
    return d._controls[key][1]


def test_both_are_on_the_window_tab(dlg) -> None:
    tabs = dlg.category_tabs("Appearance")
    assert tabs.tabText(tabs.currentIndex()) == "Window"
    for key in ("appearance.accent", "appearance.background_glow"):
        assert _control(dlg, key).isVisible(), key


def test_the_accent_is_chosen_from_six_dots_and_changes_at_once(dlg, shared_win) -> None:
    pick = _control(dlg, "appearance.accent")
    assert isinstance(pick, AccentPicker)
    assert tuple(pick.buttons) == ACCENTS
    assert pick.value() == "blue" and pick.lbl_name.text() == "Blue"
    QTest.mouseClick(pick.buttons["green"], Qt.MouseButton.LeftButton)
    assert shared_win.controller.settings.get("appearance.accent") == "green"
    assert pick.lbl_name.text() == "Green"
    green = shared_win.tokens.colors(shared_win.theme_manager.mode, accent="green")["accent"]
    assert chrome.current_colors()["accent"] == green


def test_the_dots_work_from_the_keyboard_and_have_names(dlg, shared_win) -> None:
    pick = _control(dlg, "appearance.accent")
    assert [b.accessibleName() for b in pick.buttons.values()] == [a.title() for a in ACCENTS]
    pick.buttons["blue"].setFocus()
    QTest.keyClick(pick.buttons["blue"], Qt.Key.Key_Right)
    assert shared_win.controller.settings.get("appearance.accent") == "purple"


def test_resetting_the_accent_moves_the_ring_back(dlg) -> None:
    pick = _control(dlg, "appearance.accent")
    pick.buttons["coral"].click()
    dlg.reset_setting("appearance.accent")
    assert pick.value() == "blue"


def test_the_glow_switch_works_at_once(dlg, shared_win) -> None:
    sw = _control(dlg, "appearance.background_glow")
    assert isinstance(sw, Switch) and isinstance(sw, QCheckBox) and sw.isChecked()
    sw.click()
    assert shared_win.controller.settings.get("appearance.background_glow") is False
    assert not shared_win.slide_light.enabled


def test_a_switch_shows_its_state_and_is_easy_to_hit(app) -> None:
    sw = Switch()
    assert sw.sizeHint().width() >= 36 and sw.sizeHint().height() >= 24
    sw.resize(sw.sizeHint())

    def picture() -> QImage:
        im = QImage(sw.size(), QImage.Format.Format_ARGB32)
        im.fill(0)
        sw.render(im, QPoint(), QRegion(), QWidget.RenderFlag(0))
        return im

    off = picture()
    sw.setChecked(True)
    sw.finish()
    assert picture() != off
    QTest.mouseClick(sw, Qt.MouseButton.LeftButton, pos=QPoint(3, sw.height() // 2))
    assert not sw.isChecked()
