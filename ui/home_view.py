"""Welcome screen (spec 2.1 / 2.2): an Office-style start page.

Left: the activity rail (icons only, 48 px; after 2 s of hover it widens to ~220 px as an
overlay with labels). Right: the squircle content zone with the ReplSlide gradient holding
the greeting, the New row of designed thumbnails, and the projects list (Recent | Pinned |
Samples, search, relative dates). The template gallery and the Machine Readiness Details
page open inside the content zone with a back arrow, never as modals.

No menu bar, status bar or studio widget is visible while this page is shown (the main
window hides them).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, Optional, Sequence

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QFont, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application import readiness as rd
from contracts.view_states import EnvironmentViewState, MathToolsViewState
from core.recents import RecentEntry
from theme.icons import IconProvider
from theme.tokens import ThemeTokens
from ui import chrome
from ui.studio_art import BrandEmblemWidget
from ui.widgets.shared_chrome import (
    SquircleFrame,
    StudioPopover,
    ThumbnailCard,
    install_press_feedback,
    motion_duration,
    squircle_path,
    token_qcolor,
)


# --------------------------------------------------------------------------- helpers
def _middle_truncate(text: str, max_chars: int = 44) -> str:
    if len(text) <= max_chars:
        return text
    half = (max_chars - 3) // 2
    return f"{text[:half]}...{text[-half:]}"


def greeting_for(hour: int) -> str:
    """Time-of-day greeting for the welcome page."""
    if 5 <= hour < 12:
        return "Good morning"
    if 12 <= hour < 18:
        return "Good afternoon"
    return "Good evening"


def _parse_iso(text: str) -> Optional[datetime]:
    if not text:
        return None
    raw = text.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        try:
            dt = datetime.strptime(raw[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def relative_date(iso_text: str, now: Optional[datetime] = None) -> str:
    """Excel-style relative date: "Just now", "Yesterday at 12:02", "Wed at 06:29", "6 November"."""
    dt = _parse_iso(iso_text)
    if dt is None:
        return ""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local = dt.astimezone()
    local_now = now.astimezone()
    delta = local_now - local
    if timedelta(0) <= delta < timedelta(minutes=2):
        return "Just now"
    if timedelta(0) <= delta < timedelta(hours=1):
        return f"{int(delta.total_seconds() // 60)} minutes ago"
    hm = local.strftime("%H:%M")
    if local.date() == local_now.date():
        return f"Today at {hm}"
    if local.date() == (local_now - timedelta(days=1)).date():
        return f"Yesterday at {hm}"
    if timedelta(0) <= delta < timedelta(days=7):
        return f"{local.strftime('%a')} at {hm}"
    if local.year == local_now.year:
        return f"{local.day} {local.strftime('%B')}"
    return f"{local.day} {local.strftime('%B')} {local.year}"


# --------------------------------------------------------------------------- rail
class _RailItem(QAbstractButton):
    """One rail entry: icon fixed in the 48 px column, label fading in as the rail widens."""

    ICON = 20

    def __init__(self, key: str, icon: str, label: str, tip: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.key = key
        self.icon_name = icon
        self.setText(label)
        self.setToolTip(tip)
        self.setAccessibleName(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(40)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._progress = 0.0  # 0 = collapsed, 1 = expanded
        self._selected = False
        self._attention = False
        self._hover = False
        self._press = False
        self.icons: Optional[IconProvider] = None

    def set_progress(self, p: float) -> None:
        self._progress = max(0.0, min(1.0, p))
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

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        self._press = True
        self.update()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        self._press = False
        self.update()
        super().mouseReleaseEvent(e)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(48, 40)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colors = chrome.current_colors()
        r = QRectF(self.rect()).adjusted(6, 2, -6, -2)
        if self._selected or self._hover or self.hasFocus():
            key = "surface-active" if self._selected else "surface-hover"
            p.fillPath(squircle_path(r, 6.0), token_qcolor(key, colors))
        if self.hasFocus():
            p.setPen(QPen(token_qcolor("accent", colors), 2.0))
            p.drawPath(squircle_path(r.adjusted(1, 1, -1, -1), 6.0))
        if self._selected:
            bar = QRectF(1, self.height() / 2 - 9, 3, 18)
            p.fillPath(squircle_path(bar, 1.5), token_qcolor("accent", colors))
        # icon (press feedback: 0.92 scale)
        size = self.ICON * (0.92 if self._press else 1.0)
        cx, cy = 24.0, self.height() / 2.0
        provider = self.icons or chrome.current_icon_provider()
        role = "accent" if self._selected else ("text" if self._hover else "text-muted")
        if provider is not None:
            pm = provider.pixmap(self.icon_name, colors.get(role, colors.get("text", "")), int(round(size)), self.devicePixelRatioF())
            p.drawPixmap(QRectF(cx - size / 2, cy - size / 2, size, size).toRect(), pm)
        if self._attention:
            dot_c = token_qcolor("attention", colors)
            p.setPen(QPen(token_qcolor("chrome-bg", colors), 2.0))
            p.setBrush(dot_c)
            p.drawEllipse(QRectF(cx + 4, cy - 12, 9, 9))
        # label fades in during the last 40% of the expansion
        alpha = max(0.0, (self._progress - 0.6) / 0.4)
        if alpha > 0.0 and self.width() > 60:
            col = token_qcolor("text" if (self._hover or self._selected) else "text-muted", colors)
            col.setAlphaF(alpha)
            p.setPen(col)
            p.drawText(QRectF(48, 0, self.width() - 56, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()


class _RailAvatar(QWidget):
    """The R monogram in a circular avatar: the first rail item, like a profile picture."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedHeight(48)
        self.setAccessibleName("ReplSlide")
        self.setToolTip("ReplSlide")
        self._emblem = BrandEmblemWidget(22, self)
        self._progress = 0.0

    def set_colors(self, colors: dict[str, str]) -> None:
        self._emblem.set_colors(colors)

    def set_progress(self, p: float) -> None:
        self._progress = p
        self.update()

    def resizeEvent(self, _e) -> None:  # noqa: N802
        e = self._emblem
        e.move(24 - e.width() // 2, self.height() // 2 - e.height() // 2)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colors = chrome.current_colors()
        p.setBrush(token_qcolor("surface-elevated", colors))
        p.setPen(QPen(token_qcolor("border-strong", colors), 1.0))
        p.drawEllipse(QRectF(24 - 16, self.height() / 2 - 16, 32, 32))
        alpha = max(0.0, (self._progress - 0.6) / 0.4)
        if alpha > 0 and self.width() > 60:
            col = token_qcolor("text", colors)
            col.setAlphaF(alpha)
            f = QFont(self.font())
            f.setWeight(QFont.Weight.DemiBold)
            p.setFont(f)
            p.setPen(col)
            p.drawText(QRectF(48, 0, self.width() - 56, self.height()), Qt.AlignmentFlag.AlignVCenter, "ReplSlide")
        p.end()


class ActivityRail(QFrame):
    """Icon-only rail that widens over the content after ``hover_delay_ms`` of hover.

    The rail is NOT part of the page layout: the page reserves ``collapsed_w`` and the rail
    floats above the content, so expanding never reflows the content (spec 2.2).
    """

    item_clicked = Signal(str)
    expanded_changed = Signal(bool)

    ITEMS: tuple[tuple[str, str, str, str], ...] = (
        ("home", "home", "Home", "Home"),
        ("new", "file-plus", "New", "New project or template (Ctrl+N)"),
        ("open", "folder-open", "Open", "Open project (Ctrl+O)"),
        ("-", "", "", ""),
        ("settings", "settings", "Settings", "Settings (Ctrl+,)"),
        ("extensions", "puzzle", "Classroom extensions", "Classroom extensions"),
        ("help", "keyboard", "Shortcuts & help", "Shortcuts & help (F1)"),
        ("readiness", "shield-check", "Machine Readiness", "Machine Readiness"),
        ("about", "info", "About & licences", "About & licences"),
    )

    def __init__(self, parent: QWidget, *, collapsed_w: int = 48, expanded_w: int = 220, hover_delay_ms: int = 2000) -> None:
        super().__init__(parent)
        self.setObjectName("activityRail")
        self.setAccessibleName("Activity rail")
        self.collapsed_w = collapsed_w
        self.expanded_w = expanded_w
        self._progress = 0.0
        self._expanded = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 12)
        lay.setSpacing(2)
        lay.addStretch(1)  # icons sit anchored cleanly from the bottom upward
        self.avatar = _RailAvatar(self)
        lay.addWidget(self.avatar)
        lay.addSpacing(6)
        self.items: dict[str, _RailItem] = {}
        for key, icon, label, tip in self.ITEMS:
            if key == "-":
                line = QFrame(self)
                line.setObjectName("railDivider")
                line.setFixedHeight(1)
                holder = QHBoxLayout()
                holder.setContentsMargins(12, 6, 12, 6)
                holder.addWidget(line)
                lay.addLayout(holder)
                self._divider = line
                continue
            item = _RailItem(key, icon, label, tip, self)
            item.clicked.connect(lambda _c=False, k=key: self._on_item_clicked(k))
            item.installEventFilter(self)
            self.items[key] = item
            lay.addWidget(item)

        self.hover_timer = QTimer(self)
        self.hover_timer.setSingleShot(True)
        self.hover_timer.setInterval(hover_delay_ms)
        self.hover_timer.timeout.connect(lambda: self.set_expanded(True))

        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._apply_progress)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setFixedWidth(collapsed_w)

    # -- state -------------------------------------------------------------------------
    @property
    def is_expanded(self) -> bool:
        return self._expanded

    @property
    def progress(self) -> float:
        return self._progress

    def set_selected(self, key: str) -> None:
        for k, item in self.items.items():
            item.set_selected(k == key)

    def set_icons(self, icons: Optional[IconProvider]) -> None:
        for item in self.items.values():
            item.icons = icons

    def set_attention(self, key: str, on: bool, accessible: str = "") -> None:
        item = self.items.get(key)
        if item is not None:
            item.set_attention(on, accessible)

    def set_expanded(self, on: bool, *, animate: bool = True) -> None:
        if on == self._expanded and self._anim.state() != QVariantAnimation.State.Running:
            return
        self._expanded = on
        self._anim.stop()
        target = 1.0 if on else 0.0
        from ui import motion

        dur = motion.duration_for("dur-base", exiting=not on) if animate else 0
        if dur <= 0:
            self._apply_progress(target)
        else:
            self._anim.setDuration(dur)
            self._anim.setEasingCurve(motion.ease_in_out())
            self._anim.setStartValue(self._progress)
            self._anim.setEndValue(target)
            self._anim.start()
        self.expanded_changed.emit(on)

    def _apply_progress(self, value: object) -> None:
        self._progress = float(value)  # type: ignore[arg-type]
        w = int(round(self.collapsed_w + (self.expanded_w - self.collapsed_w) * self._progress))
        self.setFixedWidth(w)
        self.avatar.set_progress(self._progress)
        for item in self.items.values():
            item.set_progress(self._progress)

    def _on_item_clicked(self, key: str) -> None:
        # Clicking works at any width, at once: it never waits for the expansion.
        self.hover_timer.stop()
        if self._expanded and not self.hasFocusWithin():
            self.set_expanded(False)
        self.item_clicked.emit(key)

    def hasFocusWithin(self) -> bool:  # noqa: N802
        fw = QApplication.focusWidget()
        return fw is not None and (fw is self or self.isAncestorOf(fw))

    # -- hover / keyboard ---------------------------------------------------------------
    def enterEvent(self, event) -> None:  # noqa: N802
        if not self._expanded:
            self.hover_timer.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.hover_timer.stop()  # leaving cancels the timer immediately
        if self._expanded and not self.hasFocusWithin():
            self.set_expanded(False)
        super().leaveEvent(event)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        et = event.type()
        if et == QEvent.Type.FocusIn and getattr(event, "reason", lambda: None)() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        ):
            # Keyboard focus expands at once, with no delay.
            self.hover_timer.stop()
            self.set_expanded(True)
        elif et == QEvent.Type.FocusOut:
            QTimer.singleShot(0, self._collapse_if_focus_left)
        elif et == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            keys = list(self.items)
            if event.key() == Qt.Key.Key_Escape:
                self.set_expanded(False)
                return True
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and watched in self.items.values():
                i = keys.index(watched.key)  # type: ignore[attr-defined]
                step = 1 if event.key() == Qt.Key.Key_Down else -1
                self.items[keys[(i + step) % len(keys)]].setFocus(Qt.FocusReason.TabFocusReason)
                return True
        return super().eventFilter(watched, event)

    def _collapse_if_focus_left(self) -> None:
        if not self.hasFocusWithin() and not self.underMouse():
            self.set_expanded(False)

    def focus_first(self) -> None:
        self.items["home"].setFocus(Qt.FocusReason.TabFocusReason)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        colors = chrome.current_colors()
        p.fillRect(self.rect(), token_qcolor("chrome-bg", colors))
        if self._progress > 0.01:
            p.setPen(QPen(token_qcolor("border", colors), 1.0))
            p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
        p.end()


