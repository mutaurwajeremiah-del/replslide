"""Lab editor tab strip (spec 2.6): VS Code-style tabs.

* Tabs are pills: grey when open, muted text when not (QSS).
* The close × shows on hover or on the active tab; a dirty dot takes its place when the file
  has unsaved changes (and turns back into × under the pointer, as in VS Code).
* Long names truncate in the middle; the full path is the tooltip.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QTabBar, QWidget

from ui import chrome


class TabCloseButton(QAbstractButton):
    """× that becomes a dot while the tab is dirty and not hovered."""

    def __init__(self, bar: "LabTabBar") -> None:
        super().__init__(bar)
        self._bar = bar
        self.dirty = False
        self.setFixedSize(16, 16)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Close tab")
        self.setToolTip("Close (Ctrl+W)")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.clicked.connect(self._on_clicked)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(16, 16)

    def _on_clicked(self) -> None:
        idx = self._bar.index_of_button(self)
        if idx >= 0:
            self._bar.tabCloseRequested.emit(idx)

    def paintEvent(self, _event) -> None:  # noqa: N802
        colors = chrome.current_colors()
        grey = QColor(Qt.GlobalColor.gray)

        def col(key: str) -> QColor:
            return QColor(colors[key]) if key in colors else grey

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        hovered = self.underMouse()
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col("surface-hover"))
            p.drawRoundedRect(r, 4, 4)
        if self.dirty and not hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col("text"))
            p.drawEllipse(r.center(), 3.5, 3.5)
        else:
            pen = QPen(col("text" if hovered else "text-muted"), 1.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            c = r.center()
            d = 3.5
            p.drawLine(c + QPoint(-d, -d).toPointF(), c + QPoint(d, d).toPointF())
            p.drawLine(c + QPoint(-d, d).toPointF(), c + QPoint(d, -d).toPointF())
        p.end()


LONGEST_TAB_W = 240  # a longer name is shortened in the middle; the full one is on hover


class LabTabBar(QTabBar):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("labTabs")
        self.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.setMouseTracking(True)
        self._hovered = -1
        self.currentChanged.connect(lambda _i: self.refresh_close_buttons())

    def tabSizeHint(self, index: int) -> QSize:  # noqa: N802
        """Qt leaves out the gap around the close button, which cut every name ("m...c")."""
        hint = super().tabSizeHint(index)
        needed = self.fontMetrics().horizontalAdvance(self.tabText(index)) + 36  # padding, and the gaps Qt adds
        button = self.close_button(index)
        if button is not None and not button.isHidden():
            needed += 16  # the ×
        return QSize(min(LONGEST_TAB_W, needed), hint.height())

    def minimumTabSizeHint(self, index: int) -> QSize:  # noqa: N802
        """Never squeezed to "m...c": when they do not all fit, the strip scrolls instead."""
        return self.tabSizeHint(index)

    # -- close / dirty buttons -----------------------------------------------------------------

    def tabInserted(self, index: int) -> None:  # noqa: N802
        super().tabInserted(index)
        btn = TabCloseButton(self)
        self.setTabButton(index, QTabBar.ButtonPosition.RightSide, btn)
        self.refresh_close_buttons()

    def tabRemoved(self, index: int) -> None:  # noqa: N802
        super().tabRemoved(index)
        self.refresh_close_buttons()

    def close_button(self, index: int) -> Optional[TabCloseButton]:
        b = self.tabButton(index, QTabBar.ButtonPosition.RightSide)
        return b if isinstance(b, TabCloseButton) else None

    def index_of_button(self, button: QWidget) -> int:
        for i in range(self.count()):
            if self.tabButton(i, QTabBar.ButtonPosition.RightSide) is button:
                return i
        return -1

    def set_tab_dirty(self, index: int, dirty: bool) -> None:
        b = self.close_button(index)
        if b is not None and b.dirty != dirty:
            b.dirty = dirty
            b.setToolTip("Unsaved changes · Close (Ctrl+W)" if dirty else "Close (Ctrl+W)")
            b.update()
        self.refresh_close_buttons()

    def is_tab_dirty(self, index: int) -> bool:
        b = self.close_button(index)
        return bool(b and b.dirty)

    def refresh_close_buttons(self) -> None:
        cur = self.currentIndex()
        for i in range(self.count()):
            b = self.close_button(i)
            if b is None:
                continue
            show = i == cur or b.dirty
            if b.isHidden() == show:
                b.setVisible(show)
                b.setFixedWidth(16 if show else 0)  # Qt keeps room for a hidden button too
                self.updateGeometry()
                self.setIconSize(self.iconSize())  # a QTabBar lays its tabs out again only when told

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        idx = self.tabAt(event.position().toPoint())
        if idx != self._hovered:
            self._hovered = idx
            self.refresh_close_buttons()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        if self._hovered != -1:
            self._hovered = -1
            self.refresh_close_buttons()
        super().leaveEvent(event)
