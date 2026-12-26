"""v2.9.0 part 4: the tools, at the size of the lecturer's laptop (1280x720)."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QApplication, QComboBox, QLabel, QToolButton

from contracts.commands import COMMAND_TABLE


def _pump(n: int = 8) -> None:
    for _ in range(n):
        QApplication.processEvents()


@pytest.fixture
def win(shared_win):
    w = shared_win
    w.showNormal()
    w.setGeometry(0, 0, 1280, 672)
    w.file_list.set_open(True)
    w.workbench.show_code()
    _pump()
    yield w
    w.toast.dismiss(animate=False)
    for key in list(w.workbench._tool_keys):
        w.workbench.close_tool_tab(key)
    for page in (w.bottom_panel.lens, w.bottom_panel.visualizer, w.bottom_panel.bench_page, getattr(w, "_complexity_widget", None)):
        if page is not None and page.parent() is None:
            page.setParent(w.bottom_panel)  # the tests' tidy-up deletes hidden windows without a parent
            page.hide()
    _pump()


def _cut(page) -> list[str]:
    """Names of the controls that show less than their text needs, or lie outside the page."""
    out = []
    for w in page.findChildren((QAbstractButton)) + page.findChildren(QComboBox) + page.findChildren(QAbstractSpinBox):
        if not w.isVisible() or w.parent().inherits("QTabBar") or w.objectName().startswith("qt_"):
            continue
        if w.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents):
            continue  # a picture, not a control
        name = (w.text() if hasattr(w, "text") else "") or w.accessibleName() or type(w).__name__
        need = w.minimumSizeHint().width()
        spot = QRect(w.mapTo(page, QPoint(0, 0)), w.size())
        icon_only = isinstance(w, QToolButton) and w.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
        if w.width() < (w.iconSize().width() + 8 if icon_only else need):
            out.append(f"{name}: {w.width()} of {need} px")
        elif spot.right() > page.width() or spot.bottom() > page.height():
            out.append(f"{name}: outside the page")
    return out


# -- 22: the Execution Lens beside the code ------------------------------------------

@pytest.mark.parametrize("height", (672, 1000))
def test_the_execution_lens_opens_beside_the_code(win, height) -> None:
    wb = win.workbench
    win.setGeometry(0, 0, 1280, height)
    win.execute_command("tools.execution_lens")
    _pump()
    lens = win.bottom_panel.lens
    assert wb.editor.isVisible() and lens.isVisible()
    code, tool = (QRect(w.mapTo(wb, QPoint(0, 0)), w.size()) for w in (wb.editor, lens))
    assert not code.intersects(tool), "next to each other, not on top"
    assert code.width() >= 280 and code.height() >= 120
    assert not _cut(lens)
    assert wb.code_overlay.geometry() == wb.editor_host.rect(), "the pen covers the code it draws on"


def test_closing_the_lens_gives_the_code_its_page_back(win) -> None:
    wb = win.workbench
    before = wb.editor_host.width()
    listed = wb.explorer_sidebar.isVisible()
    win.execute_command("tools.execution_lens")
    _pump()
    wb.close_tool_tab("lens")
    _pump()
    assert wb.editor_host.isVisible() and not wb.tool_stack.isVisible()
    assert wb.explorer_sidebar.isVisible() is listed, "the file list comes back by itself"
    assert abs(wb.editor_host.width() - before) <= 4


def test_other_tools_still_have_the_page_to_themselves(win) -> None:
    win.execute_command("tools.visualizer")
    _pump()
    assert win.bottom_panel.visualizer.isVisible() and not win.workbench.editor_host.isVisible()


# -- 23: both studios fit ---------------------------------------------------------------

def test_complexity_studio_fits_the_laptop(win) -> None:
    page = win._open_complexity_studio()
    _pump()
    assert page.isVisible()
    assert not _cut(page)
    for path in page.versions.paths():
        name = page.versions.row(path).lbl_title
        assert name.width() >= name.fontMetrics().horizontalAdvance(name.text()), f"{path} can be read"
    page._show_page(1)
    page.table.show()
    _pump()
    assert not _cut(page)
    assert page.chart.height() >= 120
    head = page.table.horizontalHeader()
    for c in (0, 1, 4, 6, 7):
        text = page.table.horizontalHeaderItem(c).text()
        assert head.sectionSize(c) >= head.fontMetrics().horizontalAdvance(text) + 8, text
    assert head.sectionSize(0) >= 130, "the file's name"


def test_clip_studio_fits_the_laptop(win) -> None:
    from ui.clip_studio import ClipStudioDialog

    dlg = ClipStudioDialog(win.controller, [], win)
    try:
        small = dlg.minimumSizeHint()
        assert small.height() <= 600 and small.width() <= 1100, small
        dlg.fit_to(QRect(0, 0, 1280, 680))  # the laptop, without the taskbar
        assert dlg.height() <= 640 and dlg.width() <= 1260
        dlg.show()
        _pump()
        assert not _cut(dlg)
    finally:
        dlg.close()
        dlg.deleteLater()


# -- 24: one Machine Readiness -----------------------------------------------------------

def test_there_is_one_machine_readiness_and_no_environment() -> None:
    from application import ribbon_map as rm

    ids = [c.id for c in COMMAND_TABLE]
    assert "tools.machine_readiness" in ids and "tools.environment" not in ids
    shown = [i.command_id for t in rm.TABS for g in t.groups for i in g.items]
    assert shown.count("tools.machine_readiness") == 1 and "tools.environment" not in shown


def test_machine_readiness_opens_its_window_in_a_lesson(win, monkeypatch) -> None:
    opened = []
    monkeypatch.setattr(win, "_open_environment_dialog", lambda: opened.append(1))
    win.execute_command("tools.machine_readiness")
    assert opened == [1]


def test_the_window_has_the_same_name_as_the_button(win) -> None:
    from ui.dialogs.help_dialogs import EnvironmentDetailsDialog

    dlg = EnvironmentDetailsDialog(win.controller.environment_view(), win)
    assert dlg.windowTitle() == "Machine readiness"
    dlg.deleteLater()


# -- 25: plain explanations, and one name for what students see ------------------------------

@pytest.mark.parametrize("command, words", (
    ("tools.visualizer", "moving bars"),
    ("tools.execution_lens", "line by line"),
    ("edit.pace_along", "next line"),
    ("cue.add_for_slide", "reminder"),
    ("cue.list", "reminder"),
))
def test_the_toolbar_says_what_a_tool_does(win, command, words) -> None:
    tips = [b.toolTip() for b in win.ribbon_chrome.all_buttons() if b.command_id == command]
    assert tips and all(words in t for t in tips), tips


def test_the_pages_themselves_explain_too(win) -> None:
    from ui.cue_ui import CueListDialog

    assert "moving bars" in win.bottom_panel.visualizer.lbl_empty.text()
    assert "line by line" in win.bottom_panel.lens.lbl_empty.text()
    dlg = CueListDialog(win, win.cue_ui)
    assert any("reminder" in lb.text() for lb in dlg.findChildren(QLabel))
    dlg.deleteLater()


def test_help_explains_them_as_well(win) -> None:
    from ui.dialogs.help_dialogs import HelpShortcutsDialog

    dlg = HelpShortcutsDialog({}, win)
    dlg.filter_edit.setText("moving bars")
    assert len(dlg.list.shown_ids()) == 1
    dlg.deleteLater()


def test_one_name_for_what_students_see(win) -> None:
    from contracts.settings_schema import SETTINGS_BY_KEY

    assert SETTINGS_BY_KEY["display.projector_source"].label.startswith("Students see")
    win._set_projector_source("code")
    QTest.qWait(30)
    assert win.toast.lbl_msg.text().startswith("Students see: ")
    labels = [c.label for c in COMMAND_TABLE if c.id == "projector.next_source"]
    assert "Students See" in labels[0]
    assert "tudents see" in win.stage_mode_window.btn_source.toolTip()
    win._set_projector_source("follow")
    if win.stage_mode_window.isVisible():
        win._toggle_stage_mode()