# --------------------------------------------------------------------------- readiness
class _ReadinessRow(QWidget):
    """Status icon + tool name + one muted line (version, or reason + fix hint)."""

    def __init__(self, title: str, parent: QWidget) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 3, 4, 3)
        lay.setSpacing(10)
        self.lbl_icon = QLabel(self)
        self.lbl_icon.setFixedSize(18, 18)
        lay.addWidget(self.lbl_icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        col.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setObjectName("fieldLabel")
        self.lbl_detail = QLabel("Checking…", self)
        self.lbl_detail.setObjectName("captionLabel")
        self.lbl_detail.setWordWrap(True)
        col.addWidget(self.lbl_title)
        col.addWidget(self.lbl_detail)
        lay.addLayout(col, 1)
        self._status = "pending"

    @property
    def status(self) -> str:
        return self._status

    def set_status(self, status: str, text: str, icons: Optional[IconProvider], colors: dict[str, str]) -> None:
        self._status = status
        self.lbl_detail.setText(text)
        self.setAccessibleName(f"{self.lbl_title.text()}: {text}")
        self.refresh_icon(icons, colors)

    def refresh_icon(self, icons: Optional[IconProvider], colors: dict[str, str]) -> None:
        icons = icons or chrome.current_icon_provider()
        colors = colors or chrome.current_colors()
        if icons is None or not colors:
            return
        name, key = {
            "ok": ("check", "success"),
            "missing": ("alert-triangle", "warning"),
            "optional": ("circle", "text-muted"),
        }.get(self._status, ("clock", "text-muted"))
        self.lbl_icon.setPixmap(icons.pixmap(name, colors.get(key, colors.get("text", "")), 18, self.devicePixelRatioF()))


class ReadinessPanel(QWidget):
    """Body of the Machine Readiness popover: Required and Optional groups, icon-only actions."""

    recheck_requested = Signal()
    preflight_requested = Signal()
    details_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("readinessPanel")
        self._icons: Optional[IconProvider] = None
        self._colors: dict[str, str] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 6)
        lay.setSpacing(4)

        hdr = QHBoxLayout()
        hdr.setSpacing(2)
        title = QLabel("Machine Readiness", self)
        title.setObjectName("sectionTitle")
        hdr.addWidget(title, 1)
        self.btn_reprobe = chrome.tool_button(self, icon="refresh", tip="Re-check installed tools")
        self.btn_reprobe.setAccessibleName("Re-check installed tools")
        self.btn_preflight = chrome.tool_button(self, icon="list-checks", tip="Preflight: two-minute check before class")
        self.btn_preflight.setAccessibleName("Run rehearsal and preflight check")
        self.btn_details = chrome.tool_button(self, icon="external-link", tip="Details: full diagnostics page")
        self.btn_details.setAccessibleName("Machine Readiness details")
        for b in (self.btn_reprobe, self.btn_preflight, self.btn_details):
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            hdr.addWidget(b)
        self.btn_reprobe.clicked.connect(self.recheck_requested.emit)
        self.btn_preflight.clicked.connect(self.preflight_requested.emit)
        self.btn_details.clicked.connect(self.details_requested.emit)
        lay.addLayout(hdr)

        self.rows: dict[str, _ReadinessRow] = {}
        for group, keys in (("Required", rd.REQUIRED_KEYS), ("Optional", rd.OPTIONAL_KEYS)):
            g = QLabel(group.upper(), self)
            g.setObjectName("crumbSection")
            lay.addSpacing(4)
            lay.addWidget(g)
            for key in keys:
                row = _ReadinessRow(rd.TITLES[key], self)
                self.rows[key] = row
                lay.addWidget(row)
        self.lbl_checked = QLabel("", self)
        self.lbl_checked.setObjectName("captionLabel")
        lay.addWidget(self.lbl_checked)
        from ui import motion

        self._spin = QVariantAnimation(self)
        self._spin.setDuration(max(1, motion.token_ms("spin")))
        self._spin.setStartValue(0)
        self._spin.setEndValue(360)
        self._spin.setLoopCount(-1)

    def set_icons(self, icons: Optional[IconProvider], colors: dict[str, str]) -> None:
        self._icons = icons
        self._colors = dict(colors)
        for row in self.rows.values():
            row.refresh_icon(icons, self._colors)

    def set_probing(self, on: bool) -> None:
        self.btn_reprobe.setEnabled(not on)
        self.btn_reprobe.setToolTip("Checking…" if on else "Re-check installed tools")

    def apply(self, rows: Sequence[rd.ReadinessRow], checked_at: str = "") -> None:
        for r in rows:
            w = self.rows.get(r.key)
            if w is None:
                continue
            text = r.detail if not r.hint else f"{r.detail} · {r.hint}"
            w.set_status(r.status, text, self._icons, self._colors)
        self.lbl_checked.setText(f"Last checked {relative_date(checked_at).lower()}" if checked_at else "")


