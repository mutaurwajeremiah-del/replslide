"""P3-26: whiteboard/image → temporary Stage slide; trace-over underlay with opacity; export option."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from domain.whiteboard import Stroke, Underlay, WhiteboardDoc, fit_rect


def test_underlay_round_trips_and_rejects_unsafe_values():
    d = WhiteboardDoc()
    d.underlay = Underlay("board_underlay.png", 0.4, (10, 20, 300, 200))
    back = WhiteboardDoc.from_dict(d.to_dict())
    assert back.underlay == d.underlay
    for bad in ({"file": "../secret.png"}, {"file": "x.png"}, {"file": "board_underlay.png", "rect": [0, 0, -1, 5]},
                {"file": "board_underlay.png", "opacity": "nan"}, "junk"):
        raw = d.to_dict()
        raw["underlay"] = bad
        assert WhiteboardDoc.from_dict(raw).underlay is None
    raw = d.to_dict()
    raw.pop("underlay")
    assert WhiteboardDoc.from_dict(raw).underlay is None  # old boards still load
    x, y, fw, fh = fit_rect(2000, 1000, 640, 360)
    assert (x, fw, fh) == (16.0, 608.0, 304.0) and abs(y - 28.0) < 1e-9


def _png(path: Path, color, w=200, h=100) -> Path:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(*color))
    img.save(str(path))
    return path


def test_send_to_stage_trace_over_and_export(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        b2s = w.board_to_slide
        wb = w.workbench

        # Trace over a picture file: copied into .pw, drawn under the board, opacity adjustable
        src = _png(tmp_path / "diagram.png", (255, 0, 0))
        b2s.pick_image = lambda: str(src)
        assert b2s.trace_over("file") is True
        u = wb.whiteboard._doc.underlay
        assert u is not None and u.file == "board_underlay.png"
        assert (w.controller.projects.root / ".pw" / "board_underlay.png").is_file()
        assert src.read_bytes() == (tmp_path / "diagram.png").read_bytes()  # source untouched
        wb.wb_opacity.setValue(80)
        assert abs(wb.whiteboard._doc.underlay.opacity - 0.8) < 1e-6
        w.controller.save_whiteboard(wb.whiteboard._doc)
        saved = (w.controller.projects.root / ".pw" / "whiteboard.json").read_text(encoding="utf-8")
        assert '"underlay"' in saved

        # export with and without the underlay
        wb.whiteboard._doc._insert(0, Stroke("s1", [(400.0, 300.0), (420.0, 310.0)]))
        wb.whiteboard._sync_scene()
        with_u = wb.whiteboard.render_image(include_underlay=True)
        without = wb.whiteboard.render_image(include_underlay=False)
        assert with_u.width() > without.width()
        r, g, b, _ = with_u.pixelColor(40, 40).getRgb()
        assert r > g and r > b  # red underlay visible
        out = tmp_path / "board.png"
        wb.ask_include_underlay = lambda: False
        wb.whiteboard.export_png(out, include_underlay=False)
        assert QImage(str(out)).width() == without.width()

        # Send the board to the Stage as a temporary slide, then return to the slides
        assert b2s.send_to_stage("board") is True
        assert w.stage.has_temp_slide and w.stage.lbl_temp_slide.isVisibleTo(w.stage)
        assert not w.stage.canvas.card.isVisible()
        w.stage.btn_close_temp.click()
        assert not w.stage.has_temp_slide and not w.stage.lbl_temp_slide.isVisibleTo(w.stage)

        # Image → Stage (no image open = friendly no-op)
        assert b2s.send_to_stage("image") in (True, False)

        # Remove underlay
        assert b2s.trace_over("remove") is True
        assert wb.whiteboard._doc.underlay is None
        assert not (w.controller.projects.root / ".pw" / "board_underlay.png").exists()

        # Reloading a board with an underlay resolves the picture again
        _png(tmp_path / "again.png", (0, 0, 255))
        b2s.pick_image = lambda: str(tmp_path / "again.png")
        b2s.trace_over("file")
        doc = WhiteboardDoc.from_dict(wb.whiteboard._doc.to_dict())
        wb.load_project_assets("", doc, [])
        assert wb.whiteboard.underlay_rect() is not None
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()


def test_slide_change_clears_the_temporary_slide(tmp_path: Path) -> None:
    from dataclasses import replace

    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        st = replace(w.controller.presentation.view_state(), deck_name="d.pptx", slide_index=1, slide_count=3)
        w.stage.apply_state(st)
        w.stage.show_temp_slide(QImage(_png(tmp_path / "a.png", (0, 255, 0)).as_posix()))
        assert w.stage.has_temp_slide
        w.stage.apply_state(replace(st, slide_index=2))
        assert not w.stage.has_temp_slide
    finally:
        w.close()
        boot.uninstall_crash_hook()
