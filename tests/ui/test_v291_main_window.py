"""2.9.1 stage 2: the main window as drawn (Figma 3:362)."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication, QLabel, QToolButton

from contracts.enums import WorkbenchMode


def _pump(n: int = 6) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _at(w, win) -> QRect:
    return QRect(w.mapTo(win, QPoint(0, 0)), w.size())


@pytest.fixture
def win(shared_win):
    w = shared_win
    w.showNormal()
    w.setGeometry(0, 0, 1366, 736)
    w.file_list.set_open(True)
    w.workbench._show_tool(None)
    w.workbench.set_mode(WorkbenchMode.CODE)
    _pump()
    yield w
    w.file_list.set_open(True)
    _pump()


# -- 2.1, 2.2: the panels ----------------------------------------------------------------------


def test_four_separate_panels_with_equal_gaps(win) -> None:
    files, code = _at(win.workbench.explorer_sidebar, win), _at(win.workbench.code_panel, win)
    slides, bottom = _at(win.stage, win), _at(win.bottom_panel, win)
    assert files.left() == 8 and win.width() - 1 - slides.right() == 8
    assert code.left() - files.right() - 1 == 8 and slides.left() - code.right() - 1 == 8
    assert bottom.top() - code.bottom() - 1 == 8
    assert files.top() == code.top() == slides.top() and files.bottom() == code.bottom() == slides.bottom()
    assert bottom.left() == 8 and win.width() - 1 - bottom.right() == 8


def test_panels_are_filled_and_the_gap_shows_the_window(win) -> None:
    light = win.slide_light
    light.set_enabled(False)
    try:
        _pump()
        img = win.grab().toImage()
        img.setDevicePixelRatio(1.0)
        img = img.scaled(win.size())
        code = _at(win.workbench.code_panel, win)
        assert img.pixelColor(code.right() - 30, code.top() + 3).name() == light.base("bg").name()
        assert img.pixelColor(code.left() - 4, code.center().y()).name() == light.base("chrome-bg").name()
        assert img.pixelColor(code.left() + 1, code.top() + 1).name() == light.base("chrome-bg").name(), "round corner"
        beside_slide = _at(win.stage.canvas, win)
        assert img.pixelColor(beside_slide.left() + 2, beside_slide.center().y()).name() == light.base("bg").name()
    finally:
        light.set_enabled(True)


def test_the_gaps_are_easy_to_grab(win) -> None:
    for split in (win.h_splitter, win.v_splitter, win.workbench.body_splitter):
        handle = split.handle(1)
        thick = handle.width() if split.orientation().name == "Horizontal" else handle.height()
        assert thick >= 10


def test_the_projector_keeps_its_solid_background(win) -> None:
    from ui.panes.stage_pane import _StageCanvas

    assert win.stage.canvas.see_through
    on_projector = win.stage_mode_window.findChildren(_StageCanvas)
    assert on_projector and not any(c.see_through for c in on_projector)


# -- 2.1: one command row ----------------------------------------------------------------------


def test_the_command_row_is_in_the_drawn_order(win) -> None:
    row = win.command_row
    order = [row.btn_files, row.btn_file, *row.tab_buttons.values(), row.btn_command_palette, row.btn_layout,
             row.btn_help, row.btn_run, row.btn_run_menu, row.btn_present]
    xs = [_at(b, win).left() for b in order]
    assert xs == sorted(xs) and all(b.isVisible() for b in order)
    assert row.height() == 50 and win.width() - 1 - _at(row.btn_present, win).right() == 8
    assert row.btn_run.text() == "Run" and row.btn_present.text() == "Present"
    assert "Ctrl+F5" in row.btn_run.toolTip() and "F5" in row.btn_present.toolTip()


def test_search_says_search_and_shows_its_key(win) -> None:
    b = win.command_row.btn_command_palette
    assert b.width() == 200 and b.text() == "Search" and b.key_label == "Alt Q"


@pytest.mark.parametrize("width", [1024, 1366, 1920])
def test_nothing_in_the_command_row_is_cut(win, width) -> None:
    win.setGeometry(0, 0, width, 736)
    _pump()
    row = win.command_row
    for b in (row.btn_file, *row.tab_buttons.values(), row.btn_run, row.btn_present):
        assert b.width() >= b.sizeHint().width(), b.text()
        assert row.rect().contains(QRect(b.mapTo(row, QPoint(0, 0)), b.size())), b.text()


def test_there_is_no_second_row(win) -> None:
    assert not hasattr(win.ribbon_chrome, "utility_row"), "the second row is gone, not only hidden"


def test_the_layout_button_holds_the_views_and_the_set_ups(win) -> None:
    menu = win.layout_menu
    menu.aboutToShow.emit()
    names = [a.text() for a in menu.actions() if a.text()]
    for wanted in ("Split", "Code only", "Slides only"):
        assert wanted in names
    profiles = [a.text() for a in win.workspace_picker.menu.actions() if a.data() not in (None, "__save__")]
    assert profiles
    inside = [a.text() for sub in menu.actions() if sub.menu() for a in sub.menu().actions()]
    assert set(profiles) <= set(inside)


def test_the_layout_menu_changes_the_layout(win) -> None:
    menu = win.layout_menu
    menu.aboutToShow.emit()
    next(a for a in menu.actions() if a.text() == "Slides only").trigger()
    _pump()
    assert win.workbench.isHidden() and win.stage.isVisible()
    menu.aboutToShow.emit()
    assert next(a for a in menu.actions() if a.text() == "Slides only").isChecked()
    win.execute_command("view.restore_split")
    _pump()
    assert win.workbench.isVisible()


# -- 2.3, 2.4: Files and Code ------------------------------------------------------------------


def test_the_files_panel_can_be_hidden_and_brought_back(win) -> None:
    b, files = win.command_row.btn_files, win.workbench.explorer_sidebar
    assert files.isVisible() and b.isChecked()
    b.click()
    _pump()
    assert not files.isVisible() and not b.isChecked() and _at(win.workbench.code_panel, win).left() == 8
    b.click()
    _pump()
    assert files.isVisible() and b.isChecked()


def test_files_have_their_own_colours(win) -> None:
    tree = win.workbench.explorer_sidebar.tree
    seen = {}

    def walk(item):
        if item.childCount() == 0:
            seen[item.text(0)] = item.icon(0)
        for i in range(item.childCount()):
            walk(item.child(i))

    for i in range(tree.topLevelItemCount()):
        walk(tree.topLevelItem(i))

    def colour(icon):
        img = icon.pixmap(15, 15).toImage()
        tones = [img.pixelColor(x, y) for x in range(img.width()) for y in range(img.height())]
        return max(tones, key=lambda c: c.alpha()).hue()

    icons = {n: i for n, i in seen.items() if n in ("main.c", "sort_demo.py", "notes.md")}
    assert len(icons) == 3 and all(not i.isNull() for i in icons.values())
    assert len({colour(i) for i in icons.values()}) == 3


def test_one_header_holds_the_open_files_and_the_view_switch(win) -> None:
    wb = win.workbench
    header = _at(wb.header, win)
    assert header.height() == 48
    for part in (wb.tab_strip, wb.mode_switcher):
        assert part.isVisible() and header.contains(_at(part, win))
    assert [b.text() for b in (wb.btn_mode_code, wb.btn_mode_notes, wb.btn_mode_board)] == ["Code", "Notes", "Board"]
    assert not any(lb.text() in ("LAB", "Lab") and lb.isVisible() for lb in wb.findChildren(QLabel))


def test_the_switch_changes_the_view_and_names_what_is_open(win) -> None:
    wb = win.workbench
    wb.btn_mode_notes.click()
    _pump()
    assert wb.mode is WorkbenchMode.NOTES and not wb.tab_strip.isVisible()
    assert wb.lbl_open_name.isVisible() and wb.lbl_open_name.text() == "notes.md"
    wb.btn_mode_board.click()
    _pump()
    assert wb.mode is WorkbenchMode.BOARD and wb.lbl_open_name.text() == "Whiteboard"
    wb.btn_mode_code.click()
    _pump()
    assert wb.tab_strip.isVisible() and not wb.lbl_open_name.isVisible()


def test_image_is_offered_when_the_lesson_has_a_picture_or_it_is_open(win) -> None:
    wb = win.workbench
    assert wb.btn_mode_image.isVisible() == (wb.image_combo.count() > 0)
    wb.set_mode(WorkbenchMode.IMAGE)
    _pump()
    assert wb.btn_mode_image.isVisible() and wb.btn_mode_image.isChecked()
    wb.set_mode(WorkbenchMode.CODE)


def test_a_file_tab_shows_its_full_name_on_hover(win) -> None:
    wb = win.workbench
    for i, path in enumerate(wb._tab_paths):
        assert path in wb.tab_bar.tabToolTip(i)


# -- 2.5: Slides -------------------------------------------------------------------------------


def test_the_slides_header_has_the_name_and_three_buttons(win) -> None:
    stage = win.stage
    shown = [b for b in stage.header.findChildren(QToolButton) if b.isVisible()]
    assert shown == [stage.btn_spot, stage.btn_annot, stage.btn_max_stage]
    assert not any(lb.text() in ("STAGE", "Stage") and lb.isVisible() for lb in stage.header.findChildren(QLabel))


def test_the_slide_controls_are_one_centred_pill(win) -> None:
    stage = win.stage
    bar, pane = _at(stage.ctrl_bar, win), _at(stage, win)
    assert abs(bar.center().x() - pane.center().x()) <= 2 and bar.width() < pane.width() - 60 and bar.height() == 46
    xs = [_at(b, win).left() for b in (stage.btn_prev, stage.lbl_position, stage.btn_next, stage.btn_sorter,
                                       stage.btn_notes, stage.btn_clicker, stage.btn_timer, stage.lbl_timer)]
    assert xs == sorted(xs)
    assert " of " in stage.lbl_position.text()
    assert not stage.btn_black.isVisible() and not stage.btn_white.isVisible(), "only while presenting"


def test_the_strip_mixes_slides_and_cues_in_lesson_order(win, monkeypatch) -> None:
    from domain.cues import Cue, CueKind

    strip = win.stage.filmstrip
    slides = [s.index for s in win.controller.presentation.view_state().slides]
    assert strip.entries() == [("slide", i) for i in slides]
    cue = win.controller.cues.add(Cue(id="v291", slide=1, kind=CueKind.RUN_FILE, file="src/main.c"))
    _pump()
    try:
        assert strip.entries()[:3] == [("slide", 1), ("cue", "v291"), ("slide", 2)]
        assert strip.cue_text("v291") == "Run main.c"
        done = []
        monkeypatch.setattr(win.cue_ui.applier, "apply_cue", done.append)
        strip.cue_clicked.emit("v291")
        _pump()
        assert [c.id for c in done] == ["v291"]
    finally:
        win.controller.cues.remove(cue.id)
        _pump()
    assert strip.entries() == [("slide", i) for i in slides]


# -- 2.6: bottom panel -------------------------------------------------------------------------


def test_problem_filters_sit_in_the_header_only_with_problems(win) -> None:
    bp = win.bottom_panel
    bp.select_tab("problems")
    _pump()
    header = _at(bp.header, win)
    assert header.height() == 46
    assert [b.text() for b in bp.filter_buttons.values()] == ["All", "Errors", "Differences"]
    assert all(b.isVisible() and header.contains(_at(b, win)) for b in bp.filter_buttons.values())
    bp.select_tab("terminal")
    _pump()
    assert not any(b.isVisible() for b in bp.filter_buttons.values())


def test_the_quick_filters_drive_the_sections(win) -> None:
    bp = win.bottom_panel
    try:
        bp.filter_buttons["errors"].click()
        assert [k for k, b in bp._section_buttons.items() if b.isChecked()] == bp.sections_for("errors")
        bp.filter_buttons["differences"].click()
        assert [k for k, b in bp._section_buttons.items() if b.isChecked()] == bp.sections_for("differences")
    finally:
        bp.filter_buttons["all"].click()
    assert all(b.isChecked() for b in bp._section_buttons.values())


def test_an_idle_panel_does_not_say_idle(win) -> None:
    bp = win.bottom_panel
    bp.clear_terminal()
    _pump()
    assert not bp.lbl_status_chip.isVisible()


# -- 2.7: status bar ---------------------------------------------------------------------------


def test_the_status_bar_is_in_plain_words(win) -> None:
    assert win.statusBar().height() == 28
    assert win.lbl_caret.text().startswith("Line ") and ", column " in win.lbl_caret.text()
    assert win.lbl_projector_status.isVisible() and win.lbl_projector_status.text() == "Projector not connected"
    assert not hasattr(win, "lbl_encoding")
    xs = [_at(w, win).left() for w in (win.lbl_save_pill, win.btn_problems, win.lbl_caret, win.btn_toolchain,
                                       win.lbl_projector_status, win.btn_theme_toggle)]
    assert xs == sorted(xs)


# -- what the first real picture showed ----------------------------------------------------------


def test_switches_have_round_ends(win) -> None:
    from PySide6.QtGui import QImage, QRegion
    from PySide6.QtWidgets import QWidget

    for box in (win.workbench.mode_switcher, win.bottom_panel.size_switch):
        assert box.height() == 36, box
        im = QImage(box.size(), QImage.Format.Format_ARGB32)
        im.fill(0)
        box.render(im, QPoint(), QRegion(), QWidget.RenderFlag(0))
        assert im.pixelColor(1, 1).alpha() < 40, f"square corner on {box}"
        assert im.pixelColor(box.width() // 2, 1).alpha() > 200, f"no background on {box}"


def test_open_files_fit_without_arrows(win) -> None:
    """Two short names and the plus button have room beside the switch at 1366."""
    bar = win.workbench.tab_bar
    if bar.count() < 2:
        pytest.skip("the sample opens fewer files")
    assert sum(bar.tabSizeHint(i).width() for i in range(2)) <= bar.width() + 1
    assert not win.workbench.btn_overflow.isVisible()


def test_the_backend_pill_is_as_wide_as_its_words(win) -> None:
    from PySide6.QtWidgets import QStyle, QStyleOptionComboBox

    combo = win.stage.mode_combo
    before = combo.currentIndex()
    combo.blockSignals(True)
    try:
        for i in range(combo.count()):
            combo.setCurrentIndex(i)
            win.stage._fit_mode_pill()
            words = combo.fontMetrics().horizontalAdvance(combo.currentText())
            opt = QStyleOptionComboBox()
            combo.initStyleOption(opt)
            opt.rect = combo.rect()
            room = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, opt,
                                                QStyle.SubControl.SC_ComboBoxEditField, combo).width()
            assert words <= room - 2 and room <= words + 14, combo.currentText()
    finally:
        combo.setCurrentIndex(before)
        combo.blockSignals(False)
        win.stage._fit_mode_pill()


def test_growth_is_said_in_words() -> None:
    from ui.complexity_hint import growth_words

    assert growth_words("O(n²)") == "Time grows as n²"
    assert growth_words("O(n log n)") == "Time grows as n log n"
    assert growth_words("O(1)") == "Time stays the same"


def test_the_clock_is_not_shown_twice(win) -> None:
    assert win.stage.lbl_timer.isVisible() and not win.lbl_status_timer.isVisible()
    win.execute_command("view.max_workbench")
    _pump()
    assert win.lbl_status_timer.isVisible(), "with the slides hidden, the status bar keeps the time"
    win.execute_command("view.restore_split")
    _pump()
    assert not win.lbl_status_timer.isVisible()


def test_the_title_bar_takes_the_window_colour() -> None:
    from ui.studio_art import caption_colorref

    assert caption_colorref("#17181A") == 0x1A1817  # Windows wants blue, green, red


def test_file_names_are_whole_in_their_tabs(win) -> None:
    from PySide6.QtWidgets import QStyle, QStyleOptionTab

    bar = win.workbench.tab_bar
    for i in range(min(2, bar.count())):
        opt = QStyleOptionTab()
        bar.initStyleOption(opt, i)
        room = bar.style().subElementRect(QStyle.SubElement.SE_TabBarTabText, opt, bar).width()
        assert room >= bar.fontMetrics().horizontalAdvance(bar.tabText(i)), bar.tabText(i)


def test_problems_show_the_list_and_nothing_twice(win) -> None:
    """The header's All, Errors and Differences choose; the rest is one button away."""
    bp = win.bottom_panel
    bp.select_tab("problems")
    _pump()
    try:
        assert not bp.problem_chips.isVisible() and bp.problems_tree.isHeaderHidden()
        assert bp.btn_problem_options.isVisible()
        bp.btn_problem_options.click()
        _pump()
        assert bp.problem_chips.isVisible() and bp.chk_show_dismissed.isVisible()
        bp.btn_problem_options.click()
    finally:
        bp.select_tab("terminal")
        _pump()
    assert not bp.btn_problem_options.isVisible()


