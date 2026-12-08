"""P3-27 formula image import: cleaning, licence gate, shared ranking, dialog and command."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from application.formula_import_service import FormulaImportService
from application.math_ink_service import rank_candidates
from domain.formula_image import FormulaImage, FormulaRecognizer, NullFormulaRecognizer, clean_formula, otsu_threshold
from domain.math_ink import Candidate
from ui.dialogs.formula_import_dialog import FormulaImportDialog, to_formula_image

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "formula"


def _app():
    return QApplication.instance() or QApplication([])


class FakeOCR:
    name = "fake-ocr"

    def __init__(self):
        self.seen = []

    def availability(self):
        return True, ""

    def recognise_image(self, image):
        self.seen.append(image)
        return (Candidate("\\frac{a+b}{2}=\\sum_{i=1}^{n}x_i", 0.86), Candidate("\\frac{a+b}{2}", 0.4),
                Candidate("\\frac{a+b}{2}", 0.3), Candidate(" ", 0.9))


def test_cleaning_trims_to_the_formula_and_handles_dark_slides():
    _app()
    light = to_formula_image(QImage(str(FIX / "textbook_formula.png")))
    dark = to_formula_image(QImage(str(FIX / "dark_slide_formula.png")))
    a, b = clean_formula(light), clean_formula(dark)
    assert a.width < light.width - 100 and a.height < light.height - 80  # 80/60 px page margins removed
    assert set(a.gray) <= {0, 255} and a.gray.count(0) > 50
    assert abs(a.width - b.width) <= 2 and abs(a.height - b.height) <= 2  # inverted slide gives the same crop
    assert a.row(0).count(0) == 0  # margin row above the ink


def test_cleaning_refuses_tiny_blank_and_huge_crops():
    blank = FormulaImage(50, 30, bytes([255]) * 1500)
    with pytest.raises(ValueError, match="No formula"):
        clean_formula(blank)
    with pytest.raises(ValueError, match="larger"):
        clean_formula(FormulaImage(4, 4, bytes(16)))
    with pytest.raises(ValueError):
        FormulaImage(3, 3, b"xx")
    with pytest.raises(ValueError, match="outside"):
        blank.crop(60, 0, 5, 5)
    assert 1 <= otsu_threshold(bytes([10] * 50 + [240] * 50)) <= 240


def test_gate_and_shared_ranking():
    svc = FormulaImportService()
    ok, msg = svc.status()
    assert not ok and "licence" in msg and "Equation Editor" in msg
    assert isinstance(NullFormulaRecognizer(), FormulaRecognizer)
    _app()
    img = to_formula_image(QImage(str(FIX / "textbook_formula.png")))
    assert "licence" in svc.recognise(img).error
    fake = FakeOCR()
    svc.register(fake)
    res = svc.recognise(img)
    assert res.ok and res.recogniser == "fake-ocr" and [c.latex for c in res.candidates] == [
        "\\frac{a+b}{2}=\\sum_{i=1}^{n}x_i", "\\frac{a+b}{2}"]
    assert fake.seen[0].width < img.width  # the recogniser gets the cleaned crop
    assert rank_candidates([Candidate("x", 2.0), Candidate("x", "bad")]) == (Candidate("x", 1.0),)
    assert "No formula" in svc.recognise(FormulaImage(40, 40, bytes([255]) * 1600)).error


def test_dialog_crop_recognise_review_insert():
    _app()
    svc = FormulaImportService([FakeOCR()])
    dlg = FormulaImportDialog(svc, sources={"file": ("Open Picture…", lambda: QImage(str(FIX / "textbook_formula.png")))})
    try:
        assert not dlg.btn_recognise.isEnabled()
        dlg.source_buttons["file"].click()
        assert dlg.btn_recognise.isEnabled() and dlg.lbl_clean.pixmap() is not None
        dlg.crop.set_selection(QRect(0, 0, 20, 20))  # empty corner: nothing to read
        assert not dlg.btn_recognise.isEnabled() and "No formula" in dlg.lbl_clean.text()
        dlg.crop.set_selection(QRect(60, 40, 140, 90))
        res = dlg.recognise()
        assert res.ok and dlg.candidates.count() == 2 and dlg.chip_conf.objectName() == "chipSuccess"
        dlg.edit.setText("\\frac{a+b}{2")
        assert not dlg.btn_insert.isEnabled()
        dlg.edit.setText("\\frac{a+b}{2}")
        dlg.rad_display.setChecked(True)
        assert dlg.btn_insert.isEnabled() and dlg.wrapped() == "$$\\frac{a+b}{2}$$"
    finally:
        dlg.close()


def test_command_opens_gated_dialog_with_editor_fallback(tmp_path: Path):
    from application.workspace_controller import WorkspacePaths
    from bootstrap import create_application
    from contracts.enums import WorkbenchMode

    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        dlg = w._open_formula_import(exec_dialog=False, path=str(FIX / "dark_slide_formula.png"))
        assert w.workbench.mode == WorkbenchMode.NOTES
        assert dlg.banner.objectName() == "bannerWarning" and "licence" in dlg.lbl_status.text()
        assert not dlg.btn_recognise.isEnabled()  # gated, but the crop preview still works
        assert dlg.lbl_clean.pixmap() is not None and not dlg.btn_editor.isHidden()
        dlg.edit.setText("x^{2}")  # typing LaTeX by hand still inserts
        w.insert_equation_text(dlg.wrapped())
        assert "$x^{2}$" in w.workbench.notes_view.editor.toPlainText()  # at the Notes cursor
        dlg.btn_editor.click()
        dlg.close()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
