"""v2.9.1 stage 2: Problems, Board and Notes as drawn."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from contracts.enums import DiagnosticCategory, WorkbenchMode
from contracts.view_states import ProblemItem, ProblemsViewState
from ui.classroom_frames import ClassroomFramePump
from ui.projector_mirror import ProjectorMirror


def _pump(n: int = 4) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _problems() -> ProblemsViewState:
    return ProblemsViewState(items=(
        ProblemItem(id="a", category=DiagnosticCategory.COMPILER_ERROR, message="expected ';'", file="src/main.c", line=4),
        ProblemItem(id="b", category=DiagnosticCategory.DIFFERS_FROM_REFERENCE, message="tmp is named t", file="src/main.c", line=9),
        ProblemItem(id="c", category=DiagnosticCategory.WARNING, message="unused variable", file="src/util.c", line=2),
    ))


@pytest.fixture
def rows(shared_win):
    w = shared_win
    w.pages.setCurrentIndex(1)
    bp = w.bottom_panel
    bp.set_collapsed(False)
    bp._request_size("expanded")
    bp.select_tab("problems")
    bp.apply_problems_state(_problems())
    QTest.qWait(80)
    tree, proxy = bp.problems_tree, bp.problems_proxy
    found, heads = [], []
    for s in range(proxy.rowCount()):
        section = proxy.index(s, 0)
        heads.append(section)
        for f in range(proxy.rowCount(section)):
            group = proxy.index(f, 0, section)
            heads.append(group)
            found += [proxy.index(r, 0, group) for r in range(proxy.rowCount(group))]
    yield bp, tree, found, heads
    bp._request_size("compact")


def test_each_problem_is_one_row_with_its_place_and_no_headings_between(rows) -> None:
    _bp, tree, found, heads = rows
    assert all(tree.visualRect(h).height() <= 1 for h in heads)
    tops = [tree.visualRect(i).top() for i in found]
    assert tops == sorted(tops) and tops[0] <= 6
    assert all(b - a <= 44 for a, b in zip(tops, tops[1:]))
    assert all(tree.visualRect(i).left() <= 4 for i in found), "no steps to the right"
    assert [i.siblingAtColumn(2).data() for i in found] == ["main.c, line 4", "util.c, line 2", "main.c, line 9"]


def test_the_arrow_keys_go_from_problem_to_problem(rows) -> None:
    bp, tree, found, _heads = rows
    tree.setCurrentIndex(found[0])
    tree.setFocus()
    seen = [bp._selected_problem().id]
    for _ in range(2):
        QTest.keyClick(tree, Qt.Key.Key_Down)
        seen.append(bp._selected_problem().id)
    assert seen == ["a", "c", "b"]


def test_the_kind_of_problem_is_a_picture_that_still_has_a_name(rows) -> None:
    _bp, tree, found, _heads = rows
    assert tree.columnWidth(0) <= 44
    assert [i.data() for i in found] == ["Error", "Warning", "Differs from reference"]
    assert all(i.data() in (i.data(Qt.ItemDataRole.ToolTipRole) or "") for i in found)


def _alpha_of(part: QWidget, x: int, y: int) -> int:
    im = QImage(part.size(), QImage.Format.Format_ARGB32)
    im.fill(0)
    part.render(im, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    return im.pixelColor(x, y).alpha()


def test_the_board_shows_the_panel_behind_it_but_students_get_a_solid_board(shared_win) -> None:
    w = shared_win
    w.pages.setCurrentIndex(1)
    w.workbench.set_mode(WorkbenchMode.BOARD)
    _pump()
    try:
        host = w.workbench.wb_host
        assert _alpha_of(host, 11, 11) == 0, "the panel's light and round corners show through"
        paper = QColor(w.workbench.whiteboard.paper())
        sent = ClassroomFramePump(w).capture_board("whiteboard")
        assert sent.pixelColor(sent.width() // 2 + 5, sent.height() // 2 + 5).alpha() == 255
        assert sent.pixelColor(3, sent.height() - 4) == paper
        mirror = ProjectorMirror()
        mirror.set_provider(w._projector_surfaces)
        mirror.resize(400, 300)
        mirror.show()
        mirror.set_surface("whiteboard")
        shown = mirror._frames[0][0].toImage()
        assert shown.pixelColor(3, shown.height() - 4) == paper, "the projector too"
        mirror.close()
        w.workbench.set_board_theme("light")
        assert _alpha_of(host, 40, 40) == 255 and _alpha_of(host, 0, host.height() - 1) == 0, "a fixed board is a sheet"
    finally:
        w.workbench.set_board_theme("auto")
        w.workbench.set_mode(WorkbenchMode.CODE)


def test_notes_use_the_words_of_the_rest_of_the_app(shared_win) -> None:
    w = shared_win
    w.workbench.set_mode(WorkbenchMode.NOTES)
    notes = w.workbench.notes_view
    notes.set_mode("split")
    _pump()
    want = w.stage.lbl_source_name.fontInfo().family() if hasattr(w.stage, "lbl_source_name") else w.statusBar().fontInfo().family()
    for part in (notes.editor, notes.preview):
        assert part.fontInfo().family() == want and part.fontInfo().pixelSize() >= 14, part.objectName()
    assert notes.preview.document().defaultFont().pixelSize() >= 14
    w.workbench.set_mode(WorkbenchMode.CODE)


def test_headings_in_the_notes_preview_are_calm_and_code_uses_the_code_letters(shared_win) -> None:
    from PySide6.QtGui import QFontInfo

    w = shared_win
    w.workbench.set_mode(WorkbenchMode.NOTES)
    notes = w.workbench.notes_view
    before = notes.text()
    try:
        notes.set_text("# Big\n\n## Next\n\nWords with `code` in them.\n")
        notes.set_mode("split")
        notes._refresh_preview()
        sizes, code = {}, ""
        block = notes.preview.document().begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                part = it.fragment()
                info = QFontInfo(part.charFormat().font())
                sizes.setdefault(block.text(), info.pixelSize())
                if part.text() == "code":
                    code = info.family()
                it += 1
            block = block.next()
        body = notes.preview.document().defaultFont().pixelSize()
        assert 1.5 <= sizes["Big"] / body <= 1.8 and 1.2 <= sizes["Next"] / body <= 1.45
        from ui.chrome import monospace_font

        assert code == QFontInfo(monospace_font()).family()
    finally:
        notes.set_text(before)
        w.workbench.set_mode(WorkbenchMode.CODE)


@pytest.mark.parametrize("tab", ["terminal", "output"])
def test_program_text_lies_on_the_panel_with_no_dark_block_behind_it(shared_win, tab) -> None:
    bp = shared_win.bottom_panel
    shared_win.pages.setCurrentIndex(1)
    bp.set_collapsed(False)
    bp.select_tab(tab)
    _pump()
    view = bp.console.output if tab == "terminal" else bp.build_log
    picture = QImage(view.size(), QImage.Format.Format_ARGB32)
    picture.fill(Qt.GlobalColor.transparent)
    view.render(picture, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    spot = picture.pixelColor(view.width() - 40, view.height() // 2)
    assert spot.alpha() == 0


def test_the_program_input_line_is_round(shared_win) -> None:
    bp = shared_win.bottom_panel
    bp.select_tab("terminal")
    _pump()
    field = bp.console.input
    picture = QImage(field.size(), QImage.Format.Format_ARGB32)
    picture.fill(Qt.GlobalColor.transparent)
    field.render(picture, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    assert picture.pixelColor(3, 3).alpha() < 40  # a round end leaves the corner empty
    assert picture.pixelColor(field.width() // 2, 4).alpha() == 255


def test_notes_halves_stand_close_together_and_a_heading_has_room_under_it(shared_win) -> None:
    w = shared_win
    w.pages.setCurrentIndex(1)
    w.workbench.set_mode(WorkbenchMode.NOTES)
    notes = w.workbench.notes_view
    before = notes.text()
    try:
        notes.set_text("# Big\n\n1. one\n2. two\n")
        notes.set_mode("split")
        notes._refresh_preview()
        _pump()
        left = notes.editor.viewport().mapTo(notes, QPoint(notes.editor.viewport().width(), 0)).x()
        right = notes.preview.viewport().mapTo(notes, QPoint(0, 0)).x()
        assert 0 < right - left <= 40
        assert notes.preview.document().begin().blockFormat().bottomMargin() >= 6
    finally:
        notes.set_text(before)
        w.workbench.set_mode(WorkbenchMode.CODE)
