"""2.9.0: the main window. File list, tabs, search, pop-ups, notes, pictures, problems."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from contracts.enums import WorkbenchMode


def _pump(n: int = 6) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _rect(w) -> QRect:
    return QRect(w.mapToGlobal(QPoint(0, 0)), w.size())


@pytest.fixture
def win(shared_win):
    w = shared_win
    w.showNormal()
    w.setGeometry(0, 0, 1280, 672)
    w.file_list.set_open(True)
    w.workbench._show_tool(None)
    _pump()
    yield w
    w.toast.dismiss(animate=False)
    if w.code_focus.active:
        w.code_focus.exit()
    w.stage.show()
    w.workbench._show_tool(None)
    w.showNormal()
    w.setGeometry(0, 0, 1280, 672)
    _pump()


# -- 14: the file list ------------------------------------------------------------

def test_the_file_list_never_covers_the_code_when_a_lesson_opens(teacher_win) -> None:
    wb = teacher_win.workbench
    teacher_win.showNormal()
    teacher_win.setGeometry(0, 0, 1280, 672)
    _pump()
    assert wb.explorer_sidebar.isVisible()
    assert wb.code_panel.x() >= wb.explorer_sidebar.geometry().right()
    assert wb.code_panel.geometry().right() <= wb.body_splitter.width()


def test_one_button_closes_and_reopens_the_file_list(win) -> None:
    wb, bar, files = win.workbench, win.workbench.explorer_sidebar, win.command_row.btn_files
    assert files.isVisible() and files.isChecked()
    files.click()
    _pump()
    assert not bar.isVisible() and files.isVisible() and not files.isChecked()
    assert wb.code_panel.x() == 0, "the code takes the room"
    wb.set_mode(WorkbenchMode.NOTES)
    _pump()
    assert files.isVisible(), "also from Notes, Board and Image"
    files.click()
    _pump()
    assert bar.isVisible() and files.isChecked()


def test_the_file_list_header_is_not_cut(win) -> None:
    bar = win.workbench.explorer_sidebar
    for b in (bar.btn_tab_explorer, bar.btn_tab_search):
        assert b.width() >= b.sizeHint().width(), b.text()


def test_the_file_list_width_can_be_changed_and_is_remembered(win) -> None:
    wb = win.workbench
    win.setGeometry(0, 0, 1700, 900)
    _pump()
    total = sum(wb.body_splitter.sizes())
    wb.body_splitter.setSizes([400, total - 400])
    wb.body_splitter.splitterMoved.emit(400, 1)
    _pump()
    assert wb.explorer_sidebar.width() == 400
    win.file_list.set_open(False)
    win.file_list.set_open(True)
    _pump()
    assert wb.explorer_sidebar.width() == 400
    QTest.qWait(350)  # saved once the dragging stops
    assert int(win.controller.settings.get("appearance.file_list_width")) == 400
    win.controller.settings.set("appearance.file_list_width", 230)
    win.file_list.on_settings_changed()
    _pump()
    assert wb.explorer_sidebar.width() == max(230, wb.explorer_sidebar.minimumWidth()), "changed in Settings"


def test_the_choice_is_remembered_when_a_lesson_opens_again(win) -> None:
    bar = win.workbench.explorer_sidebar
    win.command_row.btn_files.click()
    win.file_list.save()
    assert win.controller.settings.get("appearance.file_list") == "closed"
    bar.set_files(("a.c", "b.c"), project_key="another lesson", source_file_count=2)
    win.file_list.sync()
    _pump()
    assert not bar.isVisible(), "a lesson with several files used to open it again"
    win.command_row.btn_files.click()
    QTest.qWait(350)
    assert win.controller.settings.get("appearance.file_list") == "open"


def test_code_focus_hides_the_file_list_and_brings_it_back(win) -> None:
    bar = win.workbench.explorer_sidebar
    win.code_focus.enter()
    _pump()
    assert not bar.isVisible()
    win.code_focus.exit()
    _pump()
    assert bar.isVisible()
    win.file_list.save()
    assert win.controller.settings.get("appearance.file_list") == "open", "not the teacher's choice"


def test_the_file_list_makes_room_when_the_code_gets_too_narrow(win) -> None:
    wb, bar = win.workbench, win.workbench.explorer_sidebar
    total = sum(win.h_splitter.sizes())
    win.h_splitter.setSizes([420, total - 420])
    _pump()
    assert not bar.isVisible() and not win.command_row.btn_files.isChecked()
    win.file_list.save()
    assert win.controller.settings.get("appearance.file_list") == "open"
    win.h_splitter.setSizes([700, total - 700])
    _pump()
    assert bar.isVisible(), "back when there is room again"
    win.h_splitter.setSizes([420, total - 420])
    _pump()
    win.command_row.btn_files.click()
    _pump()
    assert bar.isVisible(), "asked for by hand it opens, however narrow"
    assert wb.code_panel.x() >= bar.geometry().right() and wb.code_panel.geometry().right() <= wb.width(), "side by side"
    win.h_splitter.setSizes([total // 2, total - total // 2])
    _pump()


def test_the_toolbar_stays_open_after_a_restart(win) -> None:
    rc, s = win.ribbon_chrome, win.controller.settings
    before = s.get("appearance.ribbon_show")
    rc.set_display(rc._layout_mode, "tabs_only", emit=True)
    rc.toggle_pinned()
    _pump()
    assert rc._pinned and s.get("appearance.ribbon_show") == "always"
    again = type(s)(s._path)  # what the next start of the app reads
    again.load()
    assert again.get("appearance.ribbon_show") == "always"
    rc.set_display(rc._layout_mode, before, emit=True)


# -- 15: a clicked file comes to the front -----------------------------------------

@pytest.mark.parametrize("how", ["file list", "all tabs menu", "same file"])
def test_a_clicked_file_comes_to_the_front_over_a_tool(win, how) -> None:
    wb = win.workbench
    win.controller.open_file("src/sort_demo.py")
    win.controller.open_file("src/main.c")
    win.execute_command("tools.visualizer")
    _pump()
    assert wb.active_tool == "visualizer"
    if how == "file list":
        wb.explorer_sidebar.file_open_requested.emit("src/sort_demo.py")
    elif how == "same file":
        wb.explorer_sidebar.file_open_requested.emit("src/main.c")
    else:
        wb._populate_overflow_menu()
        next(a for a in wb._overflow_menu.actions() if "main.c" in a.text()).trigger()
    _pump()
    assert wb.active_tool is None and wb.editor_host.isVisible()


def test_a_clicked_note_or_picture_opens_in_its_own_place(win) -> None:
    wb, root = win.workbench, win.controller.projects.root
    wb.explorer_sidebar.file_open_requested.emit("notes/notes.md")
    _pump()
    assert wb.mode is WorkbenchMode.NOTES
    (root / "assets").mkdir(exist_ok=True)
    img = QImage(300, 200, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    img.save(str(root / "assets" / "tree.png"))
    wb.explorer_sidebar.file_open_requested.emit("assets/tree.png")
    _pump()
    assert wb.mode is WorkbenchMode.IMAGE and wb.current_image_path().name == "tree.png"


# -- 16: pop-ups --------------------------------------------------------------------

@pytest.mark.parametrize("size", [(1280, 672), (1700, 900)])
def test_a_pop_up_never_covers_next_slide(win, size) -> None:
    win.setGeometry(0, 0, *size)
    _pump()
    win.toast.show_toast("Saved. Your changes are on this computer.")
    _pump()
    win.toast._slide_anim.setCurrentTime(win.toast._slide_anim.duration())
    _pump()
    toast = _rect(win.toast)
    assert win.toast.isVisible() and _rect(win).contains(toast)
    for b in (win.stage.btn_next, win.stage.btn_prev):
        assert not toast.intersects(_rect(b))


# -- 17: Ctrl+P ----------------------------------------------------------------------

def _found(pal):
    return [pal.list_results.item(i).data(Qt.ItemDataRole.UserRole) for i in range(pal.list_results.count())]


def test_ctrl_p_finds_files(win) -> None:
    pal = win.command_palette
    win.execute_command("file.quick_open")
    _pump()
    try:
        assert {e.kind for e in _found(pal)} == {"file"} and "file" in pal.ed_query.placeholderText().lower()
        pal.ed_query.setText("sort_demo")
        assert _found(pal)[0].payload[0] == "src/sort_demo.py"
        assert {e.kind for e in _found(pal)} == {"file"}
        pal.ed_query.setText(">save")
        assert "command" in {e.kind for e in _found(pal)}, "> still finds commands"
        pal.hide()
        win.execute_command("view.command_palette")
        assert "command" in {e.kind for e in _found(pal)}
    finally:
        pal.hide()


def test_ctrl_p_puts_the_name_you_type_first_not_the_file_used_last(win) -> None:
    pal = win.command_palette
    (win.controller.projects.root / "src" / "main_compare.c").write_text("int x;\n")
    win._open_project_file_at_line("src/main_compare.c")
    pal._recent_keys = [k for k in pal._recent_keys if k != "file:src/main.c"]
    pal.open_files(["src/main_compare.c"])
    try:
        assert _found(pal)[0].payload[0] == "src/main_compare.c", "nothing typed: last used first"
        pal.ed_query.setText("main.c")
        assert _found(pal)[0].payload[0] == "src/main.c"
    finally:
        pal.hide()


# -- 18: tab names --------------------------------------------------------------------

def test_tab_names_stay_readable_and_the_full_name_is_on_hover(win) -> None:
    wb = win.workbench
    (win.controller.projects.root / "src" / "bubble_bench.c").write_text("int main(void) { return 0; }\n")
    for f in ("src/sort_demo.py", "src/bubble_bench.c", "references/sort_ref.c", "src/main.c"):
        win.controller.open_file(f)
    win.execute_command("tools.visualizer")
    _pump()
    for bar in (wb.tab_bar, wb.tool_tab_bar):
        for i in range(bar.count()):
            text_w = bar.fontMetrics().horizontalAdvance(bar.tabText(i))
            assert bar.tabRect(i).width() >= text_w + 30, bar.tabText(i)
            assert bar.tabToolTip(i)
    assert wb.tool_tab_bar.width() >= wb.tool_tab_bar.tabRect(0).width()
    active = wb.tab_bar.tabRect(wb.tab_bar.currentIndex())
    assert wb.tab_bar.rect().intersects(active) and wb.tab_bar.width() >= 80


def test_one_very_long_name_does_not_push_the_others_away(app) -> None:
    from ui.widgets.lab_tabs import LabTabBar

    bar = LabTabBar()
    bar.addTab("a_really_long_file_name_that_goes_on_and_on_for_ever_and_ever.c")
    assert bar.tabSizeHint(0).width() <= 260


# -- 19: notes --------------------------------------------------------------------------

def test_notes_switch_between_write_preview_and_both_on_the_page(win) -> None:
    wb, nv = win.workbench, win.workbench.notes_view
    wb.set_mode(WorkbenchMode.NOTES)
    _pump()
    names = {k: b.text() for k, b in wb.notes_mode_buttons.items()}
    assert names == {"edit": "Write", "preview": "Preview", "split": "Both"}
    for key, editor, preview in (("edit", True, False), ("preview", False, True), ("split", True, True)):
        b = wb.notes_mode_buttons[key]
        assert b.isVisible()
        b.click()
        _pump()
        assert (nv.editor.isVisible(), nv.preview.isVisible()) == (editor, preview)
        assert b.isChecked() and wb.notes_tools.mode_buttons[key].isChecked()
    wb.notes_tools.mode_buttons["edit"].click()
    assert wb.notes_mode_buttons["edit"].isChecked(), "the toolbar's buttons say the same"
    wb.notes_mode_buttons["split"].click()


def test_the_chosen_notes_view_stays_marked_when_clicked_again(win) -> None:
    win.workbench.set_mode(WorkbenchMode.NOTES)
    for buttons in (win.workbench.notes_mode_buttons, win.workbench.notes_tools.mode_buttons):
        for _again in range(3):
            buttons["split"].click()
            assert buttons["split"].isChecked()


def test_a_search_result_in_the_notes_opens_at_its_line(win) -> None:
    nv = win.workbench.notes_view
    win.workbench.set_mode(WorkbenchMode.NOTES)
    old = nv.editor.toPlainText()
    nv.editor.setPlainText("\n".join(f"line {i}" for i in range(1, 61)))
    nv.set_mode("preview")
    try:
        win.workbench.set_mode(WorkbenchMode.CODE)
        win._open_project_file_at_line("notes/notes.md", 40)
        _pump()
        assert nv.editor.isVisible() and nv.editor.textCursor().block().text() == "line 40"
    finally:
        nv.editor.setPlainText(old)
        win.workbench.flush_pending_notes()
        nv.set_mode("split")


# -- 20: pictures ------------------------------------------------------------------------

def test_an_imported_picture_opens_at_a_sensible_size(win, tmp_path) -> None:
    wb = win.workbench
    src = tmp_path / "wide.png"
    img = QImage(1100, 700, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    img.save(str(src))
    wb.set_mode(WorkbenchMode.CODE)
    dest = win.controller.import_image(src)
    wb.set_images(win.controller.project_images(), select_path=dest)
    wb.set_mode(WorkbenchMode.IMAGE)
    _pump()
    shown, room = wb.image_view.content_viewport_rect(), wb.image_view.viewport().rect()
    assert shown.width() >= room.width() * 0.9 or shown.height() >= room.height() * 0.9
    assert shown.width() <= room.width() + 2 and shown.height() <= room.height() + 2
    wb.image_view.zoom_by(2.0)
    zoom = wb.image_view.zoom
    win.h_splitter.setSizes([700, 580])
    _pump()
    assert wb.image_view.zoom == zoom, "the teacher's own zoom is kept"


# -- 21: nothing is cut off ---------------------------------------------------------------

def test_problem_messages_can_be_read_in_full(win) -> None:
    from contracts.enums import DiagnosticCategory
    from contracts.view_states import ProblemItem, ProblemsViewState

    bp = win.bottom_panel
    text = "expected ';' or ',' or ')' before 'printf', and a good deal more text than one line of a laptop has room for " * 2
    item = ProblemItem(id="p1", category=DiagnosticCategory.COMPILER_ERROR, message=text.strip(), why="A line above is not finished.",
                       file="src/main.c", line=4)
    before = win.controller.problems_view() if hasattr(win.controller, "problems_view") else None
    bp.set_collapsed(False)
    bp.select_tab("problems")
    bp.apply_problems_state(ProblemsViewState(items=(item,)))
    QTest.qWait(80)
    tree, proxy = bp.problems_tree, bp.problems_proxy
    head = tree.header()
    assert head.sectionSize(1) > head.length() * 0.45, "the message has most of the width"
    row = proxy.index(0, 1, proxy.index(0, 0, proxy.index(0, 0)))
    assert row.data() == text.strip()
    lines = tree.visualRect(row).height() / tree.fontMetrics().height()
    need = tree.fontMetrics().boundingRect(0, 0, head.sectionSize(1) - 16, 9999, Qt.TextFlag.TextWordWrap, text.strip())
    assert lines * tree.fontMetrics().height() >= need.height(), "wrapped, not cut"
    assert text.strip()[:60] in row.data(Qt.ItemDataRole.ToolTipRole)
    tree.setCurrentIndex(row)
    assert "expected" in bp.lbl_problem_why.text() and "not finished" in bp.lbl_problem_why.text()
    if before is not None:
        bp.apply_problems_state(before)
    bp.set_collapsed(True)


def test_extension_descriptions_can_be_read_in_full(win) -> None:
    from ui.dialogs.extensions_dialog import ExtensionsDialog

    d = ExtensionsDialog(win.controller.extensions, parent=win)
    d.setModal(False)
    d.show()
    _pump()
    t = d.table
    for r in range(t.rowCount()):
        it = t.item(r, 4)
        need = t.fontMetrics().boundingRect(0, 0, t.columnWidth(4) - 8, 9999, Qt.TextFlag.TextWordWrap, it.text())
        assert t.rowHeight(r) >= need.height(), it.text()
    d.close()


def test_set_up_for_leaves_the_code_its_share_of_the_width(win) -> None:
    """The fade's snapshot became a pane of its own in the splitter and squeezed the code."""
    for p in win.workspace_picker._profiles:
        win.workspace_profile_coordinator.apply_by_id(p.id)
        _pump()
        assert win.h_splitter.count() == 2, p.label
        if p.layout == "split":
            sizes = win.h_splitter.sizes()
            assert abs(sizes[0] / sum(sizes) - p.workbench_share) < 0.12, (p.label, sizes)


