"""What this PC has for teaching (PowerPoint, compilers, Python): the small panel and the full page."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from PySide6.QtCore import Qt, QVariantAnimation, Signal
from PySide6.QtGui import QFont, QKeyEvent
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from application import readiness as rd
from theme.icons import IconProvider
from ui import chrome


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
        title = QLabel("Machine readiness", self)
        title.setObjectName("sectionTitle")
        hdr.addWidget(title, 1)
        self.btn_reprobe = chrome.tool_button(self, icon="refresh", tip="Re-check installed tools")
        self.btn_reprobe.setAccessibleName("Re-check installed tools")
        self.btn_preflight = chrome.tool_button(self, icon="list-checks", tip="Rehearsal and check: two minutes before class")
        self.btn_preflight.setAccessibleName("Run rehearsal and preflight check")
        self.btn_details = chrome.tool_button(self, icon="external-link", tip="Details: full diagnostics page")
        self.btn_details.setAccessibleName("Machine readiness details")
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
        title = QLabel("Machine readiness", self)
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
        self.btn_preflight = QPushButton("Rehearsal and check…", self)
        self.btn_preflight.setObjectName("ghostButton")
        chrome.decorate(self.btn_preflight, "list-checks")
        self.btn_preflight.clicked.connect(self.preflight_requested.emit)
        self.btn_copy = QPushButton("Copy the problem report", self)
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
