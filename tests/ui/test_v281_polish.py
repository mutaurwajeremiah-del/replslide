"""Finish faults a teacher sees at once: cut-off letters, raw device names, odd icons (v2.8.1 live round)."""
from __future__ import annotations

import re
from collections import Counter
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton


def _pump() -> None:
    for _ in range(3):
        QApplication.processEvents()


def test_no_style_makes_text_bolder_only_while_selected(teacher_win) -> None:
    """Qt measures a button or tab at its normal weight, so bold-when-selected text lost its first
    letter ("eset General Settings") and file tabs read "ma....c"."""
    css = QApplication.instance().styleSheet() or teacher_win.styleSheet()
    weights: dict[str, str] = {}
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    for sel, body in rules:
        m = re.search(r"font-weight:\s*(\d+)", body)
        if m:
            for one in sel.split(","):
                weights[one.strip()] = m.group(1)
    assert weights, "no style sheet found"
    bolder = []
    for sel, weight in weights.items():
        if re.search(r":(checked|selected|default|hover|focus)", sel):
            base = re.sub(r"(?<!:):(checked|selected|default|hover|focus)", "", sel)
            if weights.get(base) != weight:
                bolder.append(sel)
    assert bolder == []


def test_the_set_up_row_shows_its_boxes_whole(teacher_win) -> None:
    w = teacher_win
    w.resize(1366, 768)
    w.show()
    _pump()
    row = w.ribbon_chrome.utility_row
    for box in (w.ribbon_chrome.btn_toolchain_chip, w.ribbon_chrome.lbl_projector_chip, w.workspace_picker.btn_picker):
        top = box.mapTo(row, box.rect().topLeft()).y()
        assert top >= 0 and top + box.height() <= row.height(), box.text()
        assert box.height() >= box.fontMetrics().height() + 4, box.text()  # text, border and a little air


def test_the_projector_chip_never_shows_a_windows_device_path() -> None:
    from ui.widgets.ribbon import format_projector_chip

    screens = [SimpleNamespace(name="\\\\.\\DISPLAY1", is_primary=True), SimpleNamespace(name="\\\\.\\DISPLAY4", is_primary=False)]
    assert format_projector_chip(screens) == ("Projector: Screen 4, connected", True)


def test_the_readiness_check_names_screens_in_plain_words() -> None:
    from application.projector_names import plain_name

    assert plain_name("\\\\.\\DISPLAY4") == "Screen 4"
    assert plain_name("EPSON PJ") == "EPSON PJ"


def test_making_the_window_bigger_does_not_grow_the_terminal(teacher_win) -> None:
    w = teacher_win
    w.resize(1366, 768)
    w.show()
    _pump()
    w.bottom_panel.select_tab("terminal")
    _pump()
    before = w.v_splitter.sizes()[1]
    w.resize(1536, 1000)
    _pump()
    assert abs(w.v_splitter.sizes()[1] - before) <= 2, "the slide and code should get the new room"


def test_no_stray_dot_beside_the_lesson_name(teacher_win) -> None:
    """"LAB / Code      · Sorting Showdown": the title took all the room and pushed the rest away."""
    pane = teacher_win.workbench
    teacher_win.show()
    pane.set_project_name("Sorting Showdown")
    pane.header.set_title("Code")
    _pump()
    title = pane.header.lbl_title
    assert title.text() == "Code"
    assert pane.lbl_project_sep.x() - title.x() <= title.fontMetrics().horizontalAdvance("Code") + 20


def test_ribbon_icons_are_not_used_twice_on_one_tab() -> None:
    from application import ribbon_map as rm

    for tab in rm.TABS:
        icons = Counter(i.icon for g in tab.groups for i in g.items if i.size == "large" and i.icon)
        assert [k for k, n in icons.items() if n > 1] == [], tab.label


def test_the_ribbon_panel_has_no_unpainted_corners(teacher_win) -> None:
    """Its rounded corners were marked "fully painted", so they showed black in light mode."""
    from PySide6.QtCore import Qt

    rc = teacher_win.ribbon_chrome
    teacher_win.show()
    rc.set_display("classic", "tabs_only")
    rc.select_tab("home")
    rc._finish_overlay_open(rc.card.maximumHeight())
    assert rc.overlay_open
    assert not rc.card.testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
    rc.close_overlay(animate=False)


def test_new_project_starts_with_a_free_name_and_fits_its_window(app, tmp_path) -> None:
    from ui.dialogs.new_project_wizard import NewProjectDialog

    (tmp_path / "Lecture_01").mkdir()
    dlg = NewProjectDialog(default_parent_dir=tmp_path)
    assert dlg.name_edit.text() == "Lecture_02"
    dlg.show()
    _pump()
    form, art = dlg._form_width(), dlg.showcase.minimumWidth()
    for width, picture in ((form + art + 4, True), (form + 4, False)):  # the picture gives way first
        dlg.resize(width, 640)
        _pump()
        assert dlg.form_scroll.widget().width() <= dlg.form_scroll.viewport().width(), width
        assert dlg.showcase.isVisible() == picture, (width, dlg.width(), dlg._form_width())
    dlg.close()
    dlg.deleteLater()


def test_the_licences_page_is_formatted_not_raw_markdown(app) -> None:
    from ui.dialogs.system_dialogs import AboutLicensesDialog

    dlg = AboutLicensesDialog("9.9.9", "# Notices\n\n**Package:** `PySide6`\n")
    text = dlg.lic_box.toPlainText()
    dlg.deleteLater()
    assert "Notices" in text and "PySide6" in text
    assert not set("#*`") & set(text)