def _panel_size(win) -> tuple[list[str], int]:
    bp = win.bottom_panel
    return [k for k, b in bp._size_buttons.items() if b.isChecked()], win.v_splitter.sizes()[1]


def test_set_up_for_gives_the_bottom_panel_its_size(win) -> None:
    bp, apply = win.bottom_panel, win.workspace_profile_coordinator.apply_by_id
    heights = {}
    for key in ("compact", "expanded"):
        bp._request_size(key)
        _pump()
        heights[key] = win.v_splitter.sizes()[1]
    assert heights["expanded"] > heights["compact"]
    try:
        apply("writing_code")  # from a tall panel to a small one
        _pump()
        assert _panel_size(win) == (["compact"], heights["compact"])
        apply("debugging")
        _pump()
        assert _panel_size(win) == (["expanded"], heights["expanded"])
        apply("board_work")
        _pump()
        assert bp.is_collapsed
        apply("debugging")  # from a folded panel
        _pump()
        assert not bp.is_collapsed and _panel_size(win) == (["expanded"], heights["expanded"])
        assert win.controller.settings.get("appearance.bottom_panel_state") == "expanded"
    finally:
        apply("writing_code")
        bp.set_collapsed(True)


def test_a_saved_arrangement_brings_back_its_panel_size(win) -> None:
    bp, coord = win.bottom_panel, win.workspace_profile_coordinator
    bp._request_size("max")
    _pump()
    tall = win.v_splitter.sizes()[1]
    saved = coord.save_current("Long output")
    try:
        assert saved.bottom_panel_size == "max"
        bp._request_size("compact")
        _pump()
        assert win.v_splitter.sizes()[1] < tall
        coord.apply_by_id(saved.id)
        _pump()
        assert _panel_size(win) == (["max"], tall)
    finally:
        coord.delete_custom(saved.id)
        bp._request_size("compact")
        bp.set_collapsed(True)


