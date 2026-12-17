"""Whiteboard ribbon group builder (v2.x B5): split Drawing tools vs Canvas tools.

Pure UI helper with zero hex colour literals and zero infrastructure imports.
"""

from __future__ import annotations

from typing import Iterable, Optional

from PySide6.QtWidgets import QGridLayout, QWidget


def _build_two_row_strip(widgets: Iterable[Optional[QWidget]], *, name: str) -> QWidget:
    items: list[tuple[QWidget, bool]] = []
    for w in widgets:
        if w is None:
            continue
        items.append((w, w.isHidden()))

    host = QWidget()
    host.setObjectName(name)
    grid = QGridLayout(host)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(2)
    grid.setVerticalSpacing(2)
    per_row = max(1, -(-len(items) // 2))
    for i, (w, was_hidden) in enumerate(items):
        w.setParent(host)
        w.setVisible(not was_hidden)
        grid.addWidget(w, i // per_row, i % per_row)
    return host


def split_whiteboard_toolbar(wb) -> tuple[QWidget, QWidget]:
    """Split ``wb.wb_bar`` controls into ``(drawing_tools, canvas_tools)`` 2-row strips.

    Preserves every widget instance, attribute, accessible name, and signal connection.
    """
    tool_order = ("pen", "highlighter", "eraser", "rect", "ellipse", "line", "arrow", "text")
    tool_btns = [
        wb._wb_tool_buttons[k]
        for k in tool_order
        if k in getattr(wb, "_wb_tool_buttons", {})
    ]
    drawing_widgets: list[Optional[QWidget]] = [
        *tool_btns,
        getattr(wb, "btn_wb_stamp", None),
        getattr(wb, "btn_wb_stamp_pick", None),
        *[sw for sw, _tok in getattr(wb, "_wb_swatches", ())],
        getattr(wb, "wb_color_combo", None),
        getattr(wb, "wb_width_combo", None),
        getattr(wb, "btn_wb_undo", None),
        getattr(wb, "btn_wb_redo", None),
    ]
    canvas_widgets: list[Optional[QWidget]] = [
        getattr(wb, "btn_wb_zoom_out", None),
        getattr(wb, "btn_wb_zoom_reset", None),
        getattr(wb, "btn_wb_zoom_in", None),
        getattr(wb, "btn_wb_theme", None),
        getattr(wb, "btn_wb_clear", None),
        getattr(wb, "btn_wb_tidy", None),
        getattr(wb, "btn_wb_trace", None),
        getattr(wb, "btn_wb_stage", None),
        getattr(wb, "btn_wb_export", None),
    ]

    drawing_strip = _build_two_row_strip(drawing_widgets, name="ribbonHostedStrip")
    canvas_strip = _build_two_row_strip(canvas_widgets, name="ribbonHostedStrip")
    if hasattr(wb, "wb_bar") and wb.wb_bar is not None:
        wb.wb_bar.hide()
    return drawing_strip, canvas_strip