def test_good_news_does_not_take_a_row_over_the_slide(win) -> None:
    from dataclasses import replace

    from contracts.enums import BackendMode, SessionState

    st = win.controller.presentation.view_state()
    win.stage.apply_state(replace(st, backend_mode=BackendMode.COM_LIVE, session_state=SessionState.READY))
    assert win.stage.cap_banner.isHidden()
    win.stage.apply_state(st)


def test_empty_problem_groups_are_left_out(win) -> None:
    from contracts.view_states import ProblemsViewState

    bp = win.bottom_panel
    state = win.controller.problems.view_state() if hasattr(win.controller, "problems") else ProblemsViewState()
    texts = [bp.problems_proxy.data(bp.problems_proxy.index(r, 0)) for r in range(bp.problems_proxy.rowCount())]
    assert texts and not any("(0)" in t for t in texts)
    bp.apply_problems_state(ProblemsViewState())
    assert bp.problems_proxy.rowCount() == 0 and not bp.lbl_no_problems.isHidden()
    bp.apply_problems_state(state)
    if state.items:
        assert bp.lbl_no_problems.isHidden()


def test_the_search_icon_is_level_with_the_words(win) -> None:
    from ui.widgets.controls import SearchField

    box = win.workbench.explorer_sidebar.ed_filter
    assert isinstance(box, SearchField) and isinstance(win.workbench.explorer_sidebar.ed_search, SearchField)
    assert abs(box.icon_rect().center().y() - box.rect().center().y()) <= 1
    assert box.textMargins().left() >= 20