def test_opening_the_panel_at_a_size_saves_it_once(win, monkeypatch) -> None:
    """Each save waits for the disk, and "Set up for" has to stay quick."""
    bp, settings = win.bottom_panel, win.controller.settings
    bp.set_collapsed(True)
    saves, real = [], settings.set
    monkeypatch.setattr(settings, "set", lambda k, v: (saves.append((k, v)), real(k, v))[1])
    try:
        win.workspace_profile_coordinator.apply_by_id("debugging")
        assert [v for k, v in saves if k == "appearance.bottom_panel_state"] == ["expanded"]
    finally:
        win.workspace_profile_coordinator.apply_by_id("writing_code")
        bp.set_collapsed(True)


def test_ctrl_p_lists_the_files_used_last_first(win) -> None:
    pal = win.command_palette
    win.controller.open_file("src/main.c")  # any way of opening counts, not only a click in the list
    win.controller.open_file("src/sort_demo.py")
    win.controller.open_file("src/main.c")
    _pump()
    win.execute_command("file.quick_open")
    try:
        found = [e.payload[0] for e in _found(pal)]
        assert found[:2] == ["src/main.c", "src/sort_demo.py"] and found[-1] == "project.pw.json"
    finally:
        pal.hide()


def test_the_first_problem_is_in_sight_in_the_small_panel(win) -> None:
    from contracts.enums import DiagnosticCategory
    from contracts.view_states import ProblemItem, ProblemsViewState

    bp = win.bottom_panel
    bp.set_collapsed(False)
    win._apply_bottom_preset("compact")
    bp.select_tab("problems")
    _pump()
    bp.apply_problems_state(ProblemsViewState(items=(ProblemItem(
        id="p1", category=DiagnosticCategory.COMPILER_ERROR, message="expected ';' before 'printf'", file="src/main.c", line=4),)))
    QTest.qWait(150)
    tree, proxy = bp.problems_tree, bp.problems_proxy
    row = proxy.index(0, 1, proxy.index(0, 0, proxy.index(0, 0)))
    assert tree.viewport().rect().contains(tree.visualRect(row).center())
    tree.setCurrentIndex(row)  # its details open below the list, not instead of it
    QTest.qWait(80)
    assert bp.problem_detail_bar.isVisible() and tree.viewport().height() >= tree.visualRect(row).height()
    bp.set_collapsed(True)


def test_the_open_file_has_its_tab_as_soon_as_a_lesson_opens(teacher_win) -> None:
    teacher_win.showNormal()
    teacher_win.setGeometry(0, 0, 1280, 672)
    _pump()
    wb = teacher_win.workbench
    assert wb.tab_bar.width() >= wb.tab_bar.tabRect(wb.tab_bar.currentIndex()).width() > 0
    # The label came first and the tabs after it: whichever is last, the names win.
    wb.lbl_refs.setText("Reference: " + "a_long_reference_name.c, " * 3)
    wb._fit_tab_strip()
    _pump()
    assert not wb.lbl_refs.isVisible()
    assert wb.tab_bar.width() >= wb.tab_bar.tabRect(wb.tab_bar.currentIndex()).width()