class ReadinessDetailsPage(QWidget):
    """Full diagnostics page (spec 2.2): opens in the content zone or as a Lab tool tab."""

    back_requested = Signal()
    recheck_requested = Signal()
    copy_report_requested = Signal()
    preflight_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None, *, show_back: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName("readinessDetails")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 20, 28, 20)
        lay.setSpacing(10)
        top = QHBoxLayout()
        self.btn_back = chrome.tool_button(self, icon="arrow-left", tip="Back (Esc)")
        self.btn_back.clicked.connect(self.back_requested.emit)
        self.btn_back.setVisible(show_back)
        top.addWidget(self.btn_back)
        title = QLabel("Machine Readiness", self)
        title.setObjectName("pageTitle")
        f = QFont(self.font())
        f.setPixelSize(20)
        f.setWeight(QFont.Weight.DemiBold)
        title.setFont(f)
        top.addWidget(title, 1)
        self.btn_recheck = QPushButton("Re-check", self)
        self.btn_recheck.setObjectName("ghostButton")
        chrome.decorate(self.btn_recheck, "refresh")
        self.btn_recheck.clicked.connect(self.recheck_requested.emit)
        self.btn_preflight = QPushButton("Preflight…", self)
        self.btn_preflight.setObjectName("ghostButton")
        chrome.decorate(self.btn_preflight, "list-checks")
        self.btn_preflight.clicked.connect(self.preflight_requested.emit)
        self.btn_copy = QPushButton("Copy Diagnostic Report", self)
        self.btn_copy.setObjectName("primaryButton")
        chrome.decorate(self.btn_copy, "copy", role="on-accent")
        self.btn_copy.clicked.connect(self.copy_report_requested.emit)
        for b in (self.btn_recheck, self.btn_preflight, self.btn_copy):
            top.addWidget(b)
        lay.addLayout(top)
        self.lbl_checked = QLabel("", self)
        self.lbl_checked.setObjectName("mutedLabel")
        lay.addWidget(self.lbl_checked)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName("welcomeScroll")
        scroll.viewport().setObjectName("welcomeViewport")
        body = QWidget(scroll)
        body.setObjectName("templateGrid")
        self._grid = QGridLayout(body)
        self._grid.setHorizontalSpacing(18)
        self._grid.setVerticalSpacing(8)
        for col, stretch in ((1, 3), (2, 4), (3, 4), (4, 4)):
            self._grid.setColumnStretch(col, stretch)
        scroll.setWidget(body)
        lay.addWidget(scroll, 1)
        self._body = body

    def apply(self, rows: Sequence[rd.ReadinessRow], checked_at: str = "") -> None:
        while self._grid.count():
            it = self._grid.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        headers = ("", "Dependency", "Status / version", "Used for", "How to fix")
        for c, h in enumerate(headers):
            lbl = QLabel(h, self._body)
            lbl.setObjectName("crumbSection")
            self._grid.addWidget(lbl, 0, c)
        colors = chrome.current_colors()
        icons = chrome.current_icon_provider()
        row_i = 1
        for group, req in (("Required", True), ("Optional", False)):
            g = QLabel(group, self._body)
            g.setObjectName("sectionTitle")
            self._grid.addWidget(g, row_i, 0, 1, 5)
            row_i += 1
            for r in rows:
                if r.required != req:
                    continue
                icon_lbl = QLabel(self._body)
                name, key = {"ok": ("check", "success"), "missing": ("alert-triangle", "warning"), "optional": ("circle", "text-muted")}.get(
                    r.status, ("clock", "text-muted")
                )
                if icons is not None and colors:
                    icon_lbl.setPixmap(icons.pixmap(name, colors.get(key, ""), 16, self.devicePixelRatioF()))
                cells = (r.title, r.detail, r.used_for, r.hint or "—")
                self._grid.addWidget(icon_lbl, row_i, 0)
                for c, text in enumerate(cells, start=1):
                    lbl = QLabel(text, self._body)
                    lbl.setWordWrap(True)
                    lbl.setObjectName("fieldLabel" if c == 1 else "captionLabel")
                    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                    self._grid.addWidget(lbl, row_i, c)
                row_i += 1
        self._grid.setRowStretch(row_i, 1)
        self.lbl_checked.setText(f"Last checked {relative_date(checked_at).lower()}" if checked_at else "Checked at start-up")

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        if e.key() == Qt.Key.Key_Escape and self.btn_back.isVisible():
            self.back_requested.emit()
            return
        super().keyPressEvent(e)