def test_secondary_buttons_are_not_the_default_button(teacher_win) -> None:
    """Qt makes a dialog's first button the default: Enter in Settings pressed "Reset", and
    "Look Again" was a bright blue bar across the whole window."""
    from ui.language_services_ui import LanguageServicesDialog

    dlg = LanguageServicesDialog(teacher_win.controller, teacher_win)
    dlg.show()
    _pump()
    look = next(b for b in dlg.findChildren(QPushButton) if b.text() == "Look Again")
    assert not look.isDefault() and not look.autoDefault()
    assert look.width() < dlg.width() // 2
    dlg.close()
    dlg.deleteLater()


def test_skill_names_keep_their_ampersand_and_say_things_once(app) -> None:
    from ui.dialogs.skill_studio import checkbox_text, used_when

    assert QCheckBox(checkbox_text("Research & Media Curator")).text() == "Research && Media Curator"
    assert used_when(["research", "video_reference", "module:research", "module:video_reference"]) == "research, video reference"


def test_every_icon_the_app_asks_for_has_a_picture(app) -> None:
    """A missing file is drawn as an empty little square instead of an icon."""
    from pathlib import Path

    from application import ribbon_map as rm
    from ui.ai_studio_page import PROMPT_ICONS

    have = {p.stem for p in (Path(__file__).parents[2] / "resources" / "icons").glob("*.svg")}
    wanted = {i.icon for tab in rm.TABS for g in tab.groups for i in g.items if i.icon} | set(PROMPT_ICONS)
    assert wanted - have == set()


def test_icon_and_text_have_room_between_them(teacher_win) -> None:
    b = teacher_win.ribbon_chrome.command_row.btn_present
    assert b.iconSize().width() >= b.iconSize().height() + 3
    under = next(x for x in teacher_win.ribbon_chrome.pages["home"].findChildren(type(teacher_win.ribbon_chrome.btn_toolchain_chip))
                 if x.property("display") == "large")
    assert under.iconSize().width() == under.iconSize().height(), "icons above their text stay centred"


def test_narrow_table_columns_can_be_narrow(teacher_win) -> None:
    """Qt's smallest column is as wide as the font's widest letter (180 px in ours)."""
    from ui.dialogs.system_dialogs import HelpShortcutsDialog

    dlg = HelpShortcutsDialog({}, teacher_win)
    dlg.show()
    _pump()
    assert dlg.table.horizontalHeader().minimumSectionSize() <= 60
    heads = [dlg.table.horizontalHeaderItem(c).text() for c in range(dlg.table.columnCount())]
    assert "Enabled When" not in heads and dlg.table.verticalHeader().isHidden()
    dlg.close()
    dlg.deleteLater()


def test_the_search_box_shortens_its_words_at_the_end(teacher_win) -> None:
    row = teacher_win.ribbon_chrome.command_row
    teacher_win.show()
    for width in (300, 236, 150, 98):
        row.btn_command_palette.setFixedWidth(width)
        _pump()
        row._fit_palette_text()
        text = row.btn_command_palette.text()
        assert text.startswith("Search") and row.btn_command_palette.sizeHint().width() <= width, (width, text)


def test_template_descriptions_get_two_lines() -> None:
    from PySide6.QtGui import QFont, QFontMetrics

    from ui.widgets.shared_chrome import wrap_lines

    fm = QFontMetrics(QFont())
    text = "Empty studio folder with your choice of workspace and language."
    width = fm.horizontalAdvance(text) * 6 // 10
    lines = wrap_lines(fm, text, width, 2)
    assert len(lines) == 2 and " ".join(lines) == text
    short = wrap_lines(fm, text, width // 3, 2)
    assert len(short) == 2 and short[1].endswith("…") and all(fm.horizontalAdvance(s) <= width // 3 for s in short)


def test_home_icons_start_at_the_top(app) -> None:
    from ui.home_view import ActivityRail
    from PySide6.QtWidgets import QWidget

    host = QWidget()
    host.resize(60, 900)
    rail = ActivityRail(host)
    rail.resize(48, 900)
    host.show()
    _pump()
    assert rail.avatar.y() < 40
    host.close()
    host.deleteLater()


def test_ai_studio_says_the_provider_once(teacher_win) -> None:
    teacher_win.show()
    teacher_win.execute_command("tools.ai_studio")
    _pump()
    page = teacher_win.ai_studio_page
    assert page.sidebar_provider_status.isVisible() != page.header_provider_status.isVisible()
    page.btn_toggle_sidebar.click()
    _pump()
    assert page.sidebar_provider_status.isVisible() != page.header_provider_status.isVisible()
    assert page.ed_audience.cursorPosition() == 0


def test_ai_studio_start_page_fits_its_column(teacher_win) -> None:
    teacher_win.resize(1536, 900)
    teacher_win.show()
    teacher_win.execute_command("tools.ai_studio")
    _pump()
    page = teacher_win.ai_studio_page
    body = page.thread_scroll.widget()
    assert body.width() <= page.thread_scroll.viewport().width(), "Send would be off the right edge"
    assert page.thread_scroll.verticalScrollBar().value() == 0


def test_a_short_file_name_is_shown_whole_on_its_tab(teacher_win) -> None:
    from PySide6.QtWidgets import QStyle, QStyleOptionTab

    teacher_win.resize(1900, 1000)
    teacher_win.show()
    bar = teacher_win.workbench.tab_bar
    while bar.count() > 1:
        bar.removeTab(bar.count() - 1)
    _pump()
    opt = QStyleOptionTab()
    bar.initStyleOption(opt, 0)
    room = bar.style().subElementRect(QStyle.SubElement.SE_TabBarTabText, opt, bar).width()
    assert room >= bar.fontMetrics().horizontalAdvance(bar.tabText(0)), (bar.tabText(0), room, bar.fontMetrics().horizontalAdvance(bar.tabText(0)), bar.tabRect(0), bar.width())
