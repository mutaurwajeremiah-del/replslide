"""v2.4.2 Settings clean-up (the user's video, 2026-12-18): a grouped sidebar with section
headings and icons, tabs across the top of long categories, and repeated blocks folded so
only the one being changed is open. Search, resets and show_category keep working."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QTabWidget

from contracts.settings_schema import SETTINGS_TABLE
from core.settings import SettingsStore
from ui.dialogs.settings_dialog import _HIDDEN_KEYS, ROLE_CATEGORY, ROLE_ICON, SettingsDialog


_OPEN: list[SettingsDialog] = []


@pytest.fixture(autouse=True)
def _close_dialogs():
    """A parentless dialog left on screen steals key routing from later tests' main windows."""
    yield
    from PySide6.QtWidgets import QApplication

    while _OPEN:
        dlg = _OPEN.pop()
        dlg.close()
        dlg.deleteLater()
    QApplication.processEvents()


def _dialog(tmp_path: Path) -> SettingsDialog:
    dlg = SettingsDialog(SettingsStore(tmp_path / "settings.json"))
    _OPEN.append(dlg)
    return dlg


def _rows(dlg: SettingsDialog) -> list[tuple[str, str]]:
    """("header", title) or ("category", name) for each sidebar row, in order."""
    out = []
    for i in range(dlg.cat_list.count()):
        it = dlg.cat_list.item(i)
        cat = it.data(ROLE_CATEGORY)
        out.append(("category", cat) if cat else ("header", it.text()))
    return out


def test_sidebar_groups_every_category_under_a_heading_with_an_icon(app, tmp_path: Path) -> None:
    dlg = _dialog(tmp_path)
    rows = _rows(dlg)
    headers = [t for k, t in rows if k == "header"]
    assert headers == ["WORKSPACE", "TEACHING", "CODE", "AI & PRIVACY"]
    assert rows[0][0] == "header", "the list starts with a heading"
    cats = [t for k, t in rows if k == "category"]
    expected = list(dict.fromkeys(s.category for s in SETTINGS_TABLE))
    assert sorted(cats) == sorted(expected) and len(cats) == len(set(cats)), "each category once"
    for i in range(dlg.cat_list.count()):
        it = dlg.cat_list.item(i)
        if it.data(ROLE_CATEGORY):
            assert it.data(ROLE_ICON), f"{it.text()} has an icon"
            assert it.flags() & Qt.ItemFlag.ItemIsSelectable
        else:
            assert not it.flags() & Qt.ItemFlag.ItemIsSelectable, "headings can't be chosen"


def test_arrow_keys_step_over_the_headings(app, tmp_path: Path) -> None:
    dlg = _dialog(tmp_path)
    rows = _rows(dlg)
    last_of_first_group = max(i for i, (k, _t) in enumerate(rows) if k == "category" and i < [
        j for j, (kk, _tt) in enumerate(rows) if kk == "header"][1])
    dlg.cat_list.setCurrentRow(last_of_first_group)
    dlg.cat_list.setFocus()
    QTest.keyClick(dlg.cat_list, Qt.Key.Key_Down)
    assert dlg.cat_list.currentItem().data(ROLE_CATEGORY) == rows[last_of_first_group + 2][1]
    assert dlg.current_category() == rows[last_of_first_group + 2][1]


def test_long_categories_get_tabs_and_short_ones_do_not(app, tmp_path: Path) -> None:
    dlg = _dialog(tmp_path)
    tabs = dlg.category_tabs("Editor")
    assert isinstance(tabs, QTabWidget)
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Text", "Editing", "Saving", "Notes"]
    for cat in ("AI Studio", "Presentation", "Annotation", "Run & Build", "Appearance"):
        assert dlg.category_tabs(cat) is not None, cat
    for cat in ("General", "Display", "Advanced & Privacy", "Notes", "Clip Studio"):
        assert dlg.category_tabs(cat) is None, cat


def test_every_offered_setting_is_placed_exactly_once(app, tmp_path: Path) -> None:
    dlg = _dialog(tmp_path)
    offered = [s.key for s in SETTINGS_TABLE
               if s.key not in _HIDDEN_KEYS and s.category != "Keyboard" and s.kind != "action"]
    assert sorted(dlg._controls) == sorted(offered)
    placed = dlg.placed_keys()
    assert sorted(placed) == sorted(set(placed)), "no setting shown twice"
    assert set(offered) <= set(placed)