# --------------------------------------------------------------------------- projects list
class _ProjectRowWidget(QWidget):
    def __init__(self, entry: RecentEntry, *, pinned: bool, sample: bool, parent: QWidget) -> None:
        super().__init__(parent)
        self._enter_progress = 1.0
        self._enter_delay_ms = 0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 12, 6)
        lay.setSpacing(12)
        icon = QLabel(self)
        icon.setFixedSize(28, 28)
        provider = chrome.current_icon_provider()
        colors = chrome.current_colors()
        if provider is not None and colors:
            icon.setPixmap(provider.pixmap("presentation" if sample else "folder-open", colors.get("accent", ""), 22, self.devicePixelRatioF()))
        lay.addWidget(icon)
        col = QVBoxLayout()
        col.setSpacing(1)
        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        name = QLabel(entry.name + ("  (missing)" if entry.missing else ""), self)
        name.setObjectName("projectRowName")
        f = QFont(self.font())
        f.setWeight(QFont.Weight.DemiBold)
        name.setFont(f)
        name_row.addWidget(name)
        if sample:
            name_row.addWidget(chrome.chip(self, "Sample", "chipAccent"))
        if pinned:
            name_row.addWidget(chrome.chip(self, "Pinned", "chip"))
        name_row.addStretch(1)
        col.addLayout(name_row)
        parent_path = entry.path.replace("/", "\\").rsplit("\\", 1)[0]
        path = QLabel(_middle_truncate(parent_path, 80), self)
        path.setObjectName("captionLabel")
        col.addWidget(path)
        lay.addLayout(col, 1)
        when = QLabel(relative_date(entry.last_opened_utc), self)
        when.setObjectName("mutedLabel")
        when.setMinimumWidth(140)
        when.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(when)

    def start_enter_stagger(self, delay_ms: int) -> None:
        from ui import motion

        self._enter_delay_ms = max(0, int(delay_ms))
        dur = motion.duration_for("dur-base")
        if dur <= 0:
            self._enter_progress = 1.0
            self.update()
            return
        self._enter_progress = 0.0

        def _begin() -> None:
            try:
                motion.retarget_variant(
                    self,
                    "row_enter",
                    0.0,
                    1.0,
                    token="dur-base",
                    curve="out",
                    on_value=self._set_enter_progress,
                )
            except RuntimeError:
                return

        if self._enter_delay_ms > 0:
            QTimer.singleShot(self._enter_delay_ms, self, _begin)
        else:
            _begin()

    def _set_enter_progress(self, val: object) -> None:
        self._enter_progress = max(0.0, min(1.0, float(val)))
        dy = int(round((1.0 - self._enter_progress) * 6.0))
        lay = self.layout()
        if lay is not None:
            lay.setContentsMargins(10, 6 + dy, 12, max(0, 6 - dy))
        self.update()


