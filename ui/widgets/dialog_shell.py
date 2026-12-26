"""The one frame for the app's own windows (v2.9.1): round, with a title, a line under it and a button row."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui import chrome

RADIUS = 22
MARGIN = 24
_EDGE = 6
_CURSORS = {
    Qt.Edge.LeftEdge: Qt.CursorShape.SizeHorCursor, Qt.Edge.RightEdge: Qt.CursorShape.SizeHorCursor,
    Qt.Edge.TopEdge: Qt.CursorShape.SizeVerCursor, Qt.Edge.BottomEdge: Qt.CursorShape.SizeVerCursor,
    Qt.Edge.LeftEdge | Qt.Edge.TopEdge: Qt.CursorShape.SizeFDiagCursor,
    Qt.Edge.RightEdge | Qt.Edge.BottomEdge: Qt.CursorShape.SizeFDiagCursor,
    Qt.Edge.RightEdge | Qt.Edge.TopEdge: Qt.CursorShape.SizeBDiagCursor,
    Qt.Edge.LeftEdge | Qt.Edge.BottomEdge: Qt.CursorShape.SizeBDiagCursor,
}


class RoundWindow(QDialog):
    """A window without Windows' frame: drag it anywhere that is empty, resize it at its edges."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setProperty("roundWindow", True)
        self.setMouseTracking(True)

    def edges_at(self, pos: QPoint) -> Qt.Edge:
        edges = Qt.Edge(0)
        if pos.x() < _EDGE:
            edges |= Qt.Edge.LeftEdge
        elif pos.x() >= self.width() - _EDGE:
            edges |= Qt.Edge.RightEdge
        if pos.y() < _EDGE:
            edges |= Qt.Edge.TopEdge
        elif pos.y() >= self.height() - _EDGE:
            edges |= Qt.Edge.BottomEdge
        return edges

    def mousePressEvent(self, event) -> None:  # noqa: N802
        handle = self.windowHandle()
        if event.button() == Qt.MouseButton.LeftButton and handle is not None:
            edges = self.edges_at(event.position().toPoint())
            if edges:
                handle.startSystemResize(edges)
            else:
                handle.startSystemMove()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        edges = self.edges_at(event.position().toPoint())
        if edges:
            self.setCursor(_CURSORS[edges])
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self.unsetCursor()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        colors = chrome.current_colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor(colors.get("border") or "gray"), 1))
        p.setBrush(QColor(colors.get("bg") or "white"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        p.end()


class DialogShell(RoundWindow):
    """Put the contents in ``body`` and the buttons in ``buttons`` (or use ``add_button``)."""

    def __init__(self, title: str, purpose: str = "", *, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN, 18, MARGIN, 14)
        root.setSpacing(16)

        head = QHBoxLayout()
        head.setSpacing(12)
        words = QVBoxLayout()
        words.setSpacing(4)
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setObjectName("shellTitle")
        self.lbl_purpose = QLabel(purpose, self)
        self.lbl_purpose.setObjectName("shellPurpose")
        self.lbl_purpose.setWordWrap(True)
        for lbl in (self.lbl_title, self.lbl_purpose):
            lbl.setTextFormat(Qt.TextFormat.PlainText)
        words.addWidget(self.lbl_title)
        words.addWidget(self.lbl_purpose)
        head.addLayout(words, 1)
        self.btn_close = QToolButton(self)
        self.btn_close.setObjectName("shellClose")
        self.btn_close.setAccessibleName("Close")
        self.btn_close.setToolTip("Close (Esc)")
        self.btn_close.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        chrome.bind_icon(self.btn_close, "x")
        self.btn_close.clicked.connect(self.reject)
        head.addWidget(self.btn_close, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        self.body = QVBoxLayout()
        self.body.setSpacing(12)
        root.addLayout(self.body, 1)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        root.addSpacing(4)
        root.addLayout(self.buttons)
        self.set_purpose(purpose)
        self._opened = False

    def showEvent(self, event) -> None:  # noqa: N802
        if not self._opened:
            self._opened = True
            if self.focusWidget() in (None, self.btn_close):
                first = self._first_stop()
                first.setFocus()
                if isinstance(first, QPushButton):  # Enter already works; the ring waits for the keyboard
                    self._ring(first, False)
                    first.installEventFilter(self)
        super().showEvent(event)

    @staticmethod
    def _ring(button: QWidget, on: bool) -> None:
        button.setProperty("quiet", not on)
        chrome.repolish((button,))

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.FocusOut) and watched.property("quiet"):
            self._ring(watched, True)
            watched.removeEventFilter(self)
        return super().eventFilter(watched, event)

    def _first_stop(self) -> QWidget:
        """Where the keyboard starts: the first field to type in or list, else the main button."""
        one = self.nextInFocusChain()
        while one is not self:
            if isinstance(one, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractItemView)) and one.isEnabled() \
                    and one.focusPolicy() & Qt.FocusPolicy.TabFocus and one.isVisibleTo(self) \
                    and not getattr(one, "isReadOnly", lambda: False)():
                return one
            one = one.nextInFocusChain()
        buttons = [b for b in (self.buttons.itemAt(i).widget() for i in range(self.buttons.count()))
                   if isinstance(b, QPushButton) and b.isEnabled() and b.isVisibleTo(self) and b.focusPolicy() & Qt.FocusPolicy.TabFocus]
        main = [b for b in buttons if b.objectName() == "primaryButton"]
        return (main or buttons or [self.btn_close if self.btn_close.focusPolicy() & Qt.FocusPolicy.TabFocus else self])[-1]

    def set_purpose(self, text: str) -> None:
        self.lbl_purpose.setText(text)
        self.lbl_purpose.setVisible(bool(text))

    def fit_height(self) -> None:
        """Exactly as tall as what is in it, at this width."""
        lay = self.layout()
        lay.activate()
        tall = lay.minimumHeightForWidth(self.width()) if lay.hasHeightForWidth() else lay.minimumSize().height()
        self.setMinimumHeight(0)
        self.resize(self.width(), tall)

    def add_button(self, text: str, kind: str = "", *, name: str = "") -> QPushButton:
        """``kind``: "primaryButton", "ghostButton", "dangerButton" or "" for a plain one."""
        button = QPushButton(text, self)
        if kind:
            button.setObjectName(kind)
        if name:
            button.setAccessibleName(name)
        button.setAutoDefault(kind == "primaryButton")
        self.buttons.addWidget(button)
        return button
