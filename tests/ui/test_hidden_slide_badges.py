"""P3-30: hidden slides get a crossed-eye badge and dimmed thumbnail in the sorter and Go to Slide."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidgetItem

from contracts.view_states import SlideSummary
from infrastructure.powerpoint.static_backend import extract_pptx_slides_stdlib
from ui.slide_badges import GoToSlideDialog, decorate_item, slide_icon, sorter_signature

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "pptx" / "F-E_hidden_slide.pptx"


def _app():
    return QApplication.instance() or QApplication([])


def test_ooxml_fixture_hidden_flag_reaches_slide_summaries() -> None:
    info, slides = extract_pptx_slides_stdlib(FIXTURE)
    assert info.hidden_slides == (2,)
    assert [s.hidden for s in slides] == [False, True, False]


def test_sorter_item_is_badged_dimmed_and_announced(tmp_path: Path) -> None:
    _app()
    thumb = tmp_path / "t.png"
    img = QImage(160, 90, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    img.save(str(thumb))
    vis = decorate_item(QListWidgetItem(), SlideSummary(1, "Intro", thumbnail_path=str(thumb)))
    hid = decorate_item(QListWidgetItem(), SlideSummary(2, "Answers", thumbnail_path=str(thumb), hidden=True))
    assert hid.data(Qt.ItemDataRole.UserRole) == 2 and hid.data(Qt.ItemDataRole.UserRole + 1) is True
    assert "hidden" in hid.data(Qt.ItemDataRole.AccessibleTextRole) and "skips" in hid.toolTip()
    assert "[Hidden]" not in hid.text() and vis.data(Qt.ItemDataRole.UserRole + 1) is False
    # dimmed: the hidden thumbnail's centre pixel is more transparent than the visible one
    hv = slide_icon(SlideSummary(2, "A", thumbnail_path=str(thumb), hidden=True)).pixmap(96, 54).toImage()
    vv = slide_icon(SlideSummary(1, "A", thumbnail_path=str(thumb))).pixmap(96, 54).toImage()
    c = (hv.width() // 3, hv.height() // 2)
    assert hv.pixelColor(*c).alpha() < vv.pixelColor(*c).alpha()


def test_signature_changes_when_hidden_flag_changes() -> None:
    a = (SlideSummary(1, "x"), SlideSummary(2, "y"))
    b = (SlideSummary(1, "x"), SlideSummary(2, "y", hidden=True))
    assert sorter_signature(a) != sorter_signature(b)


def test_go_to_slide_dialog_filters_and_returns_hidden_slides_too() -> None:
    _app()
    _info, slides = extract_pptx_slides_stdlib(FIXTURE)
    dlg = GoToSlideDialog(slides, 1)
    try:
        assert dlg.list.count() == 3 and dlg.selected_slide() == 1
        assert dlg.lbl_hidden.isVisibleTo(dlg) and "1 hidden slide" in dlg.lbl_hidden.text()
        QTest.keyClicks(dlg.filter, "hidden")
        assert dlg.selected_slide() == 2
        dlg.filter.clear()
        QTest.keyClicks(dlg.filter, "3")
        assert dlg.selected_slide() == 3
        QTest.keyClick(dlg.filter, Qt.Key.Key_Up)
        assert dlg.selected_slide() in (2, 3)
    finally:
        dlg.close()


def test_stage_sorter_uses_badges(tmp_path: Path) -> None:
    from application.workspace_controller import WorkspacePaths
    from bootstrap import create_application

    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        from dataclasses import replace

        _info, slides = extract_pptx_slides_stdlib(FIXTURE)
        st = replace(w.controller.presentation.view_state(), slides=slides, slide_count=3, slide_index=1, deck_name="F-E.pptx")
        w.stage.apply_state(st)
        items = [w.stage.sorter_list.item(i) for i in range(w.stage.sorter_list.count())]
        assert [bool(i.data(Qt.ItemDataRole.UserRole + 1)) for i in items] == [False, True, False]
        assert not items[1].icon().isNull()
    finally:
        w.close()
        boot.uninstall_crash_hook()
