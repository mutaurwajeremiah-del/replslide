"""v2.9.1 stage 7: Equation, Math Ink, Formula from a picture and Equation history, as drawn."""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from application.equation_history import EquationHistoryService
from application.formula_import_service import FormulaImportService
from application.math_ink_service import MathInkService
from domain.equation import readable
from domain.math_ink import Candidate, Ink
from ui.widgets.dialog_shell import DialogShell


def _pump(n: int = 4) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _words(w) -> str:
    return "\n".join(x.text() for x in w.findChildren(QLabel) if x.isVisibleTo(w))


def _buttons(w) -> list[str]:
    return [b.text() for b in w.findChildren(QPushButton) if b.isVisibleTo(w)]


@pytest.fixture
def show(themed):
    opened = []

    def _show(dlg):
        opened.append(dlg)
        dlg.show()
        _pump()
        return dlg

    yield _show
    for dlg in opened:
        dlg.close()
        dlg.deleteLater()
    _pump()


class _Reader:
    name = "reader"

    def availability(self):
        return True, ""

    def recognise(self, _ink):
        return (Candidate("x^{2}+y^{2}", 0.91), Candidate("x^{2}+y^{z}", 0.55))


@pytest.mark.parametrize("latex, plain", (
    ("x^{2}+y^{2}", "x²+y²"),
    ("\\frac{a}{b}", "a/b"),
    ("\\frac{a+b}{2}", "(a+b)/2"),
    ("T(n) = 2T(n/2) + n", "T(n) = 2T(n/2) + n"),
    ("\\sum_{i} i \\leq \\alpha", "∑ᵢ i ≤ α"),
    ("\\sqrt{x}", "√x"),
    ("y^{z+1}", "y^(z+1)"),
    ("\\unknown{x", "\\unknown{x"),
    ("\\frac{1}{2n}", "1/(2n)"),
    ("\\frac{ab}{cd}", "(ab)/(cd)"),
    ("\\frac{12}{0.5}", "12/0.5"),
    ("\\frac{1}{2}x", "(1/2)x"),
    ("x\\frac{1}{2} + 1", "x(1/2) + 1"),
    ("\\frac{a}{b}^2", "(a/b)²"),
    ("\\frac{\\frac{1}{2}}{3}", "(1/2)/3"),
    ("\\sqrt{2n}", "√(2n)"),
    ("\\sqrt{x}^2", "(√x)²"),
    ("\\sqrt{2}y", "(√2)y"),
    ("a \\le b", "a ≤ b"),
    ("\\int x\\,dx", "∫ x dx"),
    ("\\sin x + \\log_{2} n", "sin x + log₂ n"),
))
def test_latex_reads_like_maths_in_a_list(latex, plain) -> None:
    assert readable(latex) == plain


def test_the_equation_window_groups_its_keys(show) -> None:
    from ui.dialogs.equation_dialog import EquationDialog

    dlg = show(EquationDialog())
    assert isinstance(dlg, DialogShell) and dlg.lbl_title.text() == "Equation"
    assert [b.text() for b in dlg.page_buttons] == ["Common", "Greek", "Relations", "Arrows"]
    dlg.page_buttons[3].click()
    arrow = next(k for k in dlg.keys if k.toolTip() == "\\Rightarrow")
    assert arrow.isVisible() and not next(k for k in dlg.keys if k.toolTip().startswith("Fraction")).isVisible()
    arrow.click()
    assert dlg.latex() == "\\Rightarrow"
    QTest.keyClicks(dlg.input, "n")
    assert "n" in dlg.latex(), "typing still goes into the equation"
    assert "Type / for a fraction, ^ for a power, _ for an index, or \\alpha for α." in _words(dlg)
    assert dlg.rad_inline.text() == "In the text" and dlg.rad_display.text() == "On its own line" and dlg.rad_inline.isChecked()


def test_every_key_types_what_it_shows(show) -> None:
    from ui.dialogs.equation_dialog import EquationDialog

    dlg = show(EquationDialog())
    for key in dlg.keys:
        dlg.editor.__init__()
        key.click()
        assert dlg.latex() or key.toolTip().startswith(("Superscript", "Subscript", "Brackets", "Power", "Index")), key.toolTip()


