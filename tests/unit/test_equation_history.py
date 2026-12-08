"""P4-32 equation history & provenance: model, store, and the insert flows."""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from application.equation_history import EquationHistoryService
from domain.equation_history import EquationRecord, edit_trail, link_marker, linked_ids, marker_position, parse_history, search
from domain.math_ink import Candidate

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "formula"


def test_edit_trail_keeps_the_chain():
    assert edit_trail("\\frac{l}{2}", "\\frac{1}{2}") == (("recognised", "\\frac{l}{2}"), ("final", "\\frac{1}{2}"))
    assert edit_trail("x", "x") == (("recognised", "x"),)
    assert edit_trail(None, "y", ["y_", "y_", ""]) == (("edited", "y_"), ("final", "y"))


def test_record_round_trip_and_unsafe_assets_dropped():
    r = EquationRecord("ab12cd34ef", "2026-12-07T10:00:00", "ink", "x^2", True, "m", 0.9, (("x^2", 0.9),),
                       (("final", "x^2"),), "ab12cd34ef.ink.json")
    assert EquationRecord.from_json(r.to_json()) == r
    bad = json.loads(r.to_json())
    bad["asset"] = "../../secret.txt"
    assert EquationRecord.from_json(json.dumps(bad)).asset == ""
    bad["id"] = "../x"
    assert EquationRecord.from_json(json.dumps(bad)) is None
    recs, n_bad = parse_history([r.to_json(), "{torn", ""])
    assert recs == [r] and n_bad == 1
    assert search(recs, "math ink")[0] == r and search(recs, "nothing") == []


def test_links_in_notes():
    notes = f"Intro $x^2${link_marker('ab12cd34ef')} and $$y$${link_marker('0011223344')}"
    assert linked_ids(notes) == ["ab12cd34ef", "0011223344"]
    assert marker_position(notes, "0011223344") > marker_position(notes, "ab12cd34ef") >= 0
    assert marker_position(notes, "ffffffffff") == -1


def test_store_assets_delete_and_off_switch(tmp_path: Path):
    on = [True]
    svc = EquationHistoryService(lambda: tmp_path, lambda: on[0], now_iso=lambda: "2026-12-07T10:00:00")
    a = svc.record("ink", "\\frac{1}{2}", candidates=[("\\frac{l}{2}", 0.6), ("\\frac{1}{2}", 0.3)], picked="\\frac{l}{2}",
                   recogniser="model", ink=[[(0.0, 0.0), (10.0, 5.0)]])
    b = svc.record("image", "E=mc^2", png=b"\x89PNG fake")
    assert a.confidence == 0.6 and a.edits[-1] == ("final", "\\frac{1}{2}")
    assert svc.ink_strokes(a) == [[(0.0, 0.0), (10.0, 5.0)]] and svc.asset_path(b).read_bytes() == b"\x89PNG fake"
    assert {r.id for r in svc.records()} == {a.id, b.id}
    assert svc.delete(b.id) and not (tmp_path / ".pw" / "equations" / b.asset).exists() and svc.get(b.id) is None
    assert not svc.delete("0000000000")
    on[0] = False
    assert svc.record("editor", "x") is None
    assert EquationHistoryService(lambda: None).record("editor", "x") is None


def _window(tmp_path):
    from application.workspace_controller import WorkspacePaths
    from bootstrap import create_application

    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    return boot, w


def test_three_sources_are_recorded_and_linked(tmp_path: Path):
    boot, w = _window(tmp_path)
    try:
        notes = w.workbench.notes_view.editor
        hist = w.controller.equation_history
        # 1) Equation Editor
        ed = w._insert_equation(exec_dialog=False)
        QTest.keyClicks(ed.input, "a/b")
        r1 = w.equation_history_ui.insert(ed)
        ed.close()
        assert r1.source == "editor" and link_marker(r1.id) in notes.toPlainText()
        # 2) Math Ink with a (fake) recogniser: ink + candidates + the lecturer's correction
        class Fake:
            name = "fake-ink"

            def availability(self):
                return True, ""

            def recognise(self, ink):
                return (Candidate("\\frac{l}{2}", 0.62), Candidate("\\frac{1}{2}", 0.3))

        w.controller.math_ink.register(Fake())
        ink = w._open_math_ink(exec_dialog=False)
        ink.show()
        QTest.mousePress(ink.canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        QTest.mouseMove(ink.canvas, QPoint(90, 60))
        QTest.mouseRelease(ink.canvas, Qt.MouseButton.LeftButton, pos=QPoint(90, 60))
        ink.recognise()
        ink.edit.setText("\\frac{1}{2}")
        r2 = w.equation_history_ui.insert(ink)
        ink.close()
        assert r2.source == "ink" and r2.recogniser == "fake-ink" and r2.confidence == 0.62
        assert r2.edits == (("recognised", "\\frac{l}{2}"), ("final", "\\frac{1}{2}")) and hist.ink_strokes(r2)
        # 3) Picture (crop kept as PNG), LaTeX typed by hand because no OCR is installed
        img = w._open_formula_import(exec_dialog=False, path=str(FIX / "textbook_formula.png"))
        img.crop.set_selection(QRect(60, 40, 140, 90))
        img.edit.setText("\\frac{a+b}{2}")
        img.rad_display.setChecked(True)
        r3 = w.equation_history_ui.insert(img)
        img.close()
        assert r3.source == "image" and r3.display and hist.asset_path(r3).suffix == ".png"
        text = notes.toPlainText()
        assert f"$$\\frac{{a+b}}{{2}}$${link_marker(r3.id)}" in text

        dlg = w.equation_history_ui.open(exec_dialog=False)
        assert dlg.list.count() == 3
        dlg.search.setText("picture")
        assert dlg.list.count() == 1 and dlg.preview.pixmap() is not None and not dlg.preview.pixmap().isNull()
        assert dlg._find_in_notes() and notes.textCursor().position() == marker_position(notes.toPlainText(), r3.id)
        dlg.search.clear()
        notes.setPlainText(notes.toPlainText().replace(link_marker(r1.id), ""))  # lecturer removed the link
        dlg.refresh()
        texts = [dlg.list.item(i).text() for i in range(dlg.list.count())]
        assert any("not in Notes" in t for t in texts)
        dlg.close()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()
