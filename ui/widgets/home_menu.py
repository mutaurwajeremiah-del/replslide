"""Home's side menu (v2.9.1): words beside the icons, or icons only. The teacher's choice is kept."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QFont, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QSizePolicy, QVBoxLayout, QWidget

from theme.icons import IconProvider
from ui import chrome, motion
from ui.widgets.shared_chrome import token_qcolor

SIDE = 14


class MenuItem(QAbstractButton):
    """One entry: the icon stays where it is, the words fade in as the menu widens."""

    ICON, HEIGHT = 16, 36

    def __init__(self, key: str, icon: str, label: str, tip: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.key = key
        self.icon_name = icon
        self.icons: Optional[IconProvider] = None
        self.setText(label)
        self.setToolTip(tip)
        self.setAccessibleName(label or tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._words = 1.0
        self._selected = False
        self._attention = False

    def set_progress(self, p: float) -> None:
        self._words = max(0.0, min(1.0, p))
        self.update()

    def set_selected(self, on: bool) -> None:
        self._selected = on
        self.update()

    @property
    def selected(self) -> bool:
        return self._selected

    def set_attention(self, on: bool, accessible: str = "") -> None:
        self._attention = on
        self.setAccessibleName(accessible or self.text())
        self.update()

    @property
    def attention(self) -> bool:
        return self._attention

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(44, self.HEIGHT)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colors = chrome.current_colors()
        hover = self.underMouse()
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        if self._selected or hover:
            p.setBrush(token_qcolor("accent-subtle" if self._selected else "surface-hover", colors))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(token_qcolor("accent", colors), 2.0))
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), r.height() / 2 - 1, r.height() / 2 - 1)
        role = "text" if self._selected or hover else "text-muted"
        size = self.ICON * (0.92 if self.isDown() else 1.0)
        cx, cy = SIDE + self.ICON / 2, self.height() / 2
        provider = self.icons or chrome.current_icon_provider()
        if provider is not None:
            pm = provider.pixmap(self.icon_name, colors.get(role, colors.get("text", "")), round(size), self.devicePixelRatioF())
            p.drawPixmap(QRectF(cx - size / 2, cy - size / 2, size, size).toRect(), pm)
        if self._attention:
            p.setPen(QPen(token_qcolor("chrome-bg", colors), 2.0))
            p.setBrush(token_qcolor("attention", colors))
            p.drawEllipse(QRectF(cx + 3, cy - 12, 9, 9))
        shown = max(0.0, (self._words - 0.5) / 0.5)
        if shown > 0.0 and self.text():
            col = token_qcolor(role, colors)
            col.setAlphaF(shown)
            font = QFont(self.font())
            font.setPixelSize(13)
            font.setWeight(QFont.Weight.Medium)
            p.setFont(font)
            p.setPen(col)
            p.drawText(QRectF(41, 0, self.width() - 45, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())
        p.end()


class HomeMenu(QFrame):
    """The items, and the button above them that opens and closes the menu."""

    item_clicked = Signal(str)
    expanded_changed = Signal(bool)  # the teacher's own click only
    settled = Signal()  # at the end of each move

    ITEMS: tuple[tuple[str, str, str, str], ...] = (
        ("home", "home", "Home", "Home"),
        ("new", "file-plus", "New lesson", "New lesson (Ctrl+N)"),
        ("open", "folder-open", "Open or import", "Open or import a lesson (Ctrl+O)"),
        ("courses", "book-open", "Courses", "Courses: lessons in order"),
        ("-", "", "", ""),
        ("readiness", "shield-check", "Check this PC", "Check this PC: something is missing"),
        ("settings", "settings", "Settings", "Settings (Ctrl+,)"),
        ("extensions", "puzzle", "Extensions", "Classroom extensions"),
        ("shortcuts", "keyboard", "Shortcuts", "Keyboard shortcuts"),
        ("help", "help-circle", "Help", "Help (F1)"),
    )

    def __init__(self, parent: QWidget, *, collapsed_w: int = 72, expanded_w: int = 200) -> None:
        super().__init__(parent)
        self.setObjectName("activityRail")
        self.setAccessibleName("Home menu")
        self.collapsed_w, self.expanded_w = collapsed_w, expanded_w
        self._progress = 1.0
        self._expanded = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(SIDE, 6, SIDE, 19)
        lay.setSpacing(3)
        self.btn_toggle = MenuItem("toggle", "panel-left", "", "Close the menu", self)
        self.btn_toggle.setFixedWidth(44)
        self.btn_toggle.installEventFilter(self)
        self.btn_toggle.clicked.connect(self._on_toggle)
        lay.addWidget(self.btn_toggle)
        lay.addSpacing(3)
        self.items: dict[str, MenuItem] = {}
        for key, icon, label, tip in self.ITEMS:
            if key == "-":
                lay.addStretch(1)
                continue
            item = MenuItem(key, icon, label, tip, self)
            item.clicked.connect(lambda _c=False, k=key: self.item_clicked.emit(k))
            item.installEventFilter(self)
            self.items[key] = item
            lay.addWidget(item)
        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._apply_progress)
        self._anim.finished.connect(self.settled)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setFixedWidth(expanded_w)

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    @property
    def moving(self) -> bool:
        return self._anim.state() == QVariantAnimation.State.Running

    def set_selected(self, key: str) -> None:
        for k, item in self.items.items():
            item.set_selected(k == key)

    def set_icons(self, icons: Optional[IconProvider]) -> None:
        for item in (self.btn_toggle, *self.items.values()):
            item.icons = icons

    def _on_toggle(self) -> None:
        self.set_expanded(not self._expanded)
        self.expanded_changed.emit(self._expanded)

    def set_expanded(self, on: bool, *, animate: bool = True) -> None:
        if on == self._expanded:
            return
        self._expanded = on
        tip = "Close the menu" if on else "Open the menu"
        self.btn_toggle.setToolTip(tip)
        self.btn_toggle.setAccessibleName(tip)
        self._anim.stop()
        ms = motion.duration_for("dur-base", exiting=not on) if animate and self.isVisible() else 0
        if ms <= 0:
            self.finish()
            return
        self._anim.setDuration(ms)
        self._anim.setEasingCurve(motion.ease_in_out())
        self._anim.setStartValue(self._progress)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def finish(self) -> None:
        """Go straight to the end of a move."""
        self._anim.stop()
        self._apply_progress(1.0 if self._expanded else 0.0)
        self.settled.emit()

    def _apply_progress(self, value: object) -> None:
        self._progress = float(value)  # type: ignore[arg-type]
        self.setFixedWidth(round(self.collapsed_w + (self.expanded_w - self.collapsed_w) * self._progress))
        for item in self.items.values():
            item.set_progress(self._progress)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            watched.update()
        elif event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            shown = [i for i in (self.btn_toggle, *self.items.values()) if i.isVisible()]
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and watched in shown:
                step = 1 if event.key() == Qt.Key.Key_Down else -1
                shown[(shown.index(watched) + step) % len(shown)].setFocus(Qt.FocusReason.TabFocusReason)
                return True
        return super().eventFilter(watched, event)