# --------------------------------------------------------------------------- home view
class HomeView(QWidget):
    """Welcome screen: activity rail + squircle content zone (Home / Templates / Details)."""

    new_project_requested = Signal()
    open_project_requested = Signal()
    import_archive_requested = Signal()
    sample_project_requested = Signal()
    template_requested = Signal(str)
    recent_opened = Signal(str)
    recent_removed = Signal(str)
    reveal_requested = Signal(str)
    pin_toggled = Signal(str, bool)
    new_collapsed_changed = Signal(bool)
    reprobe_requested = Signal()
    env_details_requested = Signal()
    preflight_requested = Signal()
    copy_report_requested = Signal()
    settings_requested = Signal()
    extensions_requested = Signal()
    help_requested = Signal()
    about_requested = Signal()

    PAGE_HOME, PAGE_TEMPLATES, PAGE_DETAILS = 0, 1, 2

    def __init__(
        self,
        tokens: ThemeTokens,
        icons: Optional[IconProvider] = None,
        parent: Optional[QWidget] = None,
        *,
        templates: Optional[Sequence[object]] = None,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("homeView")
        self.setAccessibleName("Home screen")
        self._tokens = tokens
        self._icons = icons
        self._colors: dict[str, str] = {}
        self._clock = clock
        self._entries: list[RecentEntry] = []
        self._pinned: set[str] = set()
        self._samples: set[str] = set()
        self._filter = "recent"
        self._env: Optional[EnvironmentViewState] = None
        self._math: Optional[MathToolsViewState] = None
        self._rows: list[rd.ReadinessRow] = rd.evaluate(None, None)
        if templates is None:
            from application.samples_and_templates import TEMPLATES

            templates = TEMPLATES
        self._templates = list(templates)

        def _size(name: str, default: int) -> int:
            try:
                return tokens.size(name)
            except Exception:  # older token files
                return default

        rail_w = _size("rail_collapsed", 48)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- rail (pushes the content zone aside when expanded)
        self.rail = ActivityRail(
            self,
            collapsed_w=rail_w,
            expanded_w=_size("rail_expanded", 220),
            hover_delay_ms=_motion(tokens, "rail-hover-delay", 2000),
        )
        self.rail.set_icons(icons)
        self.rail.set_selected("home")
        self.rail.item_clicked.connect(self._on_rail_clicked)
        root.addWidget(self.rail, 0)

        # ---- content zone (flush to right & bottom edges; meets chrome only on left rail & top)
        zone_holder = QWidget(self)
        zone_holder.setObjectName("welcomeZoneHolder")
        zh = QVBoxLayout(zone_holder)
        zh.setContentsMargins(0, 8, 0, 0)
        self.content_zone = SquircleFrame(
            zone_holder,
            radius=tokens.radius("r-xl") if _has_radius(tokens, "r-xl") else 16,
            fill_token="bg",
            border_token="border",
            corners=(True, False, False, False),
            studio_gradient=True,
        )
        self.content_zone.setObjectName("welcomeContentZone")
        zh.addWidget(self.content_zone)
        root.addWidget(zone_holder, 1)

        zl = QVBoxLayout(self.content_zone)
        zl.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget(self.content_zone)
        zl.addWidget(self.pages)
        self.pages.addWidget(self._build_home_page())
        self.pages.addWidget(self._build_templates_page())
        self.details_page = ReadinessDetailsPage(self.pages)
        self.details_page.back_requested.connect(self.show_home_page)
        self.details_page.recheck_requested.connect(self.reprobe_requested.emit)
        self.details_page.copy_report_requested.connect(self.copy_report_requested.emit)
        self.details_page.preflight_requested.connect(self.preflight_requested.emit)
        self.pages.addWidget(self.details_page)

        # ---- readiness popover (anchored to the rail icon; double-click outside closes)
        self.readiness_panel = ReadinessPanel()
        self.readiness_popover = StudioPopover(
            self,
            anchor=self.rail.items["readiness"],
            close_on_double_outside_click=True,
            min_width=360,
            max_width=420,
        )
        self.readiness_popover.add_custom_widget(self.readiness_panel)
        self.readiness_panel.recheck_requested.connect(self.reprobe_requested.emit)
        self.readiness_panel.preflight_requested.connect(self.preflight_requested.emit)
        self.readiness_panel.details_requested.connect(self._open_details_from_popover)
        self.readiness_popover.hide()

        # Compatibility names used across the app and its tests.
        self._env_rows = self.readiness_panel.rows
        self.btn_preflight = self.readiness_panel.btn_preflight
        self.btn_reprobe = self.readiness_panel.btn_reprobe
        self.btn_env_details = self.readiness_panel.btn_details
        self.btn_settings = self.rail.items["settings"]
        self.btn_extensions = self.rail.items["extensions"]
        self.btn_help = self.rail.items["help"]
        self.btn_about = self.rail.items["about"]
        self.btn_readiness = self.rail.items["readiness"]
        self.btn_open = self.rail.items["open"]
        self.lbl_ppt = self._env_rows["ppt"].lbl_detail
        self.lbl_py = self._env_rows["py"].lbl_detail
        self.lbl_cc = self._env_rows["cc"].lbl_detail
        self.lbl_lo = self._env_rows["lo"].lbl_detail

        self._refresh_greeting()
        self._apply_rows()
        self._rebuild_project_list()

    # ------------------------------------------------------------------ build: home page
    def _build_home_page(self) -> QWidget:
        page = QScrollArea(self)
        page.setObjectName("welcomeScroll")
        page.setWidgetResizable(True)
        page.setFrameShape(QFrame.Shape.NoFrame)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page.viewport().setObjectName("welcomeViewport")
        body = QWidget(page)
        body.setObjectName("welcomeBody")
        body.setAutoFillBackground(False)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(36, 26, 36, 20)
        lay.setSpacing(14)

        # Greeting + small wordmark (the title never overlaps: one row, no fixed geometry)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.lbl_greeting = QLabel("", body)
        self.lbl_greeting.setObjectName("welcomeGreeting")
        gf = QFont(self.font())
        gf.setPixelSize(_font(self._tokens, "greeting", 24))
        gf.setWeight(QFont.Weight.DemiBold)
        self.lbl_greeting.setFont(gf)
        top.addWidget(self.lbl_greeting, 1)
        mark = QHBoxLayout()
        mark.setSpacing(6)
        self._wordmark_emblem = BrandEmblemWidget(18, body)
        wm = QLabel("ReplSlide", body)
        wm.setObjectName("mutedLabel")
        mark.addWidget(self._wordmark_emblem)
        mark.addWidget(wm)
        top.addLayout(mark)
        lay.addLayout(top)

        # New row
        new_hdr = QHBoxLayout()
        self.btn_new_toggle = QToolButton(body)
        self.btn_new_toggle.setObjectName("sectionToggle")
        self.btn_new_toggle.setText("New")
        self.btn_new_toggle.setCheckable(True)
        self.btn_new_toggle.setChecked(True)
        self.btn_new_toggle.setToolTip("Show or hide the New row")
        self.btn_new_toggle.setAccessibleName("New section")
        self.btn_new_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        chrome.bind_icon(self.btn_new_toggle, "chevron-down", size=14)
        self.btn_new_toggle.toggled.connect(self._on_new_toggled)
        new_hdr.addWidget(self.btn_new_toggle)
        new_hdr.addStretch(1)
        self.btn_more_templates = QPushButton("More templates →", body)
        self.btn_more_templates.setObjectName("linkButton")
        self.btn_more_templates.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_more_templates.clicked.connect(self.show_templates_page)
        new_hdr.addWidget(self.btn_more_templates)
        lay.addLayout(new_hdr)

        self.new_row = QWidget(body)
        self.new_row.setObjectName("newRow")
        nr = QHBoxLayout(self.new_row)
        nr.setContentsMargins(0, 0, 0, 0)
        nr.setSpacing(12)
        self.card_blank = ThumbnailCard("Blank Project", "Empty lecture folder", motif="blank", badge="Any", parent=self.new_row)
        self.card_blank.clicked.connect(self.new_project_requested.emit)
        self.card_import = ThumbnailCard("Import Project", "Open a shared .zip", motif="import", badge="ZIP", parent=self.new_row)
        self.card_import.clicked.connect(self.import_archive_requested.emit)
        self.new_cards: list[ThumbnailCard] = [self.card_blank, self.card_import]
        nr.addWidget(self.card_blank)
        nr.addWidget(self.card_import)
        featured = [t for t in self._templates if getattr(t, "featured_on_welcome", True) and getattr(t, "id", "") != "blank"][:5]
        for t in featured:
            card = ThumbnailCard(t.title, t.subtitle, motif=t.motif, badge=t.badge, parent=self.new_row)  # type: ignore[attr-defined]
            card.clicked.connect(lambda _c=False, tid=t.id: self.template_requested.emit(tid))  # type: ignore[attr-defined]
            card.setProperty("templateId", t.id)  # type: ignore[attr-defined]
            self.new_cards.append(card)
            nr.addWidget(card)
        nr.addStretch(1)
        for c in self.new_cards:
            c.installEventFilter(self)
        new_scroll = QScrollArea(body)
        new_scroll.setObjectName("newRowScroll")
        new_scroll.setWidget(self.new_row)
        new_scroll.setWidgetResizable(True)
        new_scroll.setFrameShape(QFrame.Shape.NoFrame)
        new_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        new_scroll.setFixedHeight(self.card_blank.height() + 14)
        new_scroll.viewport().setObjectName("newRowViewport")
        self.new_scroll = new_scroll
        lay.addWidget(new_scroll)

        # Projects list header: chips + search
        flt = QHBoxLayout()
        flt.setSpacing(6)
        self._chip_group = QButtonGroup(body)
        self._chip_group.setExclusive(True)
        self.chips: dict[str, QPushButton] = {}
        for key, label in (("recent", "Recent"), ("pinned", "Pinned"), ("samples", "Samples")):
            b = QPushButton(label, body)
            b.setObjectName("filterChip")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            install_press_feedback(b)
            b.clicked.connect(lambda _c=False, k=key: self.set_filter(k))
            self._chip_group.addButton(b)
            self.chips[key] = b
            flt.addWidget(b)
        self.chips["recent"].setChecked(True)
        flt.addStretch(1)
        self.search_edit = QLineEdit(body)
        self.search_edit.setObjectName("projectSearch")
        self.search_edit.setPlaceholderText("Search projects")
        self.search_edit.setAccessibleName("Search projects")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(260)
        self.search_edit.textChanged.connect(lambda _t: self._rebuild_project_list())
        flt.addWidget(self.search_edit)
        lay.addLayout(flt)

        cols = QHBoxLayout()
        cols.setContentsMargins(50, 4, 12, 0)
        h_name = QLabel("Name", body)
        h_name.setObjectName("crumbSection")
        h_date = QLabel("Date opened", body)
        h_date.setObjectName("crumbSection")
        cols.addWidget(h_name, 1)
        cols.addWidget(h_date)
        lay.addLayout(cols)

        self.recents_list = QListWidget(body)
        self.recents_list.setObjectName("projectsList")
        self.recents_list.setAccessibleName("Projects list")
        self.recents_list.setUniformItemSizes(True)
        self.recents_list.setSpacing(1)
        self.recents_list.setMinimumHeight(180)
        self.recents_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.recents_list.customContextMenuRequested.connect(self._show_project_menu)
        # itemActivated already covers double-click and Enter (connecting itemDoubleClicked
        # too opened the project twice and crashed on the second call).
        self.recents_list.itemActivated.connect(self._open_recent_item)
        self.recents_list.installEventFilter(self)
        lay.addWidget(self.recents_list, 1)

        self.empty_state = QWidget(body)
        es = QVBoxLayout(self.empty_state)
        es.setContentsMargins(0, 24, 0, 24)
        es.setSpacing(10)
        self.empty_recents_lbl = QLabel("No projects yet.", self.empty_state)
        self.empty_recents_lbl.setObjectName("mutedLabel")
        self.empty_recents_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        es.addWidget(self.empty_recents_lbl)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_first_project = QPushButton("Create your first project", self.empty_state)
        self.btn_first_project.setObjectName("primaryButton")
        chrome.decorate(self.btn_first_project, "file-plus", role="on-accent")
        self.btn_first_project.clicked.connect(self.new_project_requested.emit)
        btns.addWidget(self.btn_first_project)
        # The classic Sorting Algorithms sample lecture, kept as a real secondary action.
        self.btn_sample = QPushButton("Try the sample lecture", self.empty_state)
        self.btn_sample.setObjectName("ghostButton")
        self.btn_sample.setAccessibleName("Try Sample Project")
        chrome.decorate(self.btn_sample, "sparkles")
        self.btn_sample.clicked.connect(self.sample_project_requested.emit)
        btns.addWidget(self.btn_sample)
        btns.addStretch(1)
        es.addLayout(btns)
        lay.addWidget(self.empty_state, 1)

        # Kept for callers of the old screen: the "New Project" entry point.
        self.btn_new = self.card_blank

        page.setWidget(body)
        self._home_body = body
        return page

    # ------------------------------------------------------------------ build: templates page
    def _build_templates_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 20, 28, 20)
        lay.setSpacing(12)
        top = QHBoxLayout()
        self.btn_templates_back = chrome.tool_button(page, icon="arrow-left", tip="Back (Esc)")
        self.btn_templates_back.clicked.connect(self.show_home_page)
        top.addWidget(self.btn_templates_back)
        title = QLabel("Templates", page)
        f = QFont(self.font())
        f.setPixelSize(20)
        f.setWeight(QFont.Weight.DemiBold)
        title.setFont(f)
        top.addWidget(title, 1)
        lay.addLayout(top)
        sub = QLabel("Every template creates a real project you can edit. Pick one to open New Project with it pre-selected.", page)
        sub.setObjectName("mutedLabel")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName("welcomeScroll")
        scroll.viewport().setObjectName("welcomeViewport")
        grid_host = QWidget(scroll)
        grid_host.setObjectName("templateGrid")
        self._template_grid = QGridLayout(grid_host)
        self._template_grid.setHorizontalSpacing(14)
        self._template_grid.setVerticalSpacing(14)
        self.template_cards: list[ThumbnailCard] = []
        for i, t in enumerate(self._templates):
            card = ThumbnailCard(t.title, t.subtitle, motif=t.motif, badge=t.badge, card_width=200, parent=grid_host)  # type: ignore[attr-defined]
            tid = t.id  # type: ignore[attr-defined]
            if tid == "blank":
                card.clicked.connect(self.new_project_requested.emit)
            else:
                card.clicked.connect(lambda _c=False, x=tid: self.template_requested.emit(x))
            card.setProperty("templateId", tid)
            self.template_cards.append(card)
            self._template_grid.addWidget(card, i // 4, i % 4)
        self._template_grid.setRowStretch(len(self._templates) // 4 + 1, 1)
        self._template_grid.setColumnStretch(4, 1)
        scroll.setWidget(grid_host)
        lay.addWidget(scroll, 1)
        return page

    # ------------------------------------------------------------------ navigation
    def show_home_page(self) -> None:
        from ui import motion

        motion.animate_stack_slide(self.pages, self.PAGE_HOME, direction=-1)
        self.rail.set_selected("home")
        self.card_blank.setFocus()

    def show_templates_page(self) -> None:
        from ui import motion

        motion.animate_stack_slide(self.pages, self.PAGE_TEMPLATES, direction=1)
        self.rail.set_selected("new")
        if self.template_cards:
            self.template_cards[0].setFocus()

    def show_details_page(self) -> None:
        from ui import motion

        self.details_page.apply(self._rows, self._checked_at())
        motion.animate_stack_slide(self.pages, self.PAGE_DETAILS, direction=1)
        self.rail.set_selected("")
        self.details_page.btn_back.setFocus()

    def _on_rail_clicked(self, key: str) -> None:
        if key == "home":
            self.show_home_page()
        elif key == "new":
            self.show_templates_page()
        elif key == "open":
            self.open_project_requested.emit()
        elif key == "settings":
            self.settings_requested.emit()
        elif key == "extensions":
            self.extensions_requested.emit()
        elif key == "help":
            self.help_requested.emit()
        elif key == "about":
            self.about_requested.emit()
        elif key == "readiness":
            self.toggle_readiness_popover()

    def toggle_readiness_popover(self) -> None:
        if self.readiness_popover.isVisible():
            self.readiness_popover.close_popover(restore_focus=True)
            return
        self.readiness_panel.set_icons(self._icons, self._colors)
        self.readiness_panel.apply(self._rows, self._checked_at())
        self.readiness_popover.popup_beside(self.rail.items["readiness"], side="right")
        self.readiness_panel.btn_reprobe.setFocus()

    def _open_details_from_popover(self) -> None:
        self.readiness_popover.close_popover(restore_focus=False)
        self.env_details_requested.emit()

    # ------------------------------------------------------------------ data
    def set_colors(self, colors: dict[str, str]) -> None:
        self._colors = dict(colors)
        self._wordmark_emblem.set_colors(self._colors)
        self.rail.avatar.set_colors(self._colors)
        self.readiness_panel.set_icons(self._icons, self._colors)
        self.content_zone.update()
        self.rail.update()
        self._rebuild_project_list()

    def set_new_collapsed(self, collapsed: bool) -> None:
        self.btn_new_toggle.blockSignals(True)
        self.btn_new_toggle.setChecked(not collapsed)
        self.btn_new_toggle.blockSignals(False)
        self._apply_new_collapsed(collapsed)

    def _on_new_toggled(self, expanded: bool) -> None:
        self._apply_new_collapsed(not expanded)
        self.new_collapsed_changed.emit(not expanded)

    def _apply_new_collapsed(self, collapsed: bool) -> None:
        self.new_scroll.setVisible(not collapsed)
        chrome.set_icon_name(self.btn_new_toggle, "chevron-right" if collapsed else "chevron-down")

    def set_pinned(self, paths: Sequence[str]) -> None:
        self._pinned = {str(p) for p in paths}
        self._rebuild_project_list()

    def set_sample_paths(self, paths: Sequence[str]) -> None:
        self._samples = {str(p) for p in paths}
        self._rebuild_project_list()

    def set_recents(self, entries: Sequence[RecentEntry]) -> None:
        self._entries = list(entries)
        self._rebuild_project_list()

    def set_filter(self, key: str) -> None:
        self._filter = key if key in self.chips else "recent"
        self.chips[self._filter].setChecked(True)
        self._rebuild_project_list()

    def visible_project_paths(self) -> list[str]:
        out = []
        for i in range(self.recents_list.count()):
            out.append(str(self.recents_list.item(i).data(Qt.ItemDataRole.UserRole)))
        return out

    def _rebuild_project_list(self) -> None:
        query = self.search_edit.text().strip().casefold() if hasattr(self, "search_edit") else ""
        entries = list(self._entries)
        if self._filter == "pinned":
            entries = [e for e in entries if e.path in self._pinned]
        elif self._filter == "samples":
            entries = [e for e in entries if e.path in self._samples]
        else:
            # Pinned projects lead the Recent list, as in Office.
            entries.sort(key=lambda e: 0 if e.path in self._pinned else 1)
        if query:
            entries = [e for e in entries if query in e.name.casefold() or query in e.path.casefold()]
        sig = (
            self._filter,
            query,
            self._colors.get("accent", ""),
            tuple(
                (
                    e.path,
                    e.name,
                    bool(e.missing),
                    relative_date(e.last_opened_utc),
                    e.path in self._pinned,
                    e.path in self._samples,
                )
                for e in entries
            ),
        )
        if sig == getattr(self, "_last_list_sig", None):
            return
        self._last_list_sig = sig
        for i in range(self.recents_list.count()):
            w = self.recents_list.itemWidget(self.recents_list.item(i))
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        from ui import motion

        self.recents_list.clear()
        stagger_now = bool(entries) and not getattr(self, "_welcome_stagger_done", False)
        step = motion.token_ms("stagger-step")
        cap = motion.token_ms("stagger-cap")
        delays: list[int] = []
        for idx, entry in enumerate(entries):
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, entry.path)
            item.setToolTip(entry.path)
            item.setSizeHint(QSize(100, 52))
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{entry.name}, {relative_date(entry.last_opened_utc)}")
            self.recents_list.addItem(item)
            row_w = _ProjectRowWidget(entry, pinned=entry.path in self._pinned, sample=entry.path in self._samples, parent=self.recents_list)
            self.recents_list.setItemWidget(item, row_w)
            if stagger_now:
                d = min(cap, idx * step)
                delays.append(d)
                row_w.start_enter_stagger(d)
        self._last_stagger_delays = delays
        if stagger_now:
            self._welcome_stagger_done = True
        has_items = self.recents_list.count() > 0
        self.recents_list.setVisible(has_items)
        self.empty_state.setVisible(not has_items)
        if not self._entries:
            self.empty_recents_lbl.setText("No projects yet. Start a lecture, or open one of the samples.")
        elif query:
            self.empty_recents_lbl.setText(f"No projects match “{self.search_edit.text().strip()}”.")
        elif self._filter == "pinned":
            self.empty_recents_lbl.setText("Nothing pinned yet. Right-click a project and choose Pin.")
        elif self._filter == "samples":
            self.empty_recents_lbl.setText("No sample projects. Help › Restore sample projects brings them back.")
        else:
            self.empty_recents_lbl.setText("No projects yet.")
        self.btn_first_project.setVisible(not self._entries)

    def _refresh_greeting(self) -> None:
        self.lbl_greeting.setText(greeting_for(self._clock().hour))

    def last_stagger_delays_ms(self) -> list[int]:
        return list(getattr(self, "_last_stagger_delays", ()))

    def _stagger_new_cards_once(self) -> None:
        if getattr(self, "_new_cards_staggered", False):
            return
        self._new_cards_staggered = True
        from ui import motion

        if motion.duration_for("dur-base") <= 0:
            return
        step = motion.token_ms("stagger-step")
        cap = motion.token_ms("stagger-cap")
        for idx, card in enumerate(getattr(self, "new_cards", ())):
            delay = min(cap, idx * step)
            card._hover_lift = 6.0
            card.update()

            def _go(c=card) -> None:
                try:
                    motion.retarget_variant(
                        c,
                        "card_enter",
                        6.0,
                        0.0,
                        token="dur-base",
                        curve="out",
                        on_value=c._on_hover_lift,
                    )
                except RuntimeError:
                    return

            if delay > 0:
                QTimer.singleShot(delay, card, _go)
            else:
                _go()

    def showEvent(self, e) -> None:  # noqa: N802
        self._refresh_greeting()
        super().showEvent(e)
        self._stagger_new_cards_once()

    # ------------------------------------------------------------------ readiness
    def set_environment(self, env: EnvironmentViewState) -> None:
        self._env = env
        self._apply_rows()

    def set_math_tools(self, state: MathToolsViewState) -> None:
        """P3-31: R, LaTeX and the Python maths stack (probed in the background)."""
        self._math = state
        self.readiness_panel.set_probing(bool(state.probing))
        self._apply_rows()

    def _checked_at(self) -> str:
        return self._math.checked_at if self._math is not None else ""

    def _apply_rows(self) -> None:
        self._rows = rd.evaluate(self._env, self._math)
        self.readiness_panel.apply(self._rows, self._checked_at())
        attention = rd.needs_attention(self._rows)
        self.rail.set_attention("readiness", attention, "Machine Readiness: needs attention" if attention else "Machine Readiness")
        if self.pages.currentIndex() == self.PAGE_DETAILS:
            self.details_page.apply(self._rows, self._checked_at())

    @property
    def readiness_rows(self) -> list[rd.ReadinessRow]:
        return list(self._rows)

    @property
    def needs_attention(self) -> bool:
        return rd.needs_attention(self._rows)

    # ------------------------------------------------------------------ projects actions
    def _open_recent_item(self, item: Optional[QListWidgetItem]) -> None:
        # The list is rebuilt once a project opens, so a late signal can carry no item.
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(path, str) and path:
            self.recent_opened.emit(path)

    def _remove_selected_recent(self) -> None:
        item = self.recents_list.currentItem()
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(path, str) and path:
            self.recent_removed.emit(path)

    def project_menu_actions(self, path: str) -> list[tuple[str, Callable[[], None]]]:
        pinned = path in self._pinned
        return [
            ("Open", lambda: self.recent_opened.emit(path)),
            ("Reveal in Explorer", lambda: self.reveal_requested.emit(path)),
            ("Copy path", lambda: QApplication.clipboard().setText(path)),
            ("Unpin" if pinned else "Pin", lambda: self.pin_toggled.emit(path, not pinned)),
            ("Remove from list", lambda: self.recent_removed.emit(path)),
        ]

    def _show_project_menu(self, pos: QPoint) -> None:
        item = self.recents_list.itemAt(pos)
        if item is None:
            return
        path = str(item.data(Qt.ItemDataRole.UserRole) or "")
        menu = QMenu(self.recents_list)
        for i, (label, fn) in enumerate(self.project_menu_actions(path)):
            if i in (3, 4):
                menu.addSeparator()
            act = menu.addAction(label)
            act.triggered.connect(fn)
        menu.exec(self.recents_list.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ geometry & keys
    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            key = event.key()
            if watched is self.recents_list and key == Qt.Key.Key_Delete:
                self._remove_selected_recent()
                return True
            if watched in getattr(self, "new_cards", ()):
                cards = self.new_cards
                i = cards.index(watched)  # type: ignore[arg-type]
                if key in (Qt.Key.Key_Right, Qt.Key.Key_Left):
                    nxt = cards[(i + (1 if key == Qt.Key.Key_Right else -1)) % len(cards)]
                    nxt.setFocus(Qt.FocusReason.TabFocusReason)
                    self.new_scroll.ensureWidgetVisible(nxt)
                    return True
                if key == Qt.Key.Key_Down and self.recents_list.isVisible():
                    self.recents_list.setFocus()
                    if self.recents_list.currentRow() < 0:
                        self.recents_list.setCurrentRow(0)
                    return True
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                    watched.click()  # type: ignore[attr-defined]
                    return True
            if watched is self.recents_list and key == Qt.Key.Key_Up and self.recents_list.currentRow() <= 0:
                self.card_blank.setFocus(Qt.FocusReason.TabFocusReason)
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        if e.key() == Qt.Key.Key_Escape and self.pages.currentIndex() != self.PAGE_HOME:
            self.show_home_page()
            return
        super().keyPressEvent(e)


def _has_radius(tokens: ThemeTokens, name: str) -> bool:
    try:
        tokens.radius(name)
        return True
    except Exception:
        return False


def _motion(tokens: ThemeTokens, name: str, default: int) -> int:
    try:
        return tokens.motion_ms(name)
    except Exception:
        return default


def _font(tokens: ThemeTokens, name: str, default: int) -> int:
    try:
        return tokens.font_px(name)
    except Exception:
        return default
