"""v2.9.0 part 1: what the room sees on the projector."""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF
from PySide6.QtWidgets import QApplication

LONG = "        total = total + values[index] * weights[index] + offset_for_this_row + correction_term_for_the_end + one_more_name"
CODE = "\n".join(["def score(values, weights):", "    total = 0", "    for index in range(len(values)):", LONG]
                 + [f"    line_{n} = {n}" for n in range(5, 60)] + ["    return total"])


def _project(w, source: str, w_px: int = 1920, h_px: int = 1080):
    pw = w.stage_mode_window
    w.execute_command(f"projector.show_{source}")
    pw.showNormal()  # full screen it takes the size of the offscreen screen
    pw.setGeometry(QRect(0, 0, w_px, h_px))
    for _ in range(3):
        QApplication.processEvents()
    return pw


def _type_code(w, text: str = CODE) -> None:
    w.workbench.editor.setPlainText(text)
    QApplication.processEvents()


# -- 1: code fills the projector ---------------------------------------------------------------

def test_projected_code_is_large_and_has_no_bars_beside_it(shared_win) -> None:
    w = shared_win
    _type_code(w)
    pw = _project(w, "code")
    code = pw.mirror.code
    assert code.isVisible() and code.geometry() == pw.mirror.rect()
    assert code.font_px >= 32, "readable from the back row on a 1080p projector"
    img = pw.mirror.grab().toImage()
    paper = w.workbench.editor.palette().base().color().name()
    for y in (img.height() // 3, img.height() - 4):
        assert img.pixelColor(img.width() - 3, y).name() == paper, "no dark bar at the right edge"


def test_long_projected_lines_wrap_and_keep_their_indentation(shared_win) -> None:
    w = shared_win
    _type_code(w)
    code = _project(w, "code").mirror.code
    row = next(r for r in code.rows if r.line == 4)
    assert row.layout.lineCount() > 1, "the line does not fit: it must wrap, not be cut"
    shown = "".join(LONG[row.layout.lineAt(i).textStart():][: row.layout.lineAt(i).textLength()]
                    for i in range(row.layout.lineCount()))
    assert shown == LONG
    first_letter = row.layout.lineAt(0).cursorToX(8)
    first_letter = first_letter[0] if isinstance(first_letter, tuple) else first_letter
    for i in range(1, row.layout.lineCount()):
        assert row.layout.lineAt(i).x() >= first_letter, "continued lines start under the code, not at the edge"
        assert row.layout.lineAt(i).naturalTextWidth() + row.layout.lineAt(i).x() <= code.text_width + 1


def test_projected_code_has_its_own_size_buttons(shared_win) -> None:
    w = shared_win
    _type_code(w)
    code = _project(w, "code").mirror.code
    laptop, before = w.workbench.editor.font().pixelSize(), code.font_px
    w.controller.settings.set("display.projector_code_size", 100)
    w.execute_command("projector.code_larger")
    QApplication.processEvents()
    bigger = code.font_px
    assert bigger > before
    w.execute_command("projector.code_smaller")
    w.execute_command("projector.code_smaller")
    QApplication.processEvents()
    assert code.font_px < before
    assert w.workbench.editor.font().pixelSize() == laptop, "the laptop's own text size is left alone"
    assert w.controller.settings.get("display.projector_code_size") == 90, "remembered for the next class"
    w.execute_command("projector.code_larger")


def test_projected_code_follows_the_line_being_worked_on(shared_win) -> None:
    w = shared_win
    _type_code(w)
    code = _project(w, "code").mirror.code
    assert code.rows[0].line == 1
    w.workbench.editor.goto_line(50)
    code.refresh()
    code.grab()
    assert any(r.line == 50 for r in code.rows)
    w.workbench.editor.goto_line(1)
    code.refresh()
    code.grab()
    assert code.rows[0].line == 1


def test_a_short_file_is_shown_whole(shared_win) -> None:
    """The 2.0.3 live check: the last lines, with main(), were cropped off."""
    w = shared_win
    code = _project(w, "code").mirror.code
    fits = code.lines_that_fit()
    _type_code(w, "\n".join(f"x{n} = {n}" for n in range(1, fits + 3)))
    code.refresh()
    code.grab()
    assert code.rows[-1].line == fits + 2


def test_a_mark_on_a_word_lands_on_the_same_word_on_the_projector(shared_win) -> None:
    w = shared_win
    _type_code(w)
    code = _project(w, "code").mirror.code
    ed, host = w.workbench.editor, w.workbench.editor_host
    for line, letter in ((3, 8), (4, len(LONG) - 9)):  # the second is in the wrapped part of its line
        cur = ed.textCursor()
        cur.setPosition(ed.document().findBlockByNumber(line - 1).position() + letter)
        here = ed.cursorRect(cur)
        spot = ed.viewport().mapTo(host, here.topLeft())
        on_laptop = QRectF(spot.x() + 1, spot.y(), 60, here.height())
        placed = code.place_mark(on_laptop).mapRect(on_laptop)
        want = code.char_rect(line, letter)
        assert abs(placed.left() - want.left()) < want.width()
        assert abs(placed.center().y() - want.center().y()) < want.height() / 2
    row = next(r for r in code.rows if r.line == 4)
    assert want.top() > row.top, "the case really was in the wrapped part"


def test_ink_and_spotlight_on_the_code_reach_the_projector(shared_win) -> None:
    from contracts.enums import AnnotationTool

    w = shared_win
    _type_code(w)
    code = _project(w, "code").mirror.code
    ov = w.workbench.code_overlay
    clean = code.grab().toImage()
    ov.set_duration(None)
    ov.set_armed(True)
    ov.set_tool(AnnotationTool.BOX)
    from PySide6.QtCore import QPointF, Qt

    ov._start(QPointF(120, 30), Qt.KeyboardModifier.NoModifier, grab=False)
    ov._move(QPointF(260, 70))
    ov._finish(QPointF(260, 70))
    code.refresh()
    marked = code.grab().toImage()
    assert marked != clean
    ov.clear_all()
    ov.set_armed(False)
    code.refresh()
    ov.set_spotlight_active(True, initial_point=(150.0, 40.0), pointer_inside=True)
    code.refresh()
    dim = code.grab().toImage()
    assert dim.pixelColor(dim.width() - 5, dim.height() - 5).lightness() != clean.pixelColor(
        clean.width() - 5, clean.height() - 5).lightness() or dim != clean


def test_no_open_file_says_so_instead_of_an_empty_page(shared_win) -> None:
    w = shared_win
    code = _project(w, "code").mirror.code
    w.workbench.editor.setVisible(False)
    code.refresh()
    code.grab()
    assert code.rows == [] and "Open a code file" in code.accessibleDescription()


# -- 2: Code + Output ---------------------------------------------------------------------------

def test_code_with_output_still_shows_a_useful_amount_of_code(shared_win) -> None:
    w = shared_win
    _type_code(w, "\n".join(f"line_{n} = {n}" for n in range(1, 60)))
    pw = _project(w, "code_output")
    pw.mirror.code.grab()
    assert pw.output_view.isVisible() and pw.output_view.height() >= pw.body.height() * 0.25
    assert len(pw.mirror.code.rows) >= 15, "2.8.2 showed 8 lines"
