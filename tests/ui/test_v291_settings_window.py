"""2.9.1, plan 7.1: Settings as drawn, with one page per subject, small headings, plain words and a reset for each page."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton, QTableWidget

from contracts.settings_schema import SETTINGS_BY_KEY, SETTINGS_TABLE
from core.settings import SettingsStore
from ui.dialogs.settings_dialog import _HIDDEN_KEYS, ROLE_CATEGORY, SettingsDialog
from ui.labels import settings as words
from ui.widgets.dialog_shell import DialogShell


@pytest.fixture
def dlg(app, tmp_path: Path):
    d = SettingsDialog(SettingsStore(tmp_path / "settings.json"))
    d.show()
    d.resize(860, 640)
    QApplication.processEvents()
    yield d
    d.close()
    d.deleteLater()
    QApplication.processEvents()


def _shown(d, kind=QLabel) -> list[str]:
    return [w.text() for w in d.pages.currentWidget().findChildren(kind) if w.isVisible() and w.text()]


def _offered() -> list:
    return [s for s in SETTINGS_TABLE if s.key not in _HIDDEN_KEYS and s.category != "Keyboard"]


def test_it_is_the_drawn_window(dlg) -> None:
    assert isinstance(dlg, DialogShell) and dlg.lbl_title.text() == "Settings"
    names = [dlg.cat_list.item(i).text() for i in range(dlg.cat_list.count())]
    assert names == ["Workspace", "General", "Appearance", "Display", "Keyboard", "Teaching", "Presentation", "Annotation", "Notes",
                     "Clip Studio", "Code", "Editor", "Run and build", "AI and privacy", "AI Studio", "Advanced and privacy"]
    assert dlg.search_input.placeholderText() == "Search settings"
    assert dlg.search_input.parentWidget().width() <= 210


def test_a_page_has_its_name_small_headings_and_a_line_under_each_name(dlg) -> None:
    dlg.show_category("General")
    texts = _shown(dlg)
    assert texts[0] == "General"
    for said in ("Starting up", "Files", "Home screen", "Open my last project", "Skip Home when ReplSlide starts", "Recent projects to show"):
        assert said in texts, said
    assert "Reset this page" in _shown(dlg, QPushButton)


def test_every_setting_has_a_place_and_plain_words(dlg) -> None:
    placed = [k for secs in words.SECTIONS.values() for _t, keys in secs for k in keys]
    assert len(placed) == len(set(placed)), "nothing twice"
    assert set(placed) == {s.key for s in _offered()} == set(words.WORDS)
    for spec in _offered():
        assert spec.key in words.SECTIONS[spec.category][0][1] or any(spec.key in keys for _t, keys in words.SECTIONS[spec.category])
        name, line = words.WORDS[spec.key]
        assert name and not re.search(r"[—;_\[\]]|\(|on external|debounce", name + line), (spec.key, name, line)
        assert len(name) <= 48, name


def test_every_choice_is_in_words(dlg) -> None:
    for spec in _offered():
        if spec.kind == "enum" and spec.key not in ("appearance.accent", "appearance.theme"):
            box = dlg._controls[spec.key][1]
            assert isinstance(box, QComboBox)
            said = [box.itemText(i) for i in range(box.count())]
            assert len(set(said)) == len(said), (spec.key, said)
            assert all(t and "_" not in t and t[0] == t[0].upper() for t in said), (spec.key, said)
            assert [box.itemData(i) for i in range(box.count())] == list(spec.choices)


def test_the_theme_is_three_cards(dlg, tmp_path) -> None:
    dlg.show_category("Appearance")
    pick = dlg._controls["appearance.theme"][1]
    assert [c.accessibleName() for c in pick.cards.values()] == ["System", "Light", "Dark"]
    QTest.mouseClick(pick.cards["dark"], Qt.MouseButton.LeftButton)
    assert dlg._store.get("appearance.theme") == "dark" and pick.value() == "dark"
    dlg.reset_setting("appearance.theme")
    assert pick.value() == "system" and [n for n, c in pick.cards.items() if c.isChecked()] == ["system"]
    pick.cards["system"].setFocus()
    QTest.keyClick(pick.cards["system"], Qt.Key.Key_Right)
    assert dlg._store.get("appearance.theme") == "light"


def test_the_reset_arrow_shows_only_after_a_change_and_nothing_moves(dlg) -> None:
    dlg.show_category("General")
    key = "general.open_last_project"
    _spec, switch = dlg._controls[key]
    arrow = dlg._reset_buttons[key]
    assert not arrow.isVisible()
    before = switch.mapTo(dlg, QPoint())
    switch.click()
    QApplication.processEvents()
    assert arrow.isVisible() and arrow.isEnabled() and switch.mapTo(dlg, QPoint()) == before
    arrow.click()
    assert switch.isChecked() is SETTINGS_BY_KEY[key].default and not arrow.isVisible()


def test_reset_this_page_is_off_until_something_on_it_changed(dlg) -> None:
    dlg.show_category("Editor")
    b = dlg._category_reset_buttons["Editor"]
    assert not b.isEnabled()
    dlg._controls["editor.word_wrap"][1].click()
    assert b.isEnabled()
    dlg.confirm = lambda *_a: True
    b.click()
    assert dlg._store.get("editor.word_wrap") is False and not b.isEnabled()


def test_search_finds_the_new_words_the_old_ones_and_says_when_there_is_nothing(dlg) -> None:
    for typed, page in (("palm", "Annotation"), ("debounce", "Editor"), ("run.timeout_s", "Run & Build"), ("skip home", "General")):
        dlg.search_input.setText(typed)
        QApplication.processEvents()
        assert dlg.current_category() == page, typed
    texts = _shown(dlg)
    assert "Open my last project" in texts and "Home screen" not in texts, "headings with nothing under them go away"
    dlg.search_input.setText("zzzz")
    QApplication.processEvents()
    assert dlg.lbl_nothing.isVisible() and "zzzz" in dlg.lbl_nothing.text()
    dlg.search_input.setText("")
    QApplication.processEvents()
    assert not dlg.lbl_nothing.isVisible() and dlg.pages.isVisible()


def test_nothing_is_cut_off_on_any_page(themed, dlg) -> None:
    from PySide6.QtWidgets import QScrollArea

    for cat in words.SECTIONS:
        dlg.show_category(cat)
        QApplication.processEvents()
        scroll = dlg.pages.currentWidget().findChild(QScrollArea)
        view = scroll.viewport()
        assert scroll.widget().width() <= view.width(), cat
        for spec, ctrl in dlg._controls.values():
            if spec.category == cat:
                assert ctrl.mapTo(view, ctrl.rect().topRight()).x() <= view.width(), spec.key
        for lbl in scroll.widget().findChildren(QLabel):
            if lbl.isVisible() and lbl.objectName() in ("rowTitle", "rowLine"):
                need = lbl.heightForWidth(lbl.width()) if lbl.wordWrap() else lbl.sizeHint().height()
                assert lbl.height() >= need - 1, (cat, lbl.text(), lbl.size())
                if not lbl.wordWrap():
                    assert lbl.width() >= lbl.sizeHint().width() - 1, (cat, lbl.text())


def test_the_keyboard_page_is_a_clean_list(dlg) -> None:
    dlg.show_category("Keyboard")
    assert not dlg.findChildren(QTableWidget)
    dlg.capture_chord = lambda *_a: "Ctrl+Alt+9"
    dlg.kb_list.select("help.about")
    dlg.kb_list.setFocus()
    QTest.keyClick(dlg.kb_list, Qt.Key.Key_Return)
    assert dlg._store.get("keyboard.overrides") == {"help.about": "Ctrl+Alt+9"}
    assert dlg.kb_list.keys_of("help.about") == "Ctrl+Alt+9"
    dlg.search_input.setText("ctrl+alt+9")
    assert dlg.kb_list.shown_ids() == ["help.about"] and dlg.current_category() == "Keyboard"


def test_resetting_the_keyboard_page_asks_first(dlg) -> None:
    dlg._store.set("keyboard.overrides", {"help.about": "Ctrl+Alt+9"})
    dlg.sync_from_store()
    asked: list[str] = []
    dlg.confirm = lambda title, _t: (asked.append(title), len(asked) > 1)[1]
    b = dlg._category_reset_buttons["Keyboard"]
    b.click()
    assert asked and dlg._store.get("keyboard.overrides")
    b.click()
    assert not dlg._store.get("keyboard.overrides") and not b.isEnabled()


def test_picture_keys_can_be_reached(dlg) -> None:
    asked: list[str] = []
    dlg.action_triggered.connect(asked.append)
    dlg.show_category("AI Studio")
    next(b for b in dlg.findChildren(QPushButton) if b.accessibleName() == "Picture keys").click()
    assert asked == ["ai_studio.picture_keys"]


def test_the_side_list_marks_the_page_in_grey(dlg) -> None:
    dlg.show_category("Notes")
    assert dlg.cat_list.currentItem().data(ROLE_CATEGORY) == "Notes"
