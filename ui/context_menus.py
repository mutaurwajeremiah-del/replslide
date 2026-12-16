"""VS Code-style right-click menus (P1-3).

Every menu reuses the window's shared command ``QAction`` objects where a command
exists, so labels, shortcut hints and enabled state stay identical to the menu bar.
Builders return an un-shown ``QMenu`` so they can be unit-tested; ``install`` wires
``customContextMenuRequested`` on each surface and pops the menu.

Cue entries ("Add Cue Here", "Add Cue for This Slide") appear only when the P1-1 Cue
Engine command ids are registered in ``COMMAND_TABLE``.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from PySide6.QtCore import QPoint, QProcess, Qt
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QMenu, QWidget

from contracts.commands import COMMAND_BY_ID
from contracts.enums import DiagnosticCategory

if TYPE_CHECKING:  # pragma: no cover
    from ui.main_window import MainWindow

#: Command ids the Cue Engine (P1-1) registers; menus show them only once they exist.
CUE_ADD_HERE = "cue.add_here"
CUE_ADD_FOR_SLIDE = "cue.add_for_slide"

IS_WINDOWS = sys.platform == "win32"


def reveal_in_explorer(path: str) -> bool:
    """Open Windows Explorer with ``path`` selected. No-op (False) on other platforms."""
    if not IS_WINDOWS or not path:
        return False
    native = str(Path(path))
    proc = QProcess()
    proc.setProgram("explorer.exe")
    set_native = getattr(proc, "setNativeArguments", None)
    if set_native is not None:  # Windows-only Qt API: keeps the /select,"path" quoting intact
        set_native(f'/select,"{native}"')
    else:  # pragma: no cover - defensive
        proc.setArguments([f"/select,{native}"])
    ok = proc.startDetached()
    return bool(ok[0] if isinstance(ok, tuple) else ok)


def _copy_text(text: str) -> None:
    QGuiApplication.clipboard().setText(text)


class ContextMenus:
    """Builds and shows right-click menus for the main window's surfaces."""

    def __init__(self, window: "MainWindow", *, reveal: Callable[[str], bool] = reveal_in_explorer) -> None:
        self._w = window
        self._reveal = reveal

    # ------------------------------------------------------------------ install

    def install(self) -> None:
        w = self._w
        surfaces: list[tuple[QWidget, Callable[[QPoint], Optional[QMenu]]]] = [
            (w.workbench.editor, self.editor_menu),
            (w.workbench.tab_bar, self.tab_menu),
            (w.stage.canvas, self.stage_menu),
            (w.bottom_panel.problems_tree, self.problems_menu),
            (w.home_view.recents_list, self.recent_menu),
        ]
        for widget, builder in surfaces:
            widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            widget.customContextMenuRequested.connect(
                lambda pos, wid=widget, b=builder: self._popup(wid, pos, b)
            )

    @staticmethod
    def _popup(widget: QWidget, pos: QPoint, builder: Callable[[QPoint], Optional[QMenu]]) -> None:
        menu = builder(pos)
        if menu is not None and not menu.isEmpty():
            menu.exec(widget.mapToGlobal(pos))
            menu.deleteLater()

    # ------------------------------------------------------------------ helpers

    def _shared(self, menu: QMenu, cmd_id: str, label: Optional[str] = None) -> Optional[QAction]:
        """Add the window's shared command action, or a relabelled proxy that dispatches it.

        Shortcut hints are carried in the text after a tab (ADR-02: keys route through
        ``route_key``, never through QAction shortcuts).
        """
        act = self._w._actions.get(cmd_id)
        if act is None and cmd_id not in COMMAND_BY_ID:
            return None
        if act is not None and label is None:
            menu.addAction(act)
            return act
        if act is not None:
            hint = act.text().partition("\t")[2]
        else:
            spec = COMMAND_BY_ID[cmd_id]
            hint = spec.shortcut or ""
        text = label or COMMAND_BY_ID[cmd_id].label
        proxy = QAction(f"{text}\t{hint}" if hint else text, menu)
        proxy.setEnabled(act.isEnabled() if act is not None else True)
        proxy.triggered.connect(lambda _c=False, cid=cmd_id: self._w.execute_command(cid))
        menu.addAction(proxy)
        return proxy

    def _local(self, menu: QMenu, label: str, fn: Callable[[], object], *, enabled: bool = True) -> QAction:
        act = QAction(label, menu)
        act.setEnabled(enabled)
        act.triggered.connect(lambda _c=False: fn())
        menu.addAction(act)
        return act

    def _optional_command(self, menu: QMenu, cmd_id: str, label: str) -> Optional[QAction]:
        if cmd_id not in COMMAND_BY_ID:
            return None
        return self._shared(menu, cmd_id, label)

    def _abs_path(self, rel: str) -> str:
        root = self._w.controller.projects.root
        if root is None:
            return rel
        return str((Path(root) / rel).resolve()) if not Path(rel).is_absolute() else rel

    # ------------------------------------------------------------------ editor

    def editor_menu(self, _pos: QPoint) -> QMenu:
        w = self._w
        ed = w.workbench.editor
        menu = QMenu(ed)
        has_sel = ed.textCursor().hasSelection()
        writable = not ed.isReadOnly()
        self._local(menu, "Cut\tCtrl+X", ed.cut, enabled=has_sel and writable)
        self._local(menu, "Copy\tCtrl+C", ed.copy, enabled=has_sel)
        self._local(menu, "Paste\tCtrl+V", ed.paste, enabled=writable and ed.canPaste())
        self._local(menu, "Select All\tCtrl+A", ed.selectAll, enabled=bool(ed.toPlainText()))
        menu.addSeparator()
        self._shared(menu, "edit.toggle_comment")
        goto = self._shared(menu, "edit.goto_line")
        # The menu belongs to the editor, so Go to Line works even if focus was elsewhere.
        goto.setEnabled(bool(w.controller.tabs.active))
        self._shared(menu, "edit.suggest", "Accept Suggestion")
        if bool(w.controller.settings.get("lsp.enabled")):
            self._shared(menu, "edit.lsp_complete")
        menu.addSeparator()
        self._optional_command(menu, CUE_ADD_HERE, "Add Cue Here")
        self._local(menu, "Save Checkpoint…", w.workbench._prompt_save_checkpoint,
                    enabled=w.controller.projects.root is not None and bool(w.controller.tabs.active)
                    and writable and not bool(getattr(w.controller.projects, "read_only", False)))
        return menu

    # ------------------------------------------------------------------ tab bar

    def tab_menu(self, pos: QPoint) -> Optional[QMenu]:
        wb = self._w.workbench
        idx = wb.tab_bar.tabAt(pos)
        paths = list(wb._tab_paths)
        if not (0 <= idx < len(paths)):
            return None
        path = paths[idx]
        menu = QMenu(wb.tab_bar)
        self._local(menu, "Close\tCtrl+W", lambda: self._close_paths([path]))
        self._local(menu, "Close Others", lambda: self._close_paths([p for p in paths if p != path]),
                    enabled=len(paths) > 1)
        self._local(menu, "Close to the Right", lambda: self._close_paths(paths[idx + 1:]),
                    enabled=idx < len(paths) - 1)
        menu.addSeparator()
        self._local(menu, "Copy Path", lambda: _copy_text(self._abs_path(path)))
        # Linked references outside the project have no project-relative path.
        self._local(menu, "Copy Relative Path", lambda: _copy_text(Path(path).as_posix()),
                    enabled=not Path(path).is_absolute())
        if IS_WINDOWS:
            self._local(menu, "Reveal in Explorer", lambda: self._reveal(self._abs_path(path)))
        return menu

    def _close_paths(self, paths: list[str]) -> None:
        for p in paths:
            if p in self._w.controller.tabs.order:
                self._w._on_tab_close_requested(p)

    # ------------------------------------------------------------------ stage

    def stage_menu(self, _pos: QPoint) -> QMenu:
        w = self._w
        menu = QMenu(w.stage)
        self._shared(menu, "present.next", "Next")
        self._shared(menu, "present.prev", "Previous")
        self._shared(menu, "present.goto")
        self._shared(menu, "present.blank_black", "Blank")
        menu.addSeparator()
        title = self.current_slide_title()
        self._local(menu, "Copy Slide Title", lambda: _copy_text(title), enabled=bool(title))
        self._optional_command(menu, CUE_ADD_FOR_SLIDE, "Add Cue for This Slide")
        return menu

    def current_slide_title(self) -> str:
        st = self._w.controller.presentation.view_state()
        for s in st.slides:
            if s.index == st.slide_index:
                return s.title.strip()
        return ""

    # ------------------------------------------------------------------ problems

    def problems_menu(self, pos: QPoint) -> Optional[QMenu]:
        bp = self._w.bottom_panel
        index = bp.problems_tree.indexAt(pos)
        if not index.isValid():
            return None
        bp.problems_tree.setCurrentIndex(index)
        item = bp._selected_problem()
        if item is None:  # a file group row
            return None
        menu = QMenu(bp.problems_tree)
        self._local(menu, "Go to Location", lambda: bp.location_activated.emit(item.file, max(1, item.line)),
                    enabled=bool(item.file))
        self._local(menu, "Copy Message", lambda: _copy_text(item.message))
        menu.addSeparator()
        can_intend = (
            item.category in (DiagnosticCategory.DIFFERS_FROM_REFERENCE, DiagnosticCategory.POSSIBLY_OMITTED)
            and not item.intentional
        )
        self._local(menu, "Mark Intentional", lambda: bp.intentional_problem_requested.emit(item.id),
                    enabled=can_intend)
        if item.dismissed or item.intentional:
            self._local(menu, "Restore", lambda: bp.restore_problem_requested.emit(item.id))
        else:
            self._local(menu, "Dismiss", lambda: bp.dismiss_problem_requested.emit(item.id))
        return menu

    # ------------------------------------------------------------------ home recents

    def recent_menu(self, pos: QPoint) -> Optional[QMenu]:
        hv = self._w.home_view
        item = hv.recents_list.itemAt(pos)
        if item is None:
            return None
        path = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(path, str) or not path:
            return None
        hv.recents_list.setCurrentItem(item)
        menu = QMenu(hv.recents_list)
        self._local(menu, "Open", lambda: hv.recent_opened.emit(path))
        if IS_WINDOWS:
            self._local(menu, "Reveal in Explorer", lambda: self._reveal(path), enabled=Path(path).exists())
        menu.addSeparator()
        self._local(menu, "Remove from Recent", lambda: hv.recent_removed.emit(path))
        return menu
