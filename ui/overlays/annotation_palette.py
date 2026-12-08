from __future__ import annotations

from dataclasses import replace
from typing import Optional

import math
import time

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QPainter
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect, QGraphicsOpacityEffect
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from contracts.enums import (
    AnnotationTool,
    SpotlightClickMode,
    SpotlightInputMode,
)
from contracts.view_states import SpotlightViewState
from domain.annotations import SpotlightConfig
from theme.icons import IconProvider
from ui import chrome


# Brush presets shown as colour dots: (palette label, overlay brush key, colour token role).
BRUSHES: tuple[tuple[str, str, str], ...] = (
    ("Red pen", "red", "error"),
    ("Yellow highlighter", "highlight", "warning"),
    ("Green pen", "green", "success"),
    ("Blue pen", "alt_blue", "accent"),
)

# Reveal gesture: keep the pointer moving inside the bar's home zone for this long.
REVEAL_DWELL_S = 2.5
REVEAL_MIN_TRAVEL_PX = 220.0
AUTO_HIDE_AFTER_S = 3.5
_WATCH_MS = 120  # one cheap QCursor.pos() sample ~8x a second, only while a session is active


class _RevealHandle(QWidget):
    """Thin pill shown where the hidden bar lives; click it (or circle the pointer there) to bring it back."""

    clicked = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedSize(88, 14)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Show annotation tools — or keep moving the pointer here for a moment")
        self.setAccessibleName("Show annotation tools")
        self._color = QColor(160, 160, 160, 150)

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawRoundedRect(QRect(14, 5, self.width() - 28, 4), 2, 2)
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class AnnotationPalette(QFrame):
    """Floating annotation bar: docks bottom-centre under its pane, auto-hides, reveals on dwell."""

    tool_selected = Signal(object)
    brush_selected = Signal(str)
    duration_selected = Signal(object)
    clear_requested = Signal()
    exit_requested = Signal()
    spotlight_toggled = Signal(bool)
    spotlight_pin_toggled = Signal()
    spotlight_config_changed = Signal(object)
    pin_requested = Signal()  # P2-14

    def __init__(
        self,
        icons: Optional[IconProvider] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("annotationPalette")
        self.setAccessibleName("Annotation and Spotlight palette")
        self._icons = icons
        self._drag_offset: Optional[QPoint] = None
        self._dragged = False
        self._updating = False
        self._config = SpotlightConfig()
        self._anchor: Optional[QWidget] = None
        self._session = False
        self._collapsed = False
        self._reduced_motion = False
        self._last_near = time.monotonic()
        self._dwell = 0.0
        self._travel = 0.0
        self._last_sample: Optional[QPoint] = None
        self._last_moved = 0.0
        self._last_tick = time.monotonic()

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 110))
        self.setGraphicsEffect(shadow)
        self._shadow = shadow
        self._anim: Optional[QPropertyAnimation] = None

        self._watch = QTimer(self)
        self._watch.setInterval(_WATCH_MS)
        self._watch.timeout.connect(self._watch_tick)
        self._handle: Optional[_RevealHandle] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 7, 10, 7)
        root.setSpacing(6)

        # Row 1: Drag grip + tools (1..4) + duration + Clear All + Exit
        row1 = QHBoxLayout()
        row1.setSpacing(4)

        grip = QLabel("⋮⋮", self)
        grip.setObjectName("mutedLabel")
        grip.setAccessibleName("Drag annotation palette")
        grip.setToolTip("Drag to reposition palette")
        grip.setCursor(Qt.CursorShape.SizeAllCursor)
        row1.addWidget(grip)

        self._tool_group = QButtonGroup(self)
        self._tool_group.setExclusive(True)

        self._brush_buttons: dict[str, QToolButton] = {}
        for index, (label, key, role) in enumerate(BRUSHES, start=1):
            btn = QToolButton(self)
            btn.setObjectName("brushDot")
            btn.setProperty("brushRole", role)
            btn.setCheckable(True)
            btn.setFixedSize(30, 30)
            btn.setToolTip(f"{label} ({index})")
            btn.setAccessibleName(label)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            if key == "highlight":
                chrome.bind_icon(btn, "highlighter", role="warning", size=18)
            else:
                chrome.bind_icon(btn, "dot", role=role, size=20)
            self._tool_group.addButton(btn)
            btn.clicked.connect(lambda _c=False, k=key: self._on_brush_clicked(k))
            self._brush_buttons[key] = btn
            row1.addWidget(btn)
        # Compatibility aliases (older call sites / tests).
        self.btn_red = self._brush_buttons["red"]
        self.btn_hl = self._brush_buttons["highlight"]
        self.btn_green = self._brush_buttons["green"]

        sep = QFrame(self)
        sep.setObjectName("paletteSeparator")
        sep.setFixedSize(1, 22)
        row1.addWidget(sep)

        self.btn_spot = self._make_tool_btn("Spot", "Spotlight focus cutout (4 / Ctrl+Shift+L)", AnnotationTool.SPOTLIGHT)
        row1.addWidget(self.btn_spot)

        # P2-14: shape tools use the current pen colour; Pin keeps the newest mark on screen.
        self.btn_box = self._make_tool_btn("Box", "Highlight Box (5)", AnnotationTool.BOX)
        row1.addWidget(self.btn_box)
        self.btn_arrow = self._make_tool_btn("Arrow", "Pointer Arrow (6)", AnnotationTool.ARROW)
        row1.addWidget(self.btn_arrow)
        self.btn_pin_mark = QToolButton(self)
        self.btn_pin_mark.setObjectName("iconButton")
        self.btn_pin_mark.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_pin_mark.setToolTip("Pin / unpin the last mark so it doesn't fade (Ctrl+Shift+P)")
        self.btn_pin_mark.setAccessibleName("Pin last mark")
        chrome.bind_icon(self.btn_pin_mark, "pin", role="muted", size=18)
        self.btn_pin_mark.clicked.connect(lambda _c=False: self.pin_requested.emit())
        row1.addWidget(self.btn_pin_mark)

        self.btn_red.setChecked(True)

        self.duration_combo = QComboBox(self)
        self.duration_combo.setAccessibleName("Annotation duration")
        self.duration_combo.setToolTip("How long strokes stay before fading out")
        self.duration_combo.addItem("2s", 2.0)
        self.duration_combo.addItem("2.5s", 2.5)
        self.duration_combo.addItem("5s", 5.0)
        self.duration_combo.addItem("Hold", None)
        self.duration_combo.setCurrentIndex(1)
        self.duration_combo.setMinimumWidth(78)
        self.duration_combo.currentIndexChanged.connect(self._on_duration_changed)
        row1.addWidget(self.duration_combo)

        self.btn_spot_opts = QToolButton(self)
        self.btn_spot_opts.setText("Options")
        self.btn_spot_opts.setToolTip("Spotlight options")
        chrome.decorate(self.btn_spot_opts, "settings")
        self.btn_spot_opts.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.btn_spot_opts.setCheckable(True)
        self.btn_spot_opts.setAccessibleName("Toggle Spotlight options")
        self.btn_spot_opts.toggled.connect(self._toggle_spot_row)
        row1.addWidget(self.btn_spot_opts)

        self.btn_clear = QPushButton("Clear", self)
        self.btn_clear.setAccessibleName("Clear all drawn marks")
        self.btn_clear.setToolTip("Clear drawn marks (Ctrl+Shift+Delete)")
        self.btn_clear.clicked.connect(self.clear_requested.emit)
        self.btn_clear.setObjectName("ghostButton")
        chrome.decorate(self.btn_clear, "eraser")
        row1.addWidget(self.btn_clear)

        self.btn_exit = QPushButton("Done", self)
        self.btn_exit.setAccessibleName("Exit annotation and Spotlight")
        self.btn_exit.setToolTip("Exit annotation and Spotlight (Esc)")
        self.btn_exit.clicked.connect(self._on_done)
        self.btn_exit.setObjectName("primaryButton")
        row1.addWidget(self.btn_exit)

        root.addLayout(row1)

        # Row 2 & 3: Compact Expandable Spotlight Options Drawer (D6.3)
        self.spot_frame = QWidget(self)
        spot_outer = QVBoxLayout(self.spot_frame)
        spot_outer.setContentsMargins(2, 2, 2, 2)
        spot_outer.setSpacing(4)

        spot_row_a = QHBoxLayout()
        spot_row_a.setSpacing(6)
        spot_row_b = QHBoxLayout()
        spot_row_b.setSpacing(6)

        self.chk_spot_on = QCheckBox("Active", self.spot_frame)
        self.chk_spot_on.setAccessibleName("Spotlight active")
        self.chk_spot_on.toggled.connect(self._on_spot_active_toggled)
        spot_row_a.addWidget(self.chk_spot_on)

        self.btn_pin = QToolButton(self.spot_frame)
        self.btn_pin.setText("Pin")
        self.btn_pin.setToolTip("Pin the Spotlight where it is (F)")
        chrome.decorate(self.btn_pin, "pin")
        self.btn_pin.setCheckable(True)
        self.btn_pin.setAccessibleName("Pin Spotlight position")
        self.btn_pin.clicked.connect(lambda _c: self.spotlight_pin_toggled.emit())
        spot_row_a.addWidget(self.btn_pin)

        for label, pct in (("S", 8), ("M", 14), ("L", 22), ("XL", 30)):
            p_btn = QToolButton(self.spot_frame)
            p_btn.setText(label)
            p_btn.setAccessibleName(f"Spotlight size {label}")
            p_btn.clicked.connect(lambda _checked=False, v=pct: self._set_radius_preset(v))
            spot_row_a.addWidget(p_btn)

        spot_row_a.addWidget(QLabel("Size:", self.spot_frame))
        self.slider_radius = QSlider(Qt.Orientation.Horizontal, self.spot_frame)
        self.slider_radius.setRange(5, 35)
        self.slider_radius.setValue(14)
        self.slider_radius.setFixedWidth(68)
        self.slider_radius.setAccessibleName("Spotlight radius percentage")
        self.slider_radius.valueChanged.connect(self._emit_spot_config)
        spot_row_a.addWidget(self.slider_radius)

        spot_row_a.addWidget(QLabel("Dim:", self.spot_frame))
        self.slider_dim = QSlider(Qt.Orientation.Horizontal, self.spot_frame)
        self.slider_dim.setRange(30, 90)
        self.slider_dim.setValue(65)
        self.slider_dim.setFixedWidth(68)
        self.slider_dim.setAccessibleName("Spotlight dim percentage")
        self.slider_dim.valueChanged.connect(self._emit_spot_config)
        spot_row_a.addWidget(self.slider_dim)
        spot_row_a.addStretch(1)

        self.chk_soft = QCheckBox("Soft edge", self.spot_frame)
        self.chk_soft.setChecked(True)
        self.chk_soft.setAccessibleName("Spotlight feathered soft edge")
        self.chk_soft.toggled.connect(self._emit_spot_config)
        spot_row_b.addWidget(self.chk_soft)

        self.chk_ring = QCheckBox("Ring", self.spot_frame)
        self.chk_ring.setAccessibleName("Spotlight halo ring")
        self.chk_ring.toggled.connect(self._emit_spot_config)
        spot_row_b.addWidget(self.chk_ring)

        self.input_mode_combo = QComboBox(self.spot_frame)
        self.input_mode_combo.setAccessibleName("Spotlight input mode")
        self.input_mode_combo.addItem("Mouse follow", SpotlightInputMode.MOUSE_FOLLOW.value)
        self.input_mode_combo.addItem("Touch & pen", SpotlightInputMode.TOUCH_PEN.value)
        self.input_mode_combo.currentIndexChanged.connect(self._emit_spot_config)
        spot_row_b.addWidget(self.input_mode_combo)

        self.click_mode_combo = QComboBox(self.spot_frame)
        self.click_mode_combo.setAccessibleName("Spotlight click mode")
        self.click_mode_combo.addItem("Pass-through", SpotlightClickMode.PASS_THROUGH.value)
        self.click_mode_combo.addItem("Capture clicks", SpotlightClickMode.CAPTURE_SPOTLIGHT.value)
        self.click_mode_combo.currentIndexChanged.connect(self._emit_spot_config)
        spot_row_b.addWidget(self.click_mode_combo)

        spot_row_b.addWidget(QLabel("Idle:", self.spot_frame))
        self.spin_idle = QSpinBox(self.spot_frame)
        self.spin_idle.setRange(0, 600)
        self.spin_idle.setValue(0)
        self.spin_idle.setSpecialValueText("Off")
        self.spin_idle.setAccessibleName("Spotlight idle auto-off seconds")
        self.spin_idle.valueChanged.connect(self._emit_spot_config)
        spot_row_b.addWidget(self.spin_idle)
        spot_row_b.addStretch(1)

        spot_outer.addLayout(spot_row_a)
        spot_outer.addLayout(spot_row_b)

        self.spot_frame.setVisible(False)
        root.addWidget(self.spot_frame)
        self.adjustSize()

    def _make_tool_btn(self, label: str, tip: str, tool: AnnotationTool) -> QToolButton:
        btn = QToolButton(self)
        btn.setText(label)
        icon, role = {
            AnnotationTool.HIGHLIGHT: ("highlighter", "warning"),
            AnnotationTool.SPOTLIGHT: ("spotlight", "muted"),
            AnnotationTool.BOX: ("square", "muted"),
            AnnotationTool.ARROW: ("arrow-up-right", "muted"),
        }.get(tool, ("pen-tool", "muted"))
        chrome.bind_icon(btn, icon, role=role, size=18)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        btn.setObjectName("iconButton")
        btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn.setToolTip(tip)
        btn.setAccessibleName(tip)
        btn.setCheckable(True)
        self._tool_group.addButton(btn)
        btn.clicked.connect(lambda _checked=False, t=tool: self._on_tool_clicked(t))
        return btn

    def _on_brush_clicked(self, key: str) -> None:
        self.brush_selected.emit(key)
        self.tool_selected.emit(AnnotationTool.HIGHLIGHT)

    def select_brush_ui(self, key: str) -> None:
        btn = self._brush_buttons.get(key)
        if btn is not None:
            btn.setChecked(True)

    # -- Docking, animation and auto-hide ---------------------------------

    def set_anchor(self, widget: Optional[QWidget]) -> None:
        """Centre the bar horizontally under ``widget`` (its pane) inside the parent window."""
        self._anchor = widget

    def set_reduced_motion(self, reduced: bool) -> None:
        self._reduced_motion = bool(reduced)

    def _home_rect(self) -> QRect:
        parent = self.parentWidget()
        size = self.sizeHint().expandedTo(self.size()) if self.isVisible() else self.sizeHint()
        if parent is None:
            return QRect(self.pos(), size)
        bottom = parent.height()
        status = getattr(parent, "statusBar", None)
        if callable(status):
            try:
                bar = status()
                if bar is not None and bar.isVisible():
                    bottom -= bar.height()
            except RuntimeError:
                pass
        cx = parent.width() / 2.0
        if self._anchor is not None and self._anchor.isVisible():
            top_left = self._anchor.mapTo(parent, QPoint(0, 0))
            cx = top_left.x() + self._anchor.width() / 2.0
        x = int(round(cx - size.width() / 2.0))
        x = max(8, min(parent.width() - size.width() - 8, x))
        y = bottom - size.height() - 14
        # Never dock over the menu bar / command bar, even before the first layout pass
        # (an unplaced child widget otherwise sits at (0, 0) on top of File/Edit/View).
        top_min = 8
        menu = getattr(parent, "menuBar", None)
        if callable(menu):
            try:
                mb = menu()
                if mb is not None and mb.isVisible():
                    top_min += mb.height()
            except RuntimeError:
                pass
        y = max(top_min, y)
        return QRect(QPoint(x, y), size)

    def place(self) -> None:
        """Move to the docked home position unless the presenter dragged the bar elsewhere."""
        self.ensurePolished()
        for child in self.findChildren(QWidget):
            child.ensurePolished()
        if self.layout() is not None:
            self.layout().activate()
        self.resize(self.sizeHint())
        if not self._dragged:
            self.move(self._home_rect().topLeft())
        self._place_handle()

    def _ensure_handle(self) -> Optional[_RevealHandle]:
        parent = self.parentWidget()
        if parent is None:
            return None
        if self._handle is None or self._handle.parentWidget() is not parent:
            self._handle = _RevealHandle(parent)
            self._handle.clicked.connect(self.reveal)
            self._handle.hide()
        return self._handle

    def _place_handle(self) -> None:
        handle = self._handle
        if handle is None:
            return
        home = self._home_rect()
        handle.move(home.center().x() - handle.width() // 2, home.bottom() - handle.height() + 4)

    def _on_done(self) -> None:
        """Done ends the whole session: settings row closed, bar hidden, owner turns modes off."""
        self.btn_spot_opts.setChecked(False)
        self.exit_requested.emit()
        self.set_session_active(False)

    def set_session_active(self, active: bool) -> None:
        """Show the bar when annotate/Spotlight starts; hide bar and handle when it ends."""
        active = bool(active)
        if active == self._session and (active == self.isVisible() or self._collapsed):
            if active:
                self.raise_()
            return
        self._session = active
        if active:
            self._collapsed = False
            self.reveal()
            self._watch.start()
        else:
            self._watch.stop()
            self._collapsed = False
            self._stop_anim()
            if self.btn_spot_opts.isChecked():
                self.btn_spot_opts.setChecked(False)  # reopen compact next time
            self.hide()
            if self._handle is not None:
                self._handle.hide()

    @property
    def session_active(self) -> bool:
        return self._session

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def _on_anim_finished(self, anim: QPropertyAnimation) -> None:
        # Clear the handle once the slide ends so resize re-docking works again.
        if self._anim is anim:
            self._anim = None

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._anim is None and not self._dragged:
            self.place()

    def _stop_anim(self) -> None:
        if self._anim is not None:
            self._anim.stop()
            self._anim = None

    def reveal(self) -> None:
        """Slide the bar up into place with a short ease-out (instant under reduced motion)."""
        self._collapsed = False
        self._last_near = time.monotonic()
        self._dwell = 0.0
        self._travel = 0.0
        if self._handle is not None:
            self._handle.hide()
        self._stop_anim()
        self.place()
        target = self.pos()
        self.show()
        self.raise_()
        if self._reduced_motion:
            return
        self.move(target + QPoint(0, 18))
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(220)
        anim.setStartValue(target + QPoint(0, 18))
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(lambda a=anim: self._on_anim_finished(a))
        anim.start()
        self._anim = anim

    def collapse(self) -> None:
        """Tuck the bar away (session stays active) and leave a slim handle in its place."""
        if not self._session or self._collapsed:
            return
        if self._popup_open():
            return
        self._collapsed = True
        self._dwell = 0.0
        self._travel = 0.0
        handle = self._ensure_handle()
        self._stop_anim()

        def _finish() -> None:
            self.hide()
            if handle is not None and self._session and self._collapsed:
                self._place_handle()
                handle.show()
                handle.raise_()

        if self._reduced_motion:
            _finish()
            return
        start = self.pos()
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(200)
        anim.setStartValue(start)
        anim.setEndValue(start + QPoint(0, self.height() + 24))
        anim.setEasingCurve(QEasingCurve.Type.InCubic)
        anim.finished.connect(_finish)
        anim.finished.connect(lambda a=anim: self._on_anim_finished(a))
        anim.start()
        self._anim = anim

    def _popup_open(self) -> bool:
        popup = QApplication.activePopupWidget()
        return popup is not None and (popup is self or self.isAncestorOf(popup) or popup.parentWidget() in (self.duration_combo, self.input_mode_combo, self.click_mode_combo))

    def _watch_tick(self) -> None:
        """Low-cost pointer sampling: auto-hide when ignored, reveal on a ~2.5 s 'stir' in the zone."""
        parent = self.parentWidget()
        if parent is None or not self._session or not parent.isVisible():
            return
        now = time.monotonic()
        dt = min(0.5, now - self._last_tick)
        self._last_tick = now
        pos = parent.mapFromGlobal(QCursor.pos())
        if not self._collapsed:
            near = self.geometry().adjusted(-36, -36, 36, 36).contains(pos)
            if near or self.spot_frame.isVisible() or self._popup_open() or self._drag_offset is not None:
                self._last_near = now
            elif now - self._last_near >= AUTO_HIDE_AFTER_S:
                self.collapse()
            return
        home = self._home_rect()
        zone = home.adjusted(-140, -90, 140, 14)
        if not zone.contains(pos) or QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            self._dwell = 0.0
            self._travel = 0.0
            self._last_sample = pos
            return
        moved = 0.0
        if self._last_sample is not None:
            moved = math.hypot(pos.x() - self._last_sample.x(), pos.y() - self._last_sample.y())
        self._last_sample = pos
        if moved >= 2.0:
            self._last_moved = now
            self._dwell += dt
            self._travel += moved
        elif now - self._last_moved > 0.9:
            self._dwell = 0.0  # resting still is not the gesture
            self._travel = 0.0
        if self._dwell >= REVEAL_DWELL_S and self._travel >= REVEAL_MIN_TRAVEL_PX:
            self.reveal()

    def resync_position(self) -> None:
        """Re-dock after a window/pane resize."""
        if self.isVisible() and self._anim is None:
            self.place()
        elif self._handle is not None and self._handle.isVisible():
            self._place_handle()

    def _on_tool_clicked(self, tool: AnnotationTool) -> None:
        if tool is AnnotationTool.SPOTLIGHT and not self.spot_frame.isVisible():
            self.btn_spot_opts.setChecked(True)
        self.tool_selected.emit(tool)

    def _toggle_spot_row(self, visible: bool) -> None:
        self.spot_frame.setVisible(visible)
        self.adjustSize()
        if self.isVisible():
            self.place()

    def _on_duration_changed(self) -> None:
        if self._updating:
            return
        self.duration_selected.emit(self.duration_combo.currentData())

    def _on_spot_active_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        self.spotlight_toggled.emit(bool(checked))

    def _set_radius_preset(self, pct: int) -> None:
        self.slider_radius.setValue(int(pct))

    def _emit_spot_config(self) -> None:
        if self._updating:
            return
        feather = 28 if self.chk_soft.isChecked() else 0
        cfg = replace(
            self._config,
            radius_pct=int(self.slider_radius.value()),
            dim_pct=int(self.slider_dim.value()),
            feather_px=feather,
            ring=self.chk_ring.isChecked(),
            input_mode=SpotlightInputMode(str(self.input_mode_combo.currentData())),
            click_mode=SpotlightClickMode(str(self.click_mode_combo.currentData())),
            idle_off_s=int(self.spin_idle.value()),
        )
        self._config = cfg
        self.spotlight_config_changed.emit(cfg)

    def sync_spotlight_state(self, state: SpotlightViewState) -> None:
        """Reflect SpotlightViewState without re-emitting change loops."""
        self._updating = True
        try:
            self.chk_spot_on.setChecked(state.active)
            self.btn_pin.setChecked(state.pinned)
            self.slider_radius.setValue(state.radius_pct)
            self.slider_dim.setValue(state.dim_pct)
            self.chk_soft.setChecked(state.feather_px > 0)
            self.chk_ring.setChecked(state.ring)
            idx_in = self.input_mode_combo.findData(state.input_mode)
            if idx_in >= 0:
                self.input_mode_combo.setCurrentIndex(idx_in)
            idx_cl = self.click_mode_combo.findData(state.click_mode)
            if idx_cl >= 0:
                self.click_mode_combo.setCurrentIndex(idx_cl)
            self.spin_idle.setValue(state.idle_off_s)
            if state.active and not self.spot_frame.isVisible():
                self.btn_spot_opts.setChecked(True)
        finally:
            self._updating = False

    def select_tool_ui(self, tool: AnnotationTool) -> None:
        if tool is AnnotationTool.SPOTLIGHT:
            self.btn_spot.setChecked(True)
        elif tool is AnnotationTool.BOX:
            self.btn_box.setChecked(True)
        elif tool is AnnotationTool.ARROW:
            self.btn_arrow.setChecked(True)
        elif tool is AnnotationTool.GREEN_CIRCLE:
            self.btn_green.setChecked(True)
        elif tool is AnnotationTool.RED_CIRCLE:
            self.btn_red.setChecked(True)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            new_pos = event.globalPosition().toPoint() - self._drag_offset
            parent = self.parentWidget()
            if parent is not None:
                max_x = max(0, parent.width() - self.width())
                max_y = max(0, parent.height() - self.height())
                new_pos.setX(max(0, min(max_x, new_pos.x())))
                new_pos.setY(max(0, min(max_y, new_pos.y())))
            self.move(new_pos)
            self._dragged = True
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        """Double-click the bar's background to snap it back to its docked spot."""
        self._dragged = False
        self.place()
        super().mouseDoubleClickEvent(event)
