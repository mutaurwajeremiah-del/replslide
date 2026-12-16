"""Toast stack + bell Notification Centre with DND while presenting (Slice I, spec 2.18)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.shared_chrome import StudioPopover


@dataclass(frozen=True)
class NotificationItem:
    timestamp: str
    message: str
    suppressed: bool = False


class NotificationCentrePopover(StudioPopover):
    """Notification Centre history popover opened from the status-bar bell."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(340, 260)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel("Notifications", self)
        title.setObjectName("crumbSection")
        self.btn_clear = QPushButton("Clear All", self)
        self.btn_clear.setObjectName("ghostButton")
        hdr.addWidget(title, 1)
        hdr.addWidget(self.btn_clear)
        lay.addLayout(hdr)

        self.list_items = QListWidget(self)
        self.list_items.setAccessibleName("Notification history")
        self.list_items.setWordWrap(True)
        lay.addWidget(self.list_items, 1)

    def set_items(self, items: list[NotificationItem]) -> None:
        self.list_items.clear()
        if not items:
            self.list_items.addItem(QListWidgetItem("No notifications yet."))
            return
        for it in reversed(items[-50:]):
            suffix = " (silenced while presenting)" if it.suppressed else ""
            self.list_items.addItem(QListWidgetItem(f"[{it.timestamp}] {it.message}{suffix}"))


class NotificationManager:
    """Manages toast display, safe bottom-right offset above inputs, DND while presenting, and bell history."""

    def __init__(
        self,
        window: QWidget,
        toast_banner,
        *,
        is_presenting: Callable[[], bool] = lambda: False,
        dnd_enabled: Callable[[], bool] = lambda: True,
        on_history_changed: Optional[Callable[[int], None]] = None,
    ) -> None:
        self._w = window
        self.toast = toast_banner
        self._is_presenting = is_presenting
        self._dnd_enabled = dnd_enabled
        self._on_history_changed = on_history_changed
        self.history: list[NotificationItem] = []
        self.unread_count = 0
        self.popover = NotificationCentrePopover(window)
        self.popover.btn_clear.clicked.connect(self.clear_history)

    def show_toast(
        self,
        message: str,
        *,
        duration_ms: int = 5000,
        undo_callback: Optional[Callable[[], None]] = None,
    ) -> None:
        suppressed = bool(self._is_presenting() and self._dnd_enabled())
        self.history.append(NotificationItem(datetime.now().strftime("%H:%M"), message, suppressed=suppressed))
        if len(self.history) > 100:
            self.history = self.history[-100:]
        self.unread_count += 1
        if self._on_history_changed is not None:
            self._on_history_changed(self.unread_count)
        if suppressed:
            return
        self.toast.show_toast(message, duration_ms=duration_ms, undo_callback=undo_callback)
        self.position_toast()

    def position_toast(self) -> None:
        """Keep the toast above bottom inputs (status bar / terminal input / AI composer)."""
        if not self.toast.isVisible():
            return
        sb_h = self._w.statusBar().height() if hasattr(self._w, "statusBar") and self._w.statusBar().isVisible() else 24
        extra_clear = sb_h + 18
        bp = getattr(self._w, "bottom_panel", None)
        if bp is not None and bp.isVisible() and not getattr(bp, "is_collapsed", True):
            # Stay clear of terminal console input row when bottom panel is open
            extra_clear = max(extra_clear, bp.height() + sb_h + 10)
        x = max(12, self._w.width() - self.toast.width() - 18)
        y = max(12, self._w.height() - self.toast.height() - extra_clear)
        self.toast.move(x, y)
        self.toast.raise_()

    def open_centre(self, anchor: QWidget) -> None:
        self.unread_count = 0
        if self._on_history_changed is not None:
            self._on_history_changed(0)
        self.popover.set_items(self.history)
        self.popover.popup_beside(anchor, side="above")

    def clear_history(self) -> None:
        self.history.clear()
        self.unread_count = 0
        self.popover.set_items([])
        if self._on_history_changed is not None:
            self._on_history_changed(0)