@pytest.mark.parametrize("width", [1024, 1366])
def test_the_view_switch_and_the_open_file_are_never_cut(win, width) -> None:
    win.setGeometry(0, 0, width, 640)
    _pump()
    wb = win.workbench
    for b in (wb.btn_mode_code, wb.btn_mode_notes, wb.btn_mode_board):
        assert b.width() >= b.sizeHint().width(), b.text()
    bar = wb.tab_bar
    tab = bar.tabRect(bar.currentIndex())
    assert bar.rect().contains(tab), (bar.rect(), tab)
    assert not [c for c in bar.findChildren(QToolButton) if c.isVisible() and c.width() > 2 and c.arrowType() != Qt.ArrowType.NoArrow]
    assert all(bar.count() < 2 or wb.btn_overflow.isVisible() or bar.rect().contains(bar.tabRect(i)) for i in range(bar.count()))


def test_new_file_stands_right_after_the_last_open_file(win) -> None:
    win.setGeometry(0, 0, 1366, 736)
    _pump()
    wb = win.workbench
    last = wb.tab_bar.mapTo(wb, wb.tab_bar.tabRect(wb.tab_bar.count() - 1).topRight()).x()
    assert 0 <= wb.btn_new_file.mapTo(wb, QPoint(0, 0)).x() - last <= 16
