"""The file list beside the code (2.9.0): when it shows, and how wide it is.

What the teacher chose is remembered. Hiding it to make room for narrow code, or for Code
Focus, is not a choice: it comes back by itself.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QTimer

if TYPE_CHECKING:  # pragma: no cover
    from ui.main_window import MainWindow

CHOICE = "appearance.file_list"  # auto: open for a lesson with several source files
WIDTH = "appearance.file_list_width"
MIN_CODE_W = 330  # about 30 letters of code and the line numbers
TOOL_W = {"lens": 600, "complexity": 600}  # wider pages: the file list steps aside for these


class FileList(QObject):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self._w = window
        wb = window.workbench
        self.bar, self.split, self.button = wb.explorer_sidebar, wb.body_splitter, wb.btn_files
        self._no_room = False  # hidden for now, the code needs the width
        self._insisted = False  # opened by hand although it is narrow: leave it open
        self._focus = False
        self._default_open = False
        self._applying = False
        self.bar.default_open_requested.connect(self._on_default_open)
        self.bar.close_requested.connect(lambda: self.set_open(False))
        self.button.clicked.connect(lambda: self.set_open(not self.bar.isVisible()))
        self._save = QTimer(self)
        self._save.setSingleShot(True)
        self._save.setInterval(300)
        self._save.timeout.connect(self.save)
        self.split.splitterMoved.connect(self._on_dragged)
        self.split.installEventFilter(self)
        wb.tool_shown.connect(lambda _key: QTimer.singleShot(0, self, self._on_resized))
        self._choice = str(window.controller.settings.get(CHOICE) or "auto")
        self._width = int(window.controller.settings.get(WIDTH) or 230)

    @property
    def wanted(self) -> bool:
        return self._default_open if self._choice == "auto" else self._choice == "open"

    def set_open(self, on: bool) -> None:
        """The teacher opened or closed it: remembered from now on."""
        self._insisted = bool(on)
        QTimer.singleShot(0, self, self._on_resized)  # with room for both it is an ordinary opening
        self._no_room = False
        self._choice = "open" if on else "closed"
        self._save.start()
        if on and not self.bar.isVisible():
            self.bar.set_files(self._w._project_rel_files(), self._w.controller.tabs.active or "")
        self.sync()

    def set_code_focus(self, on: bool) -> None:
        self._focus = bool(on)
        self.sync()

    def sync(self) -> None:
        """Show or hide it, and lay both sides out now, so it never lies over the code."""
        show = self.wanted and not self._focus and not self._no_room
        self._applying = True
        try:
            changed = self.bar.isHidden() == show
            self.bar.setVisible(show)
            total = sum(self.split.sizes()) or self.split.width()
            if show and total > 0 and (changed or self.bar.width() < self.bar.minimumWidth()):
                w = max(self.bar.minimumWidth(), min(self._width, total - MIN_CODE_W))
                self.split.setSizes([w, max(1, total - w)])
            self.split.refresh()
        finally:
            self._applying = False
        self.button.setChecked(show)

    def _on_default_open(self) -> None:
        self._default_open = True
        self.sync()

    def _on_dragged(self, _pos: int, _index: int) -> None:
        if self.bar.isVisible() and not self._applying:
            self._width = self.bar.width()
            self._save.start()

    def save(self) -> None:
        """A moment after the change (writing the file takes longer than the change), and when
        the window closes."""
        self._save.stop()
        settings = self._w.controller.settings
        for key, value in ((CHOICE, self._choice), (WIDTH, max(180, min(700, self._width)))):
            if settings.get(key) != value:
                settings.set(key, value)

    def on_settings_changed(self) -> None:
        """Changed in the Settings window."""
        settings = self._w.controller.settings
        choice, width = str(settings.get(CHOICE) or "auto"), int(settings.get(WIDTH) or 230)
        if self._save.isActive() or (choice, width) == (self._choice, self._width):
            return
        self._choice, self._width = choice, width
        self.sync()
        if self.bar.isVisible():
            self.split.setSizes([self._width, max(1, sum(self.split.sizes()) - self._width)])

    def _room(self) -> bool:
        needs = TOOL_W.get(self._w.workbench.active_tool or "", MIN_CODE_W)
        return self.split.width() - self.bar.minimumWidth() >= needs

    def _on_resized(self) -> None:
        if not self.wanted or self._focus or self._applying:
            return
        room = self._room()
        if room:
            self._insisted = False
        no_room = not room and not self._insisted
        if no_room != self._no_room:
            self._no_room = no_room
            self.sync()
        elif self.bar.isVisible():
            # The list keeps its width while the code still has room, and gives way after that.
            total = sum(self.split.sizes())
            w = max(self.bar.minimumWidth(), min(self._width, total - MIN_CODE_W))
            if w != self.bar.width():
                self.split.setSizes([w, max(1, total - w)])

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.split and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self, self._on_resized)
        return False