def test_math_ink_reads_the_writing_and_offers_matches(show) -> None:
    from ui.dialogs.math_ink_dialog import MathInkDialog

    dlg = show(MathInkDialog(MathInkService([_Reader()]), whiteboard_ink=lambda: Ink()))
    assert dlg.lbl_title.text() == "Math Ink" and dlg.lbl_purpose.text() == "Write a formula by hand and turn it into text."
    for text in ("Undo", "Clear", "Use whiteboard writing", "Read my writing", "Insert"):
        assert text in _buttons(dlg), text
    assert not dlg.banner.isVisible(), "nothing to warn about"
    dlg.canvas.add_stroke([(10, 10), (90, 60)])
    dlg.btn_recognise.click()
    _pump()
    assert [dlg.candidates.item(i).text() for i in range(2)] == ["x²+y²", "x²+yᶻ"]
    assert dlg.edit.text() == "x^{2}+y^{2}" and dlg.btn_insert.isEnabled()
    dlg.candidates.setCurrentRow(1)
    assert dlg.edit.text() == "x^{2}+y^{z}" and dlg.chip_conf.text() == "Check this"


def test_without_a_reader_math_ink_says_so_and_offers_the_editor(show) -> None:
    from ui.dialogs.math_ink_dialog import MathInkDialog

    asked = []
    dlg = show(MathInkDialog(MathInkService([]), open_equation_editor=asked.append))
    assert dlg.banner.isVisible() and dlg.banner.property("tone") == "warning"
    assert "isn't installed yet" in dlg.lbl_status.text() and not dlg.btn_recognise.isVisible()
    dlg.btn_editor.click()
    assert asked == ["$"]


def _picture() -> QImage:
    img = QImage(300, 100, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.white)
    return img


def test_formula_from_a_picture_starts_with_what_to_do(show) -> None:
    from ui.dialogs.formula_import_dialog import FormulaImportDialog

    dlg = show(FormulaImportDialog(FormulaImportService([]), open_equation_editor=lambda _d: None, sources={
        "file": ("Open picture", _picture), "paste": ("Paste", QImage), "slide": ("This slide's picture", _picture)}))
    assert dlg.lbl_title.text() == "Formula from a picture"
    assert dlg.lbl_status.text() == ("Reading formulas from pictures isn't installed yet. "
                                     "You can still type the formula below.")
    assert "No picture yet" in _words(dlg) and "Open a picture or paste a screenshot" in _words(dlg)
    assert "Use the Equation editor" in _buttons(dlg) and not dlg.btn_insert.isEnabled()
    dlg.source_buttons["paste"].click()
    assert dlg.lbl_problems.isVisible() and "No picture" in dlg.lbl_problems.text()
    dlg.source_buttons["file"].click()
    _pump()
    assert dlg.crop.isVisible() and "No picture yet" not in _words(dlg) and not dlg.lbl_problems.isVisible()
    dlg.edit.setText("x^2")
    assert dlg.btn_insert.isEnabled()


@pytest.fixture
def history(show, tmp_path):
    from ui.equation_history import EquationHistoryDialog

    svc = EquationHistoryService(lambda: tmp_path)
    svc.record("typed", "x^{2}+y^{2}", display=False)
    svc.record("editor", "\\frac{a}{b}", display=True)
    return show(EquationHistoryDialog(svc, lambda: "", lambda _id: True)), svc


def test_equation_history_lists_equations_you_can_read(history) -> None:
    dlg, _svc = history
    assert dlg.lbl_title.text() == "Equation history"
    rows = dlg.list.rows()
    assert {r.lbl_title.text() for r in rows} == {"a/b", "x²+y²"} and all(r.lbl_line.text().startswith("Today, ") for r in rows)
    assert dlg.latex.text() == dlg.current().final_latex and dlg.latex.isReadOnly()
    dlg.btn_copy.click()
    assert QApplication.clipboard().text() == dlg.current().final_latex
    assert not dlg.details.isVisible()
    dlg.btn_details.click()
    assert dlg.details.isVisible() and "How it got there" in dlg.details.toPlainText()


def test_deleting_the_last_equation_leaves_an_explanation(history) -> None:
    dlg, svc = history
    dlg.btn_delete.click()
    dlg.btn_delete.click()
    assert dlg.list.count() == 0 and not dlg.btn_copy.isEnabled() and "No equations yet" in _words(dlg)


def test_when_words() -> None:
    from ui.equation_history import when_words

    now = datetime(2026, 12, 26, 14, 0)
    assert when_words("2026-12-26T13:30:00", now) == "Today, 13:30"
    assert when_words((now - timedelta(days=1)).isoformat(), now) == "Yesterday"
    assert when_words("2026-12-18T10:00:00", now) == "18 December"
    assert when_words("2025-12-18T10:00:00", now) == "18 December 2025"
    assert when_words("odd", now) == "odd" and isinstance(now.date(), date)
