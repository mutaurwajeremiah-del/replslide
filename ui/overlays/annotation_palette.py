"""Annotation and Spotlight controls for one pane, hosted in the ribbon (spec 2.4, Slice D).

v2.0 deletes the floating bottom bar and the Spotlight settings popover: this widget is now the
body of the Home ribbon's contextual "Annotation · <pane>" group, and ``spot_frame`` is the body
of the "Spotlight · <pane>" group. Nothing here floats, docks, drags or auto-hides any more.

Buttons that have a COMMAND_TABLE id call ``command_invoker(cmd_id)`` when the window sets one,
so a ribbon click runs the same handler as the keyboard shortcut (aimed at this pane). Without an
invoker (stand-alone tests) they fall back to the pane signals they always emitted.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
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
from domain.annotations import SPOTLIGHT_FEATHER_PX, SpotlightConfig
from theme.icons import IconProvider
from ui import chrome


# Brush presets shown as colour dots: (palette label, overlay brush key, colour token role).
BRUSHES: tuple[tuple[str, str, str], ...] = (
    ("Red pen", "red", "error"),
    ("Yellow highlighter", "highlight", "warning"),
    ("Green pen", "green", "success"),
    ("Blue pen", "alt_blue", "accent"),
)
# Brush key -> command id (the blue pen is a colour swatch with no command of its own).
_BRUSH_COMMANDS = {"red": "annot.tool_red", "highlight": "annot.tool_highlight", "green": "annot.tool_green"}
_TOOL_COMMANDS = {
    AnnotationTool.SPOTLIGHT: "annot.tool_spotlight",
    AnnotationTool.BOX: "annot.tool_box",
    AnnotationTool.ARROW: "annot.tool_arrow",
}
STROKE_WIDTHS: tuple[tuple[str, int], ...] = (("Thin", 3), ("Medium", 4), ("Thick", 7), ("Marker", 11))


class AnnotationPalette(QFrame):
    """Pen, shape, fade, width, pin, undo, clear, settings and Done for one pane's ink session."""

    tool_selected = Signal(object)
    brush_selected = Signal(str)
    duration_selected = Signal(object)
    clear_requested = Signal()
    exit_requested = Signal()
    spotlight_toggled = Signal(bool)
    spotlight_pin_toggled = Signal()
    spotlight_config_changed = Signal(object)
    pin_requested = Signal()  # P2-14
    width_selected = Signal(int)
    undo_requested = Signal()
    settings_requested = Signal()
    session_changed = Signal(bool)
    spot_settings_toggled = Signal(bool)

    def __init__(
        self,
        icons: Optional[IconProvider] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("annotationRibbonGroup")
        self.setAccessibleName("Annotation tools")
        self._icons = icons
        self._updating = False
        self._config = SpotlightConfig()
        self._session = False
        self.command_invoker: Optional[Callable[[str], object]] = None

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2)
        grid.setVerticalSpacing(1)

        self._tool_group = QButtonGroup(self)
        self._tool_group.setExclusive(True)

        # Pens (1, 3, 2) and the extra colour swatch, two by two.
        self._brush_buttons: dict[str, QToolButton] = {}
        keys = {"red": "1", "highlight": "3", "green": "2"}
        for index, (label, key, role) in enumerate(BRUSHES):
            btn = QToolButton(self)
            btn.setObjectName("brushDot")
            btn.setProperty("brushRole", role)
            btn.setCheckable(True)
            btn.setFixedSize(26, 26)
            btn.setToolTip(f"{label} ({keys[key]})" if key in keys else label)
            btn.setAccessibleName(label)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            if key == "highlight":
                chrome.bind_icon(btn, "highlighter", role="warning", size=16)
            else:
                chrome.bind_icon(btn, "dot", role=role, size=18)
            self._tool_group.addButton(btn)
            btn.clicked.connect(lambda _c=False, k=key: self._on_brush_clicked(k))
            self._brush_buttons[key] = btn
            grid.addWidget(btn, index % 2, index // 2)
        # Compatibility aliases (older call sites / tests).
        self.btn_red = self._brush_buttons["red"]
        self.btn_hl = self._brush_buttons["highlight"]
        self.btn_green = self._brush_buttons["green"]
        self.btn_red.setChecked(True)

        # Shapes and the Spotlight tool.
        self.btn_spot = self._make_tool_btn("Spotlight", "Spotlight focus cutout (4 / Ctrl+Shift+L)", AnnotationTool.SPOTLIGHT)
        self.btn_box = self._make_tool_btn("Box", "Highlight Box (5)", AnnotationTool.BOX)
        self.btn_arrow = self._make_tool_btn("Arrow", "Pointer Arrow (6)", AnnotationTool.ARROW)
        grid.addWidget(self.btn_box, 0, 2)
        grid.addWidget(self.btn_arrow, 1, 2)
        grid.addWidget(self.btn_spot, 0, 3)

        self.btn_pin_mark = self._small_button("Pin last", "pin", "Pin / unpin the last mark so it doesn't fade (Ctrl+Shift+P)")
        self.btn_pin_mark.setAccessibleName("Pin last mark")
        self.btn_pin_mark.clicked.connect(lambda _c=False: self._run("annot.pin_last", self.pin_requested.emit))
        grid.addWidget(self.btn_pin_mark, 1, 3)

        # Fade timer and stroke width.
        self.duration_combo = QComboBox(self)
        self.duration_combo.setObjectName("ribbonCombo")
        self.duration_combo.setAccessibleName("Annotation duration")
        self.duration_combo.setToolTip("Fade timer: how long strokes stay before fading out")
        self.duration_combo.addItem("Fade 2s", 2.0)
        self.duration_combo.addItem("Fade 2.5s", 2.5)
        self.duration_combo.addItem("Fade 5s", 5.0)
        self.duration_combo.addItem("Hold", None)
        self.duration_combo.setCurrentIndex(1)
        self.duration_combo.currentIndexChanged.connect(self._on_duration_changed)
        grid.addWidget(self.duration_combo, 0, 4)

        self.width_combo = QComboBox(self)
        self.width_combo.setObjectName("ribbonCombo")
        self.width_combo.setAccessibleName("Stroke width")
        self.width_combo.setToolTip("Stroke width")
        for label, px in STROKE_WIDTHS:
            self.width_combo.addItem(label, px)
        self.width_combo.setCurrentIndex(1)
        self.width_combo.currentIndexChanged.connect(self._on_width_changed)
        grid.addWidget(self.width_combo, 1, 4)

        # Undo, Clear, Settings, Done.
        self.btn_undo_mark = self._small_button("Undo", "undo", "Undo the last mark")
        self.btn_undo_mark.setAccessibleName("Undo last mark")
        self.btn_undo_mark.clicked.connect(self.undo_requested.emit)
        grid.addWidget(self.btn_undo_mark, 0, 5)

        self.btn_clear = QPushButton("Clear", self)
        self.btn_clear.setObjectName("ghostButton")
        self.btn_clear.setAccessibleName("Clear all drawn marks")
        self.btn_clear.setToolTip("Clear drawn marks (Ctrl+Shift+Delete)")
        chrome.decorate(self.btn_clear, "eraser")
        self.btn_clear.clicked.connect(lambda: self._run("annot.clear", self.clear_requested.emit))
        grid.addWidget(self.btn_clear, 1, 5)

        self.btn_spot_opts = self._small_button("Spotlight settings", "settings", "Spotlight settings")
        self.btn_spot_opts.setCheckable(True)
        self.btn_spot_opts.setAccessibleName("Toggle Spotlight settings")
        self.btn_spot_opts.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.btn_spot_opts.toggled.connect(self._toggle_spot_row)
        grid.addWidget(self.btn_spot_opts, 0, 6)

        self.btn_settings = self._small_button("Settings", "sliders", "Annotation settings…")
        self.btn_settings.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.btn_settings.setAccessibleName("Annotation settings")
        self.btn_settings.clicked.connect(self.settings_requested.emit)
        grid.addWidget(self.btn_settings, 1, 6)

        self.btn_exit = QPushButton("Done", self)
        self.btn_exit.setObjectName("primaryButton")
        self.btn_exit.setAccessibleName("Exit annotation and Spotlight")
        self.btn_exit.setToolTip("Exit annotation and Spotlight (Esc)")
        self.btn_exit.clicked.connect(self._on_done)
        grid.addWidget(self.btn_exit, 0, 7, 2, 1)

        self._build_spot_frame()
        self._fit_combos()

    # -- the Spotlight contextual group body ---------------------------------------------

    def _build_spot_frame(self) -> None:
        self.spot_frame = QFrame(self)
        self.spot_frame.setObjectName("spotlightRibbonGroup")
        self.spot_frame.setAccessibleName("Spotlight tools")
        outer = QVBoxLayout(self.spot_frame)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(1)
        row_a = QHBoxLayout()
        row_a.setSpacing(4)
        row_b = QHBoxLayout()
        row_b.setSpacing(4)

        self.chk_spot_on = QCheckBox("Active", self.spot_frame)
        self.chk_spot_on.setAccessibleName("Spotlight active")
        self.chk_spot_on.toggled.connect(self._on_spot_active_toggled)
        row_a.addWidget(self.chk_spot_on)

        self.btn_pin = QToolButton(self.spot_frame)
        self.btn_pin.setText("Pin")
        self.btn_pin.setToolTip("Pin the Spotlight where it is (F)")
        chrome.decorate(self.btn_pin, "pin")
        self.btn_pin.setCheckable(True)
        self.btn_pin.setAccessibleName("Pin Spotlight position")
        self.btn_pin.clicked.connect(lambda _c=False: self._run("annot.spotlight_pin", self.spotlight_pin_toggled.emit))
        row_a.addWidget(self.btn_pin)

        self.size_buttons: dict[str, QToolButton] = {}
        for label, pct in (("S", 8), ("M", 14), ("L", 22), ("XL", 30)):
            p_btn = QToolButton(self.spot_frame)
            p_btn.setText(label)
            p_btn.setObjectName("spotSizeButton")
            p_btn.setFixedWidth(36)
            p_btn.setToolTip(f"Spotlight size {label}")
            p_btn.setAccessibleName(f"Spotlight size {label}")
            p_btn.clicked.connect(lambda _checked=False, v=pct: self._set_radius_preset(v))
            self.size_buttons[label] = p_btn
            row_a.addWidget(p_btn)

        self.slider_radius = QSlider(Qt.Orientation.Horizontal, self.spot_frame)
        self.slider_radius.setRange(5, 35)
        self.slider_radius.setValue(14)
        self.slider_radius.setFixedWidth(64)
        self.slider_radius.setToolTip("Spotlight size")
        self.slider_radius.setAccessibleName("Spotlight radius percentage")
        self.slider_radius.valueChanged.connect(self._emit_spot_config)
        row_a.addWidget(self.slider_radius)

        self.btn_larger = self._small_button("", "zoom-in", "Larger (Alt+Shift+Up)", parent=self.spot_frame)
        self.btn_larger.setAccessibleName("Larger Spotlight")
        self.btn_larger.clicked.connect(lambda: self._run("annot.spotlight_larger", lambda: self._nudge_radius(2)))
        row_a.addWidget(self.btn_larger)
        self.btn_smaller = self._small_button("", "zoom-out", "Smaller (Alt+Shift+Down)", parent=self.spot_frame)
        self.btn_smaller.setAccessibleName("Smaller Spotlight")
        self.btn_smaller.clicked.connect(lambda: self._run("annot.spotlight_smaller", lambda: self._nudge_radius(-2)))
        row_a.addWidget(self.btn_smaller)

        self.btn_spot_more = QToolButton(self.spot_frame)
        self.btn_spot_more.setObjectName("ribbonButton")
        self.btn_spot_more.setAutoRaise(True)
        self.btn_spot_more.setCheckable(True)
        self.btn_spot_more.setToolTip("More Spotlight settings")
        self.btn_spot_more.setAccessibleName("Toggle Spotlight settings")
        chrome.bind_icon(self.btn_spot_more, "settings", role="muted", size=16)
        self.btn_spot_more.toggled.connect(self.btn_spot_opts.setChecked)
        self.btn_spot_more.hide()  # kept for callers; spec 2.4 shows every Spotlight control

        self.btn_spot_done = QPushButton("Done", self.spot_frame)
        self.btn_spot_done.setObjectName("primaryButton")
        self.btn_spot_done.setAccessibleName("Exit Spotlight")
        self.btn_spot_done.setToolTip("Exit annotation and Spotlight (Esc)")
        self.btn_spot_done.clicked.connect(self._on_done)
        row_a.addWidget(self.btn_spot_done)
        row_a.addStretch(1)

        # Second row: the settings that used to be the floating Spotlight popover.
        self.spot_more = QWidget(self.spot_frame)
        row_b.setContentsMargins(0, 0, 0, 0)
        self.spot_more.setLayout(row_b)
        row_b.addWidget(QLabel("Dim", self.spot_more))
        self.slider_dim = QSlider(Qt.Orientation.Horizontal, self.spot_more)
        self.slider_dim.setRange(30, 90)
        self.slider_dim.setValue(self._config.dim_pct)
        self.slider_dim.setFixedWidth(64)
        self.slider_dim.setAccessibleName("Spotlight dim percentage")
        self.slider_dim.valueChanged.connect(self._emit_spot_config)
        row_b.addWidget(self.slider_dim)

        self.chk_soft = QCheckBox("Soft edge", self.spot_frame)
        self.chk_soft.setChecked(True)
        self.chk_soft.setAccessibleName("Spotlight feathered soft edge")
        self.chk_soft.toggled.connect(self._emit_spot_config)
        row_b.addWidget(self.chk_soft)

        self.chk_ring = QCheckBox("Ring", self.spot_frame)
        self.chk_ring.setAccessibleName("Spotlight halo ring")
        self.chk_ring.toggled.connect(self._emit_spot_config)
        row_b.addWidget(self.chk_ring)

        self.input_mode_combo = QComboBox(self.spot_frame)
        self.input_mode_combo.setObjectName("ribbonCombo")
        self.input_mode_combo.setAccessibleName("Spotlight follow mode")
        self.input_mode_combo.addItem("Mouse", SpotlightInputMode.MOUSE_FOLLOW.value)
        self.input_mode_combo.addItem("Touch & pen", SpotlightInputMode.TOUCH_PEN.value)
        self.input_mode_combo.currentIndexChanged.connect(self._emit_spot_config)
        row_b.addWidget(self.input_mode_combo)

        self.click_mode_combo = QComboBox(self.spot_frame)
        self.click_mode_combo.setObjectName("ribbonCombo")
        self.click_mode_combo.setAccessibleName("Spotlight click mode")
        self.click_mode_combo.addItem("Pass-through", SpotlightClickMode.PASS_THROUGH.value)
        self.click_mode_combo.addItem("Keep clicks", SpotlightClickMode.CAPTURE_SPOTLIGHT.value)
        self.click_mode_combo.currentIndexChanged.connect(self._emit_spot_config)
        row_b.addWidget(self.click_mode_combo)

        row_b.addWidget(QLabel("Idle", self.spot_frame))
        self.spin_idle = QSpinBox(self.spot_frame)
        self.spin_idle.setRange(0, 600)
        self.spin_idle.setValue(0)
        self.spin_idle.setSpecialValueText("Off")
        self.spin_idle.setSuffix(" s")
        self.spin_idle.setAccessibleName("Spotlight idle auto-off seconds")
        self.spin_idle.setFixedWidth(84)
        self.spin_idle.valueChanged.connect(self._emit_spot_config)
        row_b.addWidget(self.spin_idle)

        row_b.addStretch(1)

        outer.addLayout(row_a)
        outer.addWidget(self.spot_more)
        self.spot_frame.setVisible(False)

    # -- helpers ---------------------------------------------------------------------------

    def set_compact_labels(self, compact: bool) -> None:
        """Last-resort narrow ribbon: text-beside-icon buttons show their icon only."""
        for btn in (self.btn_box, self.btn_arrow, self.btn_spot, self.btn_pin_mark, self.btn_undo_mark, self.btn_pin):
            btn.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonIconOnly if compact else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )
            chrome.refresh_icon(btn)
        self.btn_clear.setText("" if compact else "Clear")
        chrome.refresh_icon(self.btn_clear)
        for w in (self, self.spot_frame):
            w.layout().invalidate()
            w.updateGeometry()

    def _fit_combos(self) -> None:
        for combo in self.findChildren(QComboBox):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)

    def _small_button(self, text: str, icon: str, tip: str, *, parent: Optional[QWidget] = None) -> QToolButton:
        btn = QToolButton(parent or self)
        btn.setObjectName("ribbonButton")
        btn.setText(text)
        btn.setToolTip(tip)
        btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn.setAutoRaise(True)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if text else Qt.ToolButtonStyle.ToolButtonIconOnly)
        chrome.bind_icon(btn, icon, role="muted", size=16)
        return btn

    def _run(self, cmd_id: str, fallback: Callable[[], object]) -> None:
        """Ribbon controls with a command id go through the window's single dispatcher."""
        if self.command_invoker is not None:
            self.command_invoker(cmd_id)
        else:
            fallback()

    def _make_tool_btn(self, label: str, tip: str, tool: AnnotationTool) -> QToolButton:
        btn = QToolButton(self)
        btn.setText(label)
        icon, role = {
            AnnotationTool.HIGHLIGHT: ("highlighter", "warning"),
            AnnotationTool.SPOTLIGHT: ("spotlight", "muted"),
            AnnotationTool.BOX: ("rectangle", "muted"),
            AnnotationTool.ARROW: ("arrow-up-right", "muted"),
        }.get(tool, ("pen-tool", "muted"))
        chrome.bind_icon(btn, icon, role=role, size=16)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        btn.setObjectName("ribbonButton")
        btn.setAutoRaise(True)
        btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn.setToolTip(tip)
        btn.setAccessibleName(tip)
        btn.setCheckable(True)
        self._tool_group.addButton(btn)
        btn.clicked.connect(lambda _checked=False, t=tool: self._on_tool_clicked(t))
        return btn

    def _on_brush_clicked(self, key: str) -> None:
        cmd = _BRUSH_COMMANDS.get(key)
        if cmd and self.command_invoker is not None:
            self.command_invoker(cmd)
            return
        self.brush_selected.emit(key)
        self.tool_selected.emit(AnnotationTool.HIGHLIGHT)

    def select_brush_ui(self, key: str) -> None:
        btn = self._brush_buttons.get(key)
        if btn is not None:
            btn.setChecked(True)

    # -- kept for callers from the floating-bar era: nothing floats any more -----------------

    def set_anchor(self, widget: Optional[QWidget]) -> None:  # noqa: ARG002
        return

    def set_reduced_motion(self, reduced: bool) -> None:  # noqa: ARG002
        return

    def resync_position(self) -> None:
        return

    def reveal(self) -> None:
        return

    def collapse(self) -> None:
        return

    @property
    def collapsed(self) -> bool:
        return False

    def _on_done(self) -> None:
        """Done ends the whole session: settings closed, owner turns annotate and Spotlight off."""
        self.btn_spot_opts.setChecked(False)
        self.exit_requested.emit()
        self.set_session_active(False)

    def set_session_active(self, active: bool) -> None:
        """Record whether this pane has an ink session; the ribbon shows or hides the groups."""
        active = bool(active)
        if not active and self.btn_spot_opts.isChecked():
            self.btn_spot_opts.setChecked(False)  # reopen compact next time
        if active == self._session:
            return
        self._session = active
        self.session_changed.emit(active)

    @property
    def session_active(self) -> bool:
        return self._session

    @property
    def spot_settings_open(self) -> bool:
        return self.btn_spot_opts.isChecked()

    def _on_tool_clicked(self, tool: AnnotationTool) -> None:
        cmd = _TOOL_COMMANDS.get(tool)
        if cmd and self.command_invoker is not None:
            self.command_invoker(cmd)
            return
        self.tool_selected.emit(tool)

    def _toggle_spot_row(self, visible: bool) -> None:
        visible = bool(visible)
        if self.btn_spot_more.isChecked() != visible:
            self.btn_spot_more.setChecked(visible)
        self.spot_settings_toggled.emit(visible)

    def _on_duration_changed(self) -> None:
        if self._updating:
            return
        self.duration_selected.emit(self.duration_combo.currentData())

    def _on_width_changed(self) -> None:
        if self._updating:
            return
        self.width_selected.emit(int(self.width_combo.currentData()))

    def set_width_ui(self, px: int) -> None:
        self._updating = True
        try:
            best = min(range(self.width_combo.count()), key=lambda i: abs(int(self.width_combo.itemData(i)) - int(px)))
            self.width_combo.setCurrentIndex(best)
        finally:
            self._updating = False

    def _on_spot_active_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        self.spotlight_toggled.emit(bool(checked))

    def _set_radius_preset(self, pct: int) -> None:
        self.slider_radius.setValue(int(pct))

    def _nudge_radius(self, delta: int) -> None:
        self.slider_radius.setValue(self.slider_radius.value() + delta)

    def _emit_spot_config(self) -> None:
        if self._updating:
            return
        feather = SPOTLIGHT_FEATHER_PX if self.chk_soft.isChecked() else 0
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
        elif tool is AnnotationTool.HIGHLIGHT:
            self.btn_hl.setChecked(True)
