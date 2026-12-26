"""v2.9.1 stage 2: the shared window frame, and Find, Compare and Search as drawn."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from application.find_in_project import SearchHit
from contracts.view_states import SlideSummary
from ui.widgets.dialog_shell import DialogShell


def _pump(n: int = 4) -> None:
    for _ in range(n):
        QApplication.processEvents()


HITS = [
    SearchHit("src/main.c", 9, 1, "void sort_array(int *arr, int n) {"),
    SearchHit("src/main.c", 22, 5, "    sort_array(data, n);"),
    SearchHit("references/sort_ref.c", 7, 1, "void sort_array(int *arr, int n) {"),
]


# -- the frame ---------------------------------------------------------------

def test_the_shared_frame_has_a_title_a_line_under_it_and_a_round_shape(shared_win) -> None:
    from ui.widgets.dialog_shell import DialogShell

    d = DialogShell("Compare with reference", "They differ in 2 places.", parent=shared_win)
    d.resize(500, 300)
    d.show()
    _pump()
    try:
        assert d.windowTitle() == "Compare with reference" == d.lbl_title.text()
        assert d.lbl_purpose.text() == "They differ in 2 places." and d.lbl_purpose.isVisible()
        d.set_purpose("")
        assert not d.lbl_purpose.isVisible()
        im = QImage(d.size(), QImage.Format.Format_ARGB32)
        im.fill(0)
        QWidget.render(d, im, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        assert im.pixelColor(1, 1).alpha() == 0 and im.pixelColor(250, 8).alpha() == 255
        assert d.btn_close.accessibleName() == "Close"
        d.btn_close.click()
        assert not d.isVisible()
    finally:
        d.close()


def test_a_window_without_the_windows_frame_can_be_resized_at_its_edges(shared_win) -> None:
    from ui.widgets.dialog_shell import DialogShell

    d = DialogShell("Find in project", parent=shared_win)
    d.resize(500, 300)
    assert d.edges_at(QPoint(2, 150)) == Qt.Edge.LeftEdge
    assert d.edges_at(QPoint(498, 298)) == Qt.Edge.RightEdge | Qt.Edge.BottomEdge
    assert not d.edges_at(QPoint(250, 150))
    d.close()


# -- find --------------------------------------------------------------------

@pytest.fixture
def find(shared_win):
    from ui.dialogs.system_dialogs import FindInProjectDialog

    d = FindInProjectDialog(lambda q, _c, _w: HITS if q == "sort_array" else [], shared_win)
    d.show()
    d.query_edit.setText("sort_array")
    d.run_search()
    _pump()
    yield d
    d.close()


def test_find_shows_its_matches_under_each_file(find) -> None:
    t = find.results
    assert [t.topLevelItem(i).text(0) for i in range(t.topLevelItemCount())] == ["main.c", "sort_ref.c"]
    assert [t.topLevelItem(i).childCount() for i in range(2)] == [2, 1]
    assert find.lbl_summary.text() == "3 matches in 2 files"
    assert t.topLevelItem(0).toolTip(0) == "src/main.c", "two files can have the same name"
    assert find.hit_count() == 3


def test_find_opens_a_match_with_two_clicks_or_enter(find) -> None:
    went = []
    find.location_selected.connect(lambda f, n: went.append((f, n)))
    second = find.results.topLevelItem(0).child(1)
    find.results.itemActivated.emit(second, 0)
    assert went == [("src/main.c", 22)]
    find.results.setCurrentItem(find.results.topLevelItem(1).child(0))
    find.results.setFocus()
    QTest.keyClick(find.results, Qt.Key.Key_Return)
    assert went[-1] == ("references/sort_ref.c", 7)
    assert find.isVisible(), "the window stays for the next match"


def test_find_says_when_there_is_nothing(find) -> None:
    find.query_edit.setText("nothing like it")
    find.run_search()
    assert find.lbl_summary.text() == "No matches" and find.hit_count() == 0


# -- compare -----------------------------------------------------------------

MINE = "void swap(int *a, int *b) {\n  int t = *a;\n  *a = *b;\n  *b = t;\n}\n"
REF = "void swap(int *a, int *b) {\n  int tmp = *a;\n  *a = *b;\n  *b = tmp;\n}\n"


def test_compare_marks_the_lines_that_differ_on_both_sides(shared_win) -> None:
    from ui.dialogs.system_dialogs import CompareDialog

    d = CompareDialog(active_name="main.c", active_text=MINE, references=[("sort_ref.c", REF), ("same.c", MINE)], parent=shared_win)
    try:
        assert d.lbl_purpose.text() == "main.c and sort_ref.c differ in 2 places."
        assert d.left_edit.marked_lines() == [1, 3] == d.right_edit.marked_lines()
        d.ref_combo.setCurrentIndex(1)
        assert d.lbl_purpose.text() == "main.c and same.c are the same." and d.left_edit.marked_lines() == []
    finally:
        d.close()


def test_compare_keeps_the_two_sides_level_when_one_has_more_lines(shared_win) -> None:
    from ui.dialogs.system_dialogs import CompareDialog

    d = CompareDialog(active_name="main.c", active_text="a\nend\n", references=[("r.c", "a\nextra 1\nextra 2\nend\n")], parent=shared_win)
    try:
        left, right = d.left_edit.toPlainText().split("\n"), d.right_edit.toPlainText().split("\n")
        assert left.index("end") == right.index("end") == 3
        assert d.right_edit.marked_lines() == [1, 2] and d.left_edit.marked_lines() == []
        assert "1 place." in d.lbl_purpose.text()
        asked = []
        d.copy_reference_requested.connect(asked.append)
        d.btn_copy_to_proj.click()
        assert asked == ["references/r.c"]
    finally:
        d.close()


# -- search everything -------------------------------------------------------

@pytest.fixture
def search(shared_win):
    from ui.widgets.command_palette import CommandPaletteDialog

    p = CommandPaletteDialog(
        files_provider=lambda: ["src/main.c", "src/sort_demo.py"],
        slides_provider=lambda: [SlideSummary(3, "Divide & conquer: Quick Sort")],
        symbols_provider=lambda: [("sort_array", "src/main.c", 9, "fn")],
        shortcuts_provider=lambda: {"run.run": "Ctrl+F5"},
        parent=shared_win,
    )
    yield p
    p.close()


def test_search_puts_the_results_in_groups_and_keeps_the_best_first(search) -> None:
    search.open_mode("sort")
    kinds = [search.list_results.item(i).data(Qt.ItemDataRole.UserRole).kind for i in range(search.list_results.count())]
    assert {"file", "slide", "symbol"} <= set(kinds)
    order = list(dict.fromkeys(kinds))
    assert kinds == sorted(kinds, key=order.index), "one block for each kind"
    heads = [search.heading_at(i) for i in range(len(kinds))]
    names = {"file": "Files", "slide": "Slides", "symbol": "Names in your code", "command": "Commands"}
    assert [h for h in heads if h] == [names[k] for k in order]


def test_a_search_result_says_where_it_is_and_shows_its_keys(search) -> None:
    from ui.widgets.palette_rows import row_parts

    search.open_mode("sort_demo")
    entry = search.list_results.item(0).data(Qt.ItemDataRole.UserRole)
    assert row_parts(entry)[:2] == ("sort_demo.py", "src")
    search.open_mode("#divide")
    assert row_parts(search.list_results.item(0).data(Qt.ItemDataRole.UserRole))[:2] == ("Divide & conquer: Quick Sort", "Slide 3")
    search.open_mode(">run")
    entry = next(e for e in (search.list_results.item(i).data(Qt.ItemDataRole.UserRole) for i in range(search.list_results.count()))
                 if e.payload == "run.run")
    assert row_parts(entry)[2] == ("Ctrl", "F5") and "[" not in row_parts(entry)[0]


def test_things_used_last_come_first_when_nothing_is_typed(search) -> None:
    search.record_recent("file:src/sort_demo.py")
    search.record_recent("cmd:run.run")
    search.open_mode("")
    first = [search.list_results.item(i).data(Qt.ItemDataRole.UserRole).key for i in range(2)]
    assert first == ["cmd:run.run", "file:src/sort_demo.py"] and search.heading_at(0) == "Recent"
    assert search.lbl_hint.isVisible()
    search.ed_query.setText("sort")
    assert not search.lbl_hint.isVisible()


def test_search_moves_with_the_arrow_keys_and_closes_with_esc(search) -> None:
    search.open_mode("sort")
    QTest.keyClick(search.ed_query, Qt.Key.Key_Down)
    assert search.list_results.currentRow() == 1
    assert not search.findChildren(QPushButton, "primaryButton")
    QTest.keyClick(search.ed_query, Qt.Key.Key_Escape)
    assert not search.isVisible()


def _opened(make) -> tuple[DialogShell, object]:
    dlg = DialogShell("A window", "What it is for.")
    made = make(dlg)
    dlg.show()
    dlg.activateWindow()
    QTest.qWait(60)
    return dlg, made


def test_a_window_opens_ready_to_type_or_to_confirm(app) -> None:
    """Every window used to open with a blue ring around its closing cross."""
    from PySide6.QtWidgets import QLineEdit

    def with_field(dlg):
        box = QLineEdit(dlg)
        dlg.body.addWidget(box)
        dlg.add_button("Save", "primaryButton")
        return box

    def only_buttons(dlg):
        dlg.add_button("Skip", "ghostButton")
        return dlg.add_button("Next", "primaryButton")

    def only_close(dlg):
        return dlg.add_button("Close")

    for make in (with_field, only_buttons, only_close):
        dlg, wanted = _opened(make)
        assert dlg.focusWidget() is wanted, make.__name__
        dlg.close()
        dlg.deleteLater()


def test_the_closing_cross_comes_last_with_the_tab_key(app) -> None:
    dlg, button = _opened(lambda d: d.add_button("Close"))
    QTest.keyClick(button, Qt.Key.Key_Tab)
    assert dlg.focusWidget() is dlg.btn_close
    dlg.close()
    dlg.deleteLater()


def test_the_ring_on_the_first_button_waits_for_the_keyboard(app) -> None:
    d = DialogShell("About")
    btn = d.add_button("Close", "primaryButton")
    d.show()
    QApplication.processEvents()
    assert btn.hasFocus() and btn.property("quiet"), "ready for Enter, without a ring nobody asked for"
    QTest.keyClick(btn, Qt.Key.Key_Shift)
    assert not btn.property("quiet")
    d.close()
    d.deleteLater()