def test_repeated_blocks_fold_and_open_one_at_a_time(app, tmp_path: Path) -> None:
    dlg = _dialog(tmp_path)
    folds = dlg.folds("Annotation")
    assert [f.title for f in folds] == ["Spotlight look", "Spotlight behaviour"]
    assert not any(f.is_open() for f in folds), "folded until needed"
    look, behaviour = folds
    look.header.click()
    assert look.is_open() and look.header.isChecked()
    assert look.header.accessibleName() == "Spotlight look, expanded"
    behaviour.header.click()
    assert behaviour.is_open() and not look.is_open(), "opening one folds the other"
    behaviour.header.setFocus()
    QTest.keyClick(behaviour.header, Qt.Key.Key_Space)
    assert not behaviour.is_open()
    assert [f.title for f in dlg.folds("AI Studio")] == ["Audience", "Lesson format"]
    assert [f.title for f in dlg.folds("Run & Build")] == ["Run limits", "Code Lens limits"]


def test_search_reaches_into_tabs_and_folds_and_clears_back(app, tmp_path: Path) -> None:
    dlg = _dialog(tmp_path)
    dlg.show_category("General")
    dlg.search_input.setText("spotlight")
    assert dlg.current_category() == "Annotation", "jumps to a category with a match"
    tabs = dlg.category_tabs("Annotation")
    assert tabs.tabText(tabs.currentIndex()) == "Spotlight"
    assert all(f.is_open() for f in dlg.folds("Annotation")), "matches are never folded away"
    visible = {dlg.cat_list.item(i).data(ROLE_CATEGORY) for i in range(dlg.cat_list.count())
               if not dlg.cat_list.item(i).isHidden()}
    assert "Annotation" in visible and "Editor" not in visible
    dlg.search_input.setText("")
    hidden = [dlg.cat_list.item(i).text() for i in range(dlg.cat_list.count()) if dlg.cat_list.item(i).isHidden()]
    assert hidden == []
    assert all(tabs.isTabVisible(i) for i in range(tabs.count()))
    assert not any(f.is_open() for f in dlg.folds("Annotation")), "folds close again after a search"


def test_show_category_and_category_reset_still_work(app, tmp_path: Path) -> None:
    dlg = _dialog(tmp_path)
    assert dlg.show_category("Annotation") and dlg.current_category() == "Annotation"
    assert dlg.show_category("Keyboard") and dlg.current_category() == "Keyboard"
    assert not dlg.show_category("No such category")
    for cat in dict.fromkeys(s.category for s in SETTINGS_TABLE):
        if cat != "Keyboard" and any(s.key not in _HIDDEN_KEYS and s.kind != "action"
                                     for s in SETTINGS_TABLE if s.category == cat):
            assert cat in dlg._category_reset_buttons, cat


def test_every_reset_button_fits_inside_its_page(app, tmp_path: Path) -> None:
    """No sideways scrolling: long names wrap, so a row's reset button is never cut off."""
    from PySide6.QtWidgets import QApplication, QScrollArea

    dlg = _dialog(tmp_path)
    dlg.show()
    # The offscreen test screen is 800x600, which clamps the dialog to ~600 px; the smallest
    # supported real screen (1366x768 at 150%) leaves it far wider. Measure at a real width.
    dlg.resize(760, 560)
    seen = set()
    for cat in dict.fromkeys(s.category for s in SETTINGS_TABLE):
        if cat == "Keyboard":
            continue
        dlg.show_category(cat)
        tabs = dlg.category_tabs(cat)
        for t in range(tabs.count() if tabs else 1):
            if tabs:
                tabs.setCurrentIndex(t)
            for f in dlg.folds(cat):
                f.set_open(True)
            QApplication.processEvents()
            page = dlg.pages.currentWidget()
            for scroll in page.findChildren(QScrollArea):
                if not scroll.isVisible():
                    continue
                view = scroll.viewport()
                for key, btn in dlg._reset_buttons.items():
                    if btn.isVisible() and view.isAncestorOf(btn):
                        seen.add(key)
                        right = btn.mapTo(view, btn.rect().topRight()).x()
                        assert right <= view.width(), f"{key} reset button cut off in {cat}"
    assert seen == set(dlg._reset_buttons), "every reset button was checked"
