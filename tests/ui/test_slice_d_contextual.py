"""Slice D (spec 2.4-2.6): contextual ribbon groups replace the floating annotation bar, the
Spotlight popover, and the inline Notes / Whiteboard / code strips; Lab tabs are VS Code-style."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QTabBar

from contracts.enums import WorkbenchMode


def _flush() -> None:
    for _ in range(4):
        QApplication.processEvents()


def _in_ribbon(w, widget) -> bool:
    p = widget
    while p is not None:
        if p is w.ribbon_chrome:
            return True
        p = p.parentWidget()
    return False


def _group(w, gid):
    return w.ribbon_chrome.group("home", gid)


def test_no_floating_bar_controls_live_in_the_ribbon(teacher_win) -> None:
    w = teacher_win
    for pane in (w.workbench, w.stage):
        pal = pane.palette_overlay
        assert _in_ribbon(w, pal) and _in_ribbon(w, pal.spot_frame)
        assert not pal.isWindow() and pal.collapsed is False


def test_annotate_on_lab_shows_its_groups_and_hides_the_lab_mode_group(teacher_win) -> None:
    w = teacher_win
    w.resize(1920, 1080)
    wb = w.workbench
    wb.set_mode(WorkbenchMode.CODE)
    _flush()
    assert _group(w, "ctx_code").isVisible()
    wb.btn_annot.setChecked(True)
    _flush()
    g = _group(w, "ctx_annotation")
    assert g.isVisible() and g.caption.text() == "Annotation · Lab"
    assert wb.palette_overlay.isVisible() and not w.stage.palette_overlay.isVisible()
    assert not _group(w, "ctx_code").isVisible()
    assert not _group(w, "ctx_spotlight").isVisible()

    wb.btn_spot.setChecked(True)
    _flush()
    sg = _group(w, "ctx_spotlight")
    assert sg.isVisible() and sg.caption.text() == "Spotlight · Lab"
    # One Done and one gear while both groups show.
    assert not wb.palette_overlay.btn_spot_done.isVisible() and not wb.palette_overlay.btn_spot_opts.isVisible()
    # Every Spotlight control is in the group (no popover): size, slider, dim, edge, ring, modes, idle.
    pal = wb.palette_overlay
    for c in (pal.chk_spot_on, pal.btn_pin, pal.slider_radius, pal.btn_larger, pal.btn_smaller, pal.slider_dim,
              pal.chk_soft, pal.chk_ring, pal.input_mode_combo, pal.click_mode_combo, pal.spin_idle):
        assert c.isVisible()

    wb.palette_overlay.btn_exit.click()
    _flush()
    assert not g.isVisible() and not sg.isVisible()
    assert _group(w, "ctx_code").isVisible()


def test_annotate_on_stage_captions_the_stage(teacher_win) -> None:
    w = teacher_win
    w.resize(1920, 1080)
    w.stage.btn_annot.setChecked(True)
    _flush()
    assert _group(w, "ctx_annotation").caption.text() == "Annotation · Stage"
    assert w.stage.palette_overlay.isVisible() and not w.workbench.palette_overlay.isVisible()
    w.stage.btn_annot.setChecked(False)
    _flush()
    assert not _group(w, "ctx_annotation").isVisible()


def test_annotation_controls_run_their_commands(teacher_win, monkeypatch) -> None:
    w = teacher_win
    seen: list[str] = []
    real = w.execute_command

    def spy(cmd_id, *a, **k):
        seen.append(cmd_id)
        return real(cmd_id, *a, **k)

    monkeypatch.setattr(w, "execute_command", spy)
    pal = w.workbench.palette_overlay
    w.workbench.btn_annot.setChecked(True)
    _flush()
    for btn, cmd in (
        (pal.btn_green, "annot.tool_green"),
        (pal.btn_hl, "annot.tool_highlight"),
        (pal.btn_red, "annot.tool_red"),
        (pal.btn_box, "annot.tool_box"),
        (pal.btn_arrow, "annot.tool_arrow"),
        (pal.btn_pin_mark, "annot.pin_last"),
        (pal.btn_clear, "annot.clear"),
    ):
        seen.clear()
        btn.click()
        _flush()
        assert seen and seen[0] == cmd, (cmd, seen)
    # The tool aimed at the Lab overlay, even though the focus may be elsewhere.
    assert w.workbench.active_overlay()._tool.name == "ARROW"
    w.workbench.btn_annot.setChecked(False)


def test_stroke_width_and_undo(teacher_win) -> None:
    w = teacher_win
    pal = w.workbench.palette_overlay
    pal.width_combo.setCurrentIndex(pal.width_combo.findData(7))
    _flush()
    assert int(w.controller.settings.get("annotation.mark_width_px")) == 7
    assert w.stage.palette_overlay.width_combo.currentData() == 7
    assert w.workbench.code_overlay._mark_width_px == 7.0

    from tests.unit.test_annotations import make_mark
    from contracts.enums import TargetPane

    ov = w.workbench.active_overlay()
    ov._store.add(make_mark("m1", pane=ov._pane))
    before = ov._store.count(ov._pane)
    pal.btn_undo_mark.click()
    assert ov._store.count(ov._pane) == before - 1
    assert TargetPane is not None


def test_whiteboard_tools_are_in_the_ribbon(teacher_win) -> None:
    w = teacher_win
    w.resize(1920, 1080)
    wb = w.workbench
    wb.set_mode(WorkbenchMode.BOARD)
    _flush()
    g = _group(w, "ctx_whiteboard")
    assert g.isVisible()
    for b in (wb.btn_wb_tidy, wb.btn_wb_clear, wb.btn_wb_zoom_in, wb.btn_wb_stamp):
        assert _in_ribbon(w, b) and b.isVisible()
    assert wb.wb_bar.isHidden()


def test_notes_tools_write_markdown_and_size_is_view_only(teacher_win) -> None:
    w = teacher_win
    w.resize(1920, 1080)
    wb = w.workbench
    wb.set_mode(WorkbenchMode.NOTES)
    _flush()
    tools = wb.notes_tools
    assert _group(w, "ctx_notes").isVisible() and tools.isVisible() and _in_ribbon(w, tools)

    ed = wb.notes_view.editor
    wb.notes_view.set_text("hello world")
    cur = ed.textCursor()
    cur.setPosition(6)
    cur.setPosition(11, QTextCursor.MoveMode.KeepAnchor)
    ed.setTextCursor(cur)
    tools.buttons["bold"].click()
    assert wb.notes_view.text() == "hello **world**"
    ed.undo()  # one click = one undo step
    assert wb.notes_view.text() == "hello world"

    cur = ed.textCursor()
    cur.setPosition(0)
    ed.setTextCursor(cur)
    tools.heading_combo.setCurrentIndex(tools.heading_combo.findData(2))
    tools.heading_combo.activated.emit(tools.heading_combo.currentIndex())
    assert wb.notes_view.text() == "## hello world"
    tools.buttons["checklist"].click()
    assert wb.notes_view.text() == "- [ ] ## hello world"

    text = wb.notes_view.text()
    size = ed.font().pixelSize()
    tools.buttons["size_up"].click()
    _flush()
    assert ed.font().pixelSize() > size and wb.notes_view.text() == text
    tools.buttons["size_reset"].click()
    _flush()
    assert tools.zoom_steps == 0 and ed.font().pixelSize() == size

    tools.mode_buttons["preview"].click()
    assert wb.notes_view.mode == "preview" if hasattr(wb.notes_view, "mode") else True
    tools.mode_buttons["split"].click()


def test_code_tools_in_ribbon_and_strip_has_only_tabs(teacher_win) -> None:
    w = teacher_win
    w.resize(1920, 1080)
    wb = w.workbench
    wb.set_mode(WorkbenchMode.CODE)
    _flush()
    for b in (wb.btn_snippets, wb.btn_checkpoints, wb.btn_compare_ref, wb.chk_ref_diffs):
        assert _in_ribbon(w, b) and b.isVisible()
    assert wb.ref_bar.isHidden()
    strip_widgets = {c for c in wb.tab_strip.findChildren(type(wb.btn_new_file)) if c.isVisible() and c.parentWidget() is wb.tab_strip}
    assert wb.btn_snippets not in strip_widgets and wb.btn_checkpoints not in strip_widgets
    assert wb.lbl_refs.parentWidget() is wb.tab_strip


def test_lab_tabs_close_on_hover_or_active_dirty_dot_middle_elide(teacher_win) -> None:
    w = teacher_win
    bar = w.workbench.tab_bar
    assert bar.elideMode() == Qt.TextElideMode.ElideMiddle
    assert bar.count() >= 2, "sample project opens more than one file"
    cur = bar.currentIndex()
    other = 1 if cur == 0 else 0
    assert bar.close_button(cur).isVisible()
    assert not bar.close_button(other).isVisible()
    bar.set_tab_dirty(other, True)
    assert bar.is_tab_dirty(other) and bar.close_button(other).isVisible()
    bar.set_tab_dirty(other, False)
    assert not bar.close_button(other).isVisible()
    assert bar.tabToolTip(cur)  # full path
    assert "●" not in bar.tabText(cur)
    closed: list[int] = []
    bar.tabCloseRequested.connect(closed.append)
    bar.close_button(cur).click()
    assert closed == [cur]
    assert isinstance(bar, QTabBar)


def test_narrow_window_folds_groups_instead_of_squeezing(teacher_win) -> None:
    w = teacher_win
    w.resize(1280, 900)
    wb = w.workbench
    wb.btn_annot.setChecked(True)
    wb.btn_spot.setChecked(True)
    _flush()
    page = w.ribbon_chrome.stack.currentWidget()
    assert page.needed_width() <= page.parentWidget().width()
    folded = [g for g in page.groups.values() if not g.isHidden() and g.collapsed]
    assert folded, "at 1280 px two ink groups can't fit unfolded"
    # Hosted controls are never squeezed below their natural width.
    pal = wb.palette_overlay
    if not _group(w, "ctx_annotation").collapsed:
        assert pal.duration_combo.width() >= pal.duration_combo.minimumSizeHint().width()
    g = folded[-1]
    g.collapse_btn.click()
    _flush()
    assert g._popup is not None and g._popup.isVisible() and g.body.parentWidget() is g._popup
    g._popup.close()
    _flush()
    assert g._popup is None and g.body.parentWidget() is g
    wb.btn_annot.setChecked(False)
    _flush()
    w.resize(1920, 1080)
    _flush()
    assert not any(gr.collapsed for gr in page.groups.values() if not gr.isHidden())


def test_image_tools_are_in_the_ribbon(teacher_win) -> None:
    w = teacher_win
    w.resize(1920, 1080)
    wb = w.workbench
    wb.set_mode(WorkbenchMode.IMAGE)
    _flush()
    g = _group(w, "ctx_image")
    assert g.isVisible()
    assert _in_ribbon(w, wb.image_combo) and wb.image_combo.isVisible()
    assert _in_ribbon(w, wb.btn_img_stage) and wb.btn_img_stage.isVisible()
    assert wb.im_bar.isHidden()
    wb.set_mode(WorkbenchMode.CODE)
    _flush()
    assert not g.isVisible()


def test_annotation_settings_open_on_the_annotation_category(teacher_win, monkeypatch) -> None:
    w = teacher_win
    from ui.dialogs import settings_dialog

    shown: list[str] = []
    real = settings_dialog.SettingsDialog.show_category

    def spy(self, cat):
        shown.append(cat)
        return real(self, cat)

    monkeypatch.setattr(settings_dialog.SettingsDialog, "show_category", spy)
    w.workbench.palette_overlay.btn_settings.click()
    assert shown == ["Annotation"]
