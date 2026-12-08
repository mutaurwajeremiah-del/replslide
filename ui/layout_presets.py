"""Command-bar menu button for workspace layout presets (P2-15)."""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QMenu, QToolButton, QWidget

from domain.layout_presets import LAYOUT_PRESETS
from ui import chrome


def build_layout_preset_button(parent: QWidget, run_command: Callable[[str], object]) -> QToolButton:
    btn = chrome.tool_button(parent, text="Presets", icon="layout-grid", tip="Layout presets: set the Lab / Stage split in one click")
    btn.setAccessibleName("Layout presets")
    menu = QMenu(btn)
    for p in LAYOUT_PRESETS:
        pct = int(round(p.workbench_share * 100))
        act = menu.addAction(f"{p.label}  ·  code {pct} %")
        act.setToolTip(p.hint)
        act.setData(p.id)
        act.triggered.connect(lambda _c=False, pid=p.id: run_command(f"view.layout_{pid}"))
    btn.setMenu(menu)
    btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    return btn
