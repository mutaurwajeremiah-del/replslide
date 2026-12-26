"""Full-screen Code Focus (P2-16): code fills the screen at projector font size.

Ctrl+Shift+C toggles. Entering remembers the window state, split, Bottom Panel, Workbench
mode and editor font size; leaving restores every one of them. Only widgets are hidden
and shown, so nothing in the project or settings changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from PySide6.QtCore import Qt

from contracts.enums import WorkbenchMode

if TYPE_CHECKING:  # pragma: no cover
    from ui.main_window import MainWindow

DEFAULT_FOCUS_PX = 22


@dataclass
class _Saved:
    window_state: Qt.WindowState
    h_sizes: list[int]
    stage_visible: bool
    workbench_visible: bool
    bottom_collapsed: bool
    command_bar_visible: bool
    status_visible: bool
    mode: WorkbenchMode
    font_px: int


class CodeFocus:
    def __init__(self, window: "MainWindow") -> None:
        self._w = window
        self._saved: Optional[_Saved] = None

    @property
    def active(self) -> bool:
        return self._saved is not None

    def focus_font_px(self) -> int:
        proj = self._w.tokens.projector() or {}
        return max(DEFAULT_FOCUS_PX, int(proj.get("code", DEFAULT_FOCUS_PX)))

    def toggle(self) -> bool:
        if self.active:
            self.exit()
        else:
            self.enter()
        return self.active

    def enter(self, *, for_show: bool = False) -> None:
        """``for_show``: the show bar and the status bar stay, and the bar is the way back."""
        if self.active:
            return
        w = self._w
        # Only from an open project's workspace page: on Home the Stage and command bar are
        # hidden, and snapshotting that state would hide them for good on exit.
        if w.controller.projects.root is None or w.pages.currentWidget() is not w.workspace_page:
            return
        ed = w.workbench.editor
        self._saved = _Saved(
            window_state=w.windowState(),
            h_sizes=w.h_splitter.sizes(),
            stage_visible=w.stage.isVisible(),
            workbench_visible=not w.workbench.isHidden(),
            bottom_collapsed=w.bottom_panel.is_collapsed,
            command_bar_visible=w.command_bar.isVisible(),
            status_visible=w.statusBar().isVisible(),
            mode=w.workbench.mode,
            font_px=ed.font().pixelSize() if ed.font().pixelSize() > 0 else 16,
        )
        w.workbench.set_mode(WorkbenchMode.CODE)
        w.stage.hide()
        w.file_list.set_code_focus(True)
        w.bottom_panel.set_collapsed(True)
        w.bottom_panel.setVisible(not for_show)  # it comes back when a program runs
        w.command_bar.hide()
        w.statusBar().setVisible(for_show and w.statusBar().isVisible())
        w.workbench.show()
        w.showFullScreen()
        ed.zoom_to(self.focus_font_px())
        ed.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if not for_show:
            w.toast.show_toast("Code Focus — press Ctrl+Shift+C to return.")

    def exit(self) -> None:
        saved, self._saved = self._saved, None
        if saved is None:
            return
        w = self._w
        w.workbench.editor.zoom_to(saved.font_px)
        w.command_bar.setVisible(saved.command_bar_visible)
        w.statusBar().setVisible(saved.status_visible)
        w.stage.setVisible(saved.stage_visible)
        w.workbench.setVisible(saved.workbench_visible)
        w.bottom_panel.show()
        w.bottom_panel.set_collapsed(saved.bottom_collapsed)
        w.workbench.set_mode(saved.mode)
        w.file_list.set_code_focus(False)
        w.setWindowState(saved.window_state)
        if saved.window_state & Qt.WindowState.WindowFullScreen:
            w.showFullScreen()
        elif saved.window_state & Qt.WindowState.WindowMaximized:
            w.showMaximized()
        else:
            w.showNormal()
        if sum(saved.h_sizes) > 0:
            w.h_splitter.setSizes(saved.h_sizes)
        if hasattr(w, "_sync_layout_buttons"):
            w._sync_layout_buttons()
