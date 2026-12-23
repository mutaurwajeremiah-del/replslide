from __future__ import annotations

import itertools
import math
from dataclasses import replace
from typing import Callable, Mapping, Optional

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QTransform,
)
from PySide6.QtWidgets import QWidget

from contracts.enums import (
    AnnotationTool,
    SpotlightClickMode,
    SpotlightInputMode,
    TargetPane,
)
from contracts.ports import Clock, Scheduler
from contracts.view_states import SpotlightViewState
from domain.annotations import (
    SHAPE_TOOLS,
    AnnotationStore,
    arrow_head,
    shape_mark,
    Mark,
    Rect,
    SpotlightConfig,
    SpotlightMachine,
    StrokeBuilder,
    clamp_spotlight_centre,
    remap_mark,
    spotlight_bounds,
    spotlight_dirty_rect,
    spotlight_radius_px,
)


class PalmRejector:
    """Reject broad touch contacts during or shortly after pen activity."""

    def __init__(self, clock: Clock, *, window_s: float = 0.4, enabled: bool = True) -> None:
        self._clock = clock
        self._window = max(0.0, float(window_s))
        self._enabled = enabled
        self._last_contact: Optional[float] = None
        self._near = False

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable palm rejection."""
        self._enabled = bool(enabled)

    def pen_down(self) -> None:
        """Record active pen contact time."""
        self._last_contact = self._clock.monotonic()

    def pen_up(self) -> None:
        """Start the short rejection window after pen contact ends."""
        self._last_contact = self._clock.monotonic()

    def pen_proximity(self, near: bool) -> None:
        """Track whether a pen is near the display digitizer."""
        self._near = bool(near)
        if near:
            self._last_contact = self._clock.monotonic()

    def allow_touch(self, contact_area: float = 0.0, *, max_area: float = 2500.0) -> bool:
        """Allow a touch only when it is small and outside the pen rejection window."""
        if not self._enabled:
            return True
        if contact_area > max_area or self._near:
            return False
        if self._last_contact is None:
            return True
        return self._clock.monotonic() - self._last_contact >= self._window


# Freehand brushes. Pens are deliberately translucent so code under an accidental
# stroke stays readable; the highlighter is wide and lighter still.
PEN_ALPHA = 0.62
MARKER_ALPHA = 0.36
MARKER_ALPHA_DARK = 0.62  # used with Screen blending, which only ever lightens
FADE_S = 0.65
_FRAME_MS = 16


def _brush_is_marker(color_key: str) -> bool:
    return color_key == "highlight"


def _stroke_path(points) -> QPainterPath:
    """Smooth a polyline with quadratic mid-point curves (cheap, no overshoot)."""
    path = QPainterPath()
    if not points:
        return path
    first = points[0]
    path.moveTo(QPointF(first[0], first[1]))
    if len(points) == 1:
        path.lineTo(QPointF(first[0] + 0.01, first[1]))
        return path
    if len(points) == 2:
        path.lineTo(QPointF(points[1][0], points[1][1]))
        return path
    for i in range(1, len(points) - 1):
        cx, cy = points[i]
        nx, ny = points[i + 1]
        path.quadTo(QPointF(cx, cy), QPointF((cx + nx) * 0.5, (cy + ny) * 0.5))
    last = points[-1]
    path.lineTo(QPointF(last[0], last[1]))
    return path


class AnnotationOverlay(QWidget):
    """Transparent child overlay rendering expiring marks and optional Spotlight cutout."""

    armed_changed = Signal(bool)
    touch_stroke_finished = Signal()
    touch_session_ended = Signal()
    mark_count_changed = Signal(int)
    spotlight_changed = Signal(object)

    def __init__(
        self,
        pane: TargetPane,
        clock: Clock,
        scheduler: Scheduler,
        colors: Mapping[str, str],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("annotationOverlay")
        self.setAccessibleName("Presentation annotations")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)

        self._pane = pane
        self._clock = clock
        self._scheduler = scheduler
        self._colors: dict[str, str] = {}
        self._halo_px = 2
        self._mark_width_px = 4.0
        self._halo_enabled = True
        self._highlight_alpha = 0.4
        self._green_dash = (8, 6)
        self._default_diameter = 48.0
        self._duration: Optional[float] = 2.5
        self._armed = False
        self._touch_session = False
        self._saved_tool: Optional[AnnotationTool] = None
        self._forward_target: Optional[QWidget] = None
        self._tool = AnnotationTool.HIGHLIGHT
        self._brush = "red"
        self._live_path: Optional[QPainterPath] = None
        self._live_points: list[tuple[float, float]] = []
        self._path_cache: dict[str, tuple[tuple[float, float, float, float], QPainterPath]] = {}
        self._press: Optional[QPointF] = None
        self._current: Optional[QPointF] = None
        self._shift = False
        self._builder: Optional[StrokeBuilder] = None
        self._ids = itertools.count(1)
        self._mark_rects: dict[str, tuple[float, float, float, float]] = {}
        self._content_rect_provider: Optional[Callable[[], tuple[float, float, float, float]]] = None
        self._suppress_mouse = False
        self._palm_rejector = PalmRejector(clock)
        self._last_count = 0
        self._last_painted_marks = 0  # on the projector: one more repaint after the last mark goes
        self._reduced_motion = False

        # Spotlight token visual defaults (RGB tuples, zero hex literals in ui/)
        self._spot_dim_rgb = QColor(0, 0, 0)
        self._spot_ring_color = QColor(255, 255, 255)
        self._spot_ring_alpha = 0.55
        self._spot_ring_width_px = 2.0
        self._spot_sprite_key: Optional[tuple[int, int, int, int, int, int]] = None
        self._spot_sprite: Optional[QImage] = None
        self._last_spot_bounds: Optional[Rect] = None

        self._store = AnnotationStore(clock, scheduler, self._store_changed, fade_s=FADE_S)
        self._fade_s = FADE_S
        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(_FRAME_MS)
        self._fade_timer.timeout.connect(self._fade_tick)
        self._fade_wakeup = QTimer(self)
        self._fade_wakeup.setSingleShot(True)
        self._fade_wakeup.timeout.connect(self._fade_tick)
        self._spotlight = SpotlightMachine(clock, scheduler, self._on_spotlight_changed)

        self._follow_timer = QTimer(self)
        self._follow_timer.setInterval(16)
        self._follow_timer.timeout.connect(self._poll_cursor_and_fade)

        self.set_colors(colors)

    @property
    def spotlight_machine(self) -> SpotlightMachine:
        """Expose underlying SpotlightMachine for state queries and tests."""
        return self._spotlight

    def spotlight_view_state(self) -> SpotlightViewState:
        """Return immutable SpotlightViewState snapshot."""
        return self._spotlight.view_state()

    def set_reduced_motion(self, reduced: bool) -> None:
        """Respect OS reduced-motion setting by disabling Spotlight fade transitions."""
        self._reduced_motion = bool(reduced)
        self.update()

    def set_mark_style(self, *, width_px: float = 4.0, halo: bool = True, palm_rejection: bool = True) -> None:
        """Apply mark stroke width, halo toggle, and palm-rejection settings."""
        self._mark_width_px = max(1.0, min(16.0, float(width_px)))
        self._halo_enabled = bool(halo)
        self._palm_rejector.set_enabled(palm_rejection)
        self.update()

    def set_spotlight_tokens(self, spot_tokens: Mapping[str, object]) -> None:
        """Configure Spotlight colors and ring metrics from ThemeTokens.spotlight()."""
        dim_raw = str(spot_tokens.get("dim_rgb", ""))
        dim_color = QColor(dim_raw)
        if dim_color.isValid():
            self._spot_dim_rgb = QColor(dim_color.red(), dim_color.green(), dim_color.blue())

        ring_raw = str(spot_tokens.get("ring_color", ""))
        ring_color = QColor(ring_raw)
        if ring_color.isValid():
            self._spot_ring_color = QColor(ring_color.red(), ring_color.green(), ring_color.blue())

        self._spot_ring_alpha = max(0.0, min(1.0, float(spot_tokens.get("ring_alpha", 0.55))))  # type: ignore[arg-type]
        self._spot_ring_width_px = max(1.0, float(spot_tokens.get("ring_width_px", 2.0)))  # type: ignore[arg-type]
        self._spot_sprite_key = None
        self._spot_sprite = None
        self.update()

    def configure_spotlight(self, config: SpotlightConfig) -> None:
        """Update Spotlight parameters and refresh dirty region."""
        self._spotlight.set_config(config)

    def set_spotlight_active(
        self,
        on: bool,
        *,
        initial_point: Optional[tuple[float, float]] = None,
        pointer_inside: Optional[bool] = None,
    ) -> None:
        """Turn Spotlight on or off independently of drawn marks."""
        if initial_point is None and on:
            local = self.mapFromGlobal(QCursor.pos())
            inside = self.rect().contains(local) if pointer_inside is None else bool(pointer_inside)
            if inside:
                initial_point = (float(local.x()), float(local.y()))
            else:
                initial_point = (self.width() * 0.5, self.height() * 0.5)
        elif pointer_inside is None:
            pointer_inside = True
        self._spotlight.set_active(
            on,
            initial_point=initial_point,
            pointer_inside=bool(pointer_inside),
        )
        self._sync_input_capture()
        self._sync_follow_timer()

    def toggle_spotlight(self) -> bool:
        """Toggle Spotlight and return its new active state."""
        self.set_spotlight_active(not self._spotlight.active)
        return self._spotlight.active

    def toggle_spotlight_pin(self) -> bool:
        """Pin or unpin Spotlight at its current centre."""
        fallback = (self.width() * 0.5, self.height() * 0.5)
        pinned = self._spotlight.toggle_pin(fallback_point=fallback)
        self._sync_input_capture()
        self._sync_follow_timer()
        return pinned

    def adjust_spotlight_radius(self, delta_pct: int) -> int:
        """Adjust Spotlight radius percentage by delta_pct."""
        return self._spotlight.adjust_radius(delta_pct)

    def notify_slide_changed(self) -> None:
        """Notify Spotlight of slide transition so pinned cutout releases if configured."""
        self._spotlight.on_slide_changed()

    def is_click_through(self) -> bool:
        """Return True when pointer events should pass through to underlying content."""
        if self._armed and self._tool is not AnnotationTool.SPOTLIGHT:
            return False
        if self._spotlight.active:
            cfg = self._spotlight.config
            if cfg.input_mode is SpotlightInputMode.TOUCH_PEN:
                return False
            if cfg.click_mode is SpotlightClickMode.CAPTURE_SPOTLIGHT:
                return False
        return True

    def _sync_input_capture(self) -> None:
        click_through = self.is_click_through()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, click_through)
        if not click_through and self._armed:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _sync_follow_timer(self) -> None:
        need_timer = self._spotlight.active or self._spotlight.is_animating(
            reduced_motion=self._reduced_motion
        )
        if need_timer and not self._follow_timer.isActive():
            self._follow_timer.start()
        elif not need_timer and self._follow_timer.isActive():
            self._follow_timer.stop()

    def _poll_cursor_and_fade(self) -> None:
        if (
            self._spotlight.active
            and not self._spotlight.pinned
            and self._spotlight.config.input_mode is SpotlightInputMode.MOUSE_FOLLOW
            and self.isVisible()
        ):
            local = self.mapFromGlobal(QCursor.pos())
            inside = self.rect().contains(local)
            if inside:
                self._spotlight.pointer_move(float(local.x()), float(local.y()), inside=True)
            else:
                self._spotlight.pointer_leave()

        if self._spotlight.is_animating(reduced_motion=self._reduced_motion):
            self.update()
        else:
            self._sync_follow_timer()

    def _on_spotlight_changed(self) -> None:
        new_bounds = self._current_spotlight_bounds()
        dirty = spotlight_dirty_rect(self._last_spot_bounds, new_bounds)
        self._last_spot_bounds = new_bounds
        self._sync_input_capture()
        self._sync_follow_timer()
        self.spotlight_changed.emit(self._spotlight.view_state())
        if dirty is not None and self._spotlight.active and not self._spotlight.is_animating(
            reduced_motion=self._reduced_motion
        ):
            # When Spotlight activates/deactivates or dims, full overlay dim area changes;
            # when moving within FOLLOWING/HELD, dirty union bounds the cutout transition.
            if self._last_spot_bounds is not None and new_bounds is not None:
                qrect = QRect(
                    int(math.floor(dirty[0])) - 2,
                    int(math.floor(dirty[1])) - 2,
                    int(math.ceil(dirty[2])) + 4,
                    int(math.ceil(dirty[3])) + 4,
                )
                self.update(qrect.intersected(self.rect()))
                return
        self.update()

    def _current_spotlight_bounds(self) -> Optional[Rect]:
        if not self._spotlight.should_render(reduced_motion=self._reduced_motion):
            return None
        centre = self._spotlight.centre
        if centre is None:
            centre = (self.width() * 0.5, self.height() * 0.5)
        clamped = clamp_spotlight_centre(centre, float(max(1, self.width())), float(max(1, self.height())))
        cfg = self._spotlight.config
        r_px = spotlight_radius_px(float(max(1, self.width())), float(max(1, self.height())), cfg.radius_pct)
        return spotlight_bounds(
            clamped,
            r_px,
            float(cfg.feather_px),
            self._spot_ring_width_px if cfg.ring else 0.0,
        )

    # -- touch-to-ink session (driven by ui.overlays.touch_ink) -------------

    @property
    def armed(self) -> bool:
        """True while the overlay captures pointer input for drawing."""
        return self._armed

    def is_armed_manually(self) -> bool:
        return self._armed and not self._touch_session

    def touch_session_active(self) -> bool:
        return self._touch_session

    def gesture_in_progress(self) -> bool:
        return self._press is not None

    def begin_touch_ink(self, position: QPointF) -> None:
        """Arm temporarily for a finger stroke that started at ``position`` (overlay coords)."""
        if self._armed and not self._touch_session:
            return
        if not self._touch_session:
            self._touch_session = True
            self._saved_tool = self._tool
            if self._tool is AnnotationTool.SPOTLIGHT:
                self._tool = AnnotationTool.HIGHLIGHT
            self._armed = True
            self._sync_input_capture()
            self.armed_changed.emit(True)
        self._start(position, Qt.KeyboardModifier.NoModifier, grab=False)

    def touch_ink_move(self, position: QPointF) -> None:
        if self._touch_session:
            self._move(position)

    def touch_ink_finish(self, position: QPointF) -> None:
        if self._touch_session:
            self._finish(position)
            self.touch_stroke_finished.emit()

    def end_touch_ink(self) -> None:
        """Leave touch ink (strokes keep fading on their own timers); mouse works normally again."""
        if not self._touch_session:
            return
        self._touch_session = False
        self._cancel_gesture()
        if self._saved_tool is not None:
            self._tool = self._saved_tool
        self._saved_tool = None
        self._armed = False
        self._sync_input_capture()
        self.armed_changed.emit(False)
        self.touch_session_ended.emit()

    def _forward_mouse(self, event) -> bool:
        """Send a real-mouse event to the widget under the overlay (used right after touch ink ends)."""
        target = self._forward_target
        if target is None:
            host = self.parentWidget()
            if host is None:
                return False
            local = host.mapFromGlobal(event.globalPosition().toPoint())
            target = host.childAt(local)
            if target is None or target is self:
                return False
            self._forward_target = target
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication

        pos = QPointF(target.mapFromGlobal(event.globalPosition().toPoint()))
        forwarded = QMouseEvent(event.type(), pos, event.globalPosition(), event.button(), event.buttons(), event.modifiers())
        QApplication.sendEvent(target, forwarded)
        if event.type() == QEvent.Type.MouseButtonRelease:
            self._forward_target = None
        return True

    def set_armed(self, on: bool) -> None:
        """Enable input capture or restore click-through behavior."""
        value = bool(on)
        if self._touch_session:
            # Manual annotate takes over from a temporary touch session.
            self._touch_session = False
            if self._saved_tool is not None:
                self._tool = self._saved_tool
            self._saved_tool = None
            self._armed = False
            self.touch_session_ended.emit()
        if value == self._armed:
            self._sync_input_capture()
            return
        self._armed = value
        if not value:
            self._cancel_gesture()
        self._sync_input_capture()
        self.armed_changed.emit(value)

    def set_brush(self, color_key: str) -> None:
        """Pick the freehand brush colour token (red, green, alt_blue, or highlight = marker)."""
        self._brush = str(color_key or "red")
        if self._tool is not AnnotationTool.SPOTLIGHT:
            self._tool = AnnotationTool.HIGHLIGHT

    @property
    def brush(self) -> str:
        return self._brush

    def set_tool(self, tool: AnnotationTool) -> None:
        """Select the tool for the next gesture; circle tools now map to a freehand pen of that colour."""
        tool = AnnotationTool(tool)
        if tool is AnnotationTool.RED_CIRCLE:
            tool, self._brush = AnnotationTool.HIGHLIGHT, "red"
        elif tool is AnnotationTool.GREEN_CIRCLE:
            tool, self._brush = AnnotationTool.HIGHLIGHT, "green"
        self._tool = tool
        if self._tool is AnnotationTool.SPOTLIGHT and self._armed and not self._spotlight.active:
            self.set_spotlight_active(True)
        self._sync_input_capture()

    def set_duration(self, seconds: Optional[float]) -> None:
        """Set mark lifetime in seconds, or None to keep marks until cleared."""
        self._duration = None if seconds is None else max(0.0, float(seconds))

    def set_colors(
        self,
        colors: Mapping[str, str],
        *,
        halo_px: int = 2,
        highlight_alpha: float = 0.4,
        green_dash: tuple[int, int] = (8, 6),
    ) -> None:
        """Apply annotation colors and drawing sizes from the active token set."""
        self._colors = {str(key): str(value) for key, value in colors.items()}
        self._halo_px = max(0, int(halo_px))
        self._highlight_alpha = min(1.0, max(0.0, float(highlight_alpha)))
        self._green_dash = tuple(max(1, int(value)) for value in green_dash)
        self.update()

    def clear_all(self) -> None:
        """Clear every drawn mark without deactivating Spotlight."""
        self._store.clear_all(self._pane)
        self._mark_rects.clear()
        self._path_cache.clear()
        self.update()

    # -- fade-out animation (runs only while a mark is actually fading) ----

    def _schedule_fade(self) -> None:
        now = self._clock.monotonic()
        starts = [m.expires - self._fade_s for m in self._store.marks(self._pane) if m.expires is not None]
        if not starts or self._reduced_motion:
            self._fade_timer.stop()
            self._fade_wakeup.stop()
            return
        first = min(starts)
        if first <= now:
            if not self._fade_timer.isActive():
                self._fade_timer.start()
        else:
            self._fade_timer.stop()
            self._fade_wakeup.start(max(1, int((first - now) * 1000)))

    def _fade_tick(self) -> None:
        now = self._clock.monotonic()
        dirty: Optional[QRectF] = None
        pending = False
        for mark in self._store.marks(self._pane):
            if mark.expires is None:
                continue
            if mark.expires - self._fade_s <= now:
                box = self._mark_box(mark)
                dirty = box if dirty is None else dirty.united(box)
            else:
                pending = True
        if dirty is not None:
            if not self._fade_timer.isActive():
                self._fade_timer.start()
            self.update(dirty.toAlignedRect().adjusted(-2, -2, 2, 2))
        else:
            self._fade_timer.stop()
            if pending:
                self._schedule_fade()

    def set_content_rect_provider(
        self,
        provider: Optional[Callable[[], tuple[float, float, float, float]]],
    ) -> None:
        """Bind a callable returning (x, y, w, h) of the content area inside this overlay."""
        self._content_rect_provider = provider
        self._path_cache.clear()
        self.update()

    def _mark_box(self, mark: Mark) -> QRectF:
        pad = mark.width / 2.0 + self._halo_px + 2.0
        if mark.tool in SHAPE_TOOLS:
            drawn = self._remapped(mark)
            if mark.tool is AnnotationTool.ARROW:
                # The filled head's barbs reach past the shaft's end point.
                pad += max(12.0, mark.width * 4.0)
            xs = [x for x, _ in drawn.points]
            ys = [y for _, y in drawn.points]
            return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(-pad, -pad, pad, pad)
        if mark.bounds is not None:
            current_rect = self._logical_rect()
            old_rect = self._mark_rects.get(mark.id, current_rect)
            drawn = remap_mark(mark, old_rect, current_rect) if old_rect != current_rect else mark
            assert drawn.bounds is not None
            x, y, w, h = drawn.bounds
            return QRectF(x, y, w, h).adjusted(-pad, -pad, pad, pad)
        path = self._cached_path(mark)
        return path.boundingRect().adjusted(-pad, -pad, pad, pad)

    def _remapped(self, mark: Mark) -> Mark:
        """The mark scaled from the pane rect it was drawn in to the current one."""
        rect = self._logical_rect()
        old_rect = self._mark_rects.get(mark.id, rect)
        return remap_mark(mark, old_rect, rect) if old_rect != rect else mark

    def _halo_color(self, alpha: float) -> QColor:
        """Halo colour faded with the mark (theme halo, else translucent white)."""
        halo = QColor(self._colors.get("halo", ""))
        if not halo.isValid():
            halo = QColor(255, 255, 255)
            halo.setAlphaF(0.5)
        halo.setAlphaF(max(0.0, min(1.0, halo.alphaF() * alpha)))
        return halo

    def _cached_path(self, mark: Mark) -> QPainterPath:
        rect = self._logical_rect()
        hit = self._path_cache.get(mark.id)
        if hit is not None and hit[0] == rect:
            return hit[1]
        old_rect = self._mark_rects.get(mark.id, rect)
        drawn = remap_mark(mark, old_rect, rect) if old_rect != rect else mark
        path = _stroke_path(drawn.points)
        self._path_cache[mark.id] = (rect, path)
        return path

    def mark_count(self) -> int:
        """Return the number of live marks for this pane."""
        return self._store.count(self._pane)

    def _store_changed(self) -> None:
        count = self.mark_count()
        live_ids = {mark.id for mark in self._store.marks(self._pane)}
        self._mark_rects = {
            mark_id: rect for mark_id, rect in self._mark_rects.items() if mark_id in live_ids
        }
        self._path_cache = {k: v for k, v in self._path_cache.items() if k in live_ids}
        self._schedule_fade()
        if count != self._last_count:
            self._last_count = count
            self.mark_count_changed.emit(count)
        self.update()

    def _cancel_gesture(self) -> None:
        self._press = None
        self._current = None
        self._live_path = None
        self._live_points = []
        if self._builder is not None:
            self._builder.cancel()
        self._builder = None
        self.update()

    def _point(self, position: QPointF) -> tuple[float, float]:
        return float(position.x()), float(position.y())

    def _is_suppressed_mouse(self, event) -> bool:
        """Skip Qt-generated mouse events that duplicate a tablet or touch gesture."""
        source = event.source()
        if self._suppress_mouse and source is not Qt.MouseEventSource.MouseEventNotSynthesized:
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._suppress_mouse = False
            event.ignore()
            return True
        if source is Qt.MouseEventSource.MouseEventNotSynthesized:
            self._suppress_mouse = False
        return False

    def _uses_spotlight_pointer(self) -> bool:
        if not self._spotlight.active:
            return False
        if self._tool is AnnotationTool.SPOTLIGHT and self._armed:
            return True
        cfg = self._spotlight.config
        return (
            cfg.input_mode is SpotlightInputMode.TOUCH_PEN
            or cfg.click_mode is SpotlightClickMode.CAPTURE_SPOTLIGHT
        )

    def _start(self, position: QPointF, modifiers: Qt.KeyboardModifier, *, grab: bool = True) -> None:
        if self._uses_spotlight_pointer():
            self._spotlight.touch_down(float(position.x()), float(position.y()))
            return
        if not self._armed:
            return
        self._press = QPointF(position)
        self._current = QPointF(position)
        self._shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if self._tool in SHAPE_TOOLS:  # P2-14: Highlight Box / Pointer Arrow
            self._builder = None
            self._live_points = []
            self._live_path = None
            if grab:
                self.grabMouse()
            return
        self._builder = StrokeBuilder(AnnotationTool.HIGHLIGHT, self._pane)
        self._builder.add_point(position.x(), position.y())
        self._live_points = [(float(position.x()), float(position.y()))]
        self._live_path = QPainterPath(QPointF(position))
        self._live_path.lineTo(QPointF(position.x() + 0.01, position.y()))
        if grab:
            self.grabMouse()
        w = self._live_width() / 2.0 + 2.0
        self.update(QRectF(position.x() - w, position.y() - w, 2 * w, 2 * w).toAlignedRect())

    def _move(self, position: QPointF) -> None:
        if self._uses_spotlight_pointer() and not self._armed:
            self._spotlight.touch_move(float(position.x()), float(position.y()))
            return
        if self._tool is AnnotationTool.SPOTLIGHT and self._spotlight.active:
            if self._spotlight.config.input_mode is SpotlightInputMode.MOUSE_FOLLOW:
                self._spotlight.pointer_move(float(position.x()), float(position.y()), inside=True)
            else:
                self._spotlight.touch_move(float(position.x()), float(position.y()))
            return
        if self._press is None:
            if self._spotlight.active and self._spotlight.config.input_mode is SpotlightInputMode.MOUSE_FOLLOW:
                self._spotlight.pointer_move(float(position.x()), float(position.y()), inside=True)
            return
        prev = self._current
        self._current = QPointF(position)
        if self._tool in SHAPE_TOOLS and self._builder is None:
            self.update()  # shape preview: tiny widget area, full repaint is cheap
            return
        if self._builder is not None:
            self._builder.add_point(position.x(), position.y())
        self._extend_live(position, prev)

    def _live_width(self) -> float:
        return max(14.0, self._mark_width_px * 4.5) if _brush_is_marker(self._brush) else max(3.0, self._mark_width_px)

    def _extend_live(self, position: QPointF, prev: Optional[QPointF]) -> None:
        """Append to the in-progress stroke and repaint only the new segment (lowest latency)."""
        x, y = float(position.x()), float(position.y())
        pts = self._live_points
        if pts and abs(pts[-1][0] - x) < 0.5 and abs(pts[-1][1] - y) < 0.5:
            return
        pts.append((x, y))
        if len(pts) > 48 and self._live_path is not None:
            # Long strokes: extend the existing path in O(1) instead of rebuilding it.
            bx, by = pts[-2]
            self._append_quad(bx, by, x, y)
        else:
            self._live_path = _stroke_path(pts)
        w = self._live_width() / 2.0 + 3.0
        xs = [p[0] for p in pts[-4:]]
        ys = [p[1] for p in pts[-4:]]
        self.update(QRectF(min(xs) - w, min(ys) - w, max(xs) - min(xs) + 2 * w, max(ys) - min(ys) + 2 * w).toAlignedRect())

    def _append_quad(self, bx: float, by: float, x: float, y: float) -> QPainterPath:
        path = self._live_path if self._live_path is not None else QPainterPath(QPointF(bx, by))
        path.quadTo(QPointF(bx, by), QPointF((bx + x) * 0.5, (by + y) * 0.5))
        self._live_path = path
        return path

    def _finish(
        self,
        position: QPointF,
        modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    ) -> None:
        if self._uses_spotlight_pointer() and (
            not self._armed or self._tool is AnnotationTool.SPOTLIGHT
        ):
            if self._spotlight.config.input_mode is SpotlightInputMode.TOUCH_PEN:
                self._spotlight.touch_up(float(position.x()), float(position.y()))
            else:
                self._spotlight.pointer_move(float(position.x()), float(position.y()), inside=True)
            return
        if self._press is None:
            return
        press = self._point(self._press)
        release = self._point(position)
        now = self._clock.monotonic()
        expires = None if self._duration is None else now + self._duration
        mark_id = f"annotation-{next(self._ids)}"
        mark: Optional[Mark] = None
        if self._builder is None and self._tool in SHAPE_TOOLS:
            mark = shape_mark(
                self._tool, self._pane, press, release,
                id=mark_id, color=self._brush, width=max(3.0, self._mark_width_px),
                created=now, expires=expires,
            )
        elif self._builder is not None:
            self._builder.add_point(position.x(), position.y())
            base_m = self._builder.finish(
                id=mark_id,
                color=self._brush,
                width=self._live_width(),
                created=now,
                expires=expires,
            )
            # Translucent strokes read best without the white halo.
            mark = replace(base_m, halo=False) if base_m is not None else None
            if mark is None:
                # A tap: leave a small dot so the gesture is not lost.
                mark = Mark(
                    mark_id, AnnotationTool.HIGHLIGHT, self._pane,
                    (release, (release[0] + 0.5, release[1] + 0.5)), None,
                    self._brush, self._live_width(), now, expires, halo=False,
                )
        del press
        if mark is not None:
            rect = self._logical_rect()
            self._mark_rects[mark.id] = rect
            self._store.add(mark)
        self._cancel_gesture()
        if QWidget.mouseGrabber() is self:
            self.releaseMouse()

    def _logical_rect(self) -> tuple[float, float, float, float]:
        if self._content_rect_provider is not None:
            x, y, w, h = self._content_rect_provider()
            if w > 0.0 and h > 0.0:
                return (float(x), float(y), float(w), float(h))
        return (0.0, 0.0, float(max(1, self.width())), float(max(1, self.height())))

    def mousePressEvent(self, event) -> None:
        if self._touch_session and event.source() is Qt.MouseEventSource.MouseEventNotSynthesized:
            # A real mouse click: touch ink was a one-off, hand control straight back.
            self.end_touch_ink()
            if self._forward_mouse(event):
                event.accept()
                return
        if self._is_suppressed_mouse(event) or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        self._start(event.position(), event.modifiers())
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._forward_target is not None:
            self._forward_mouse(event)
            event.accept()
            return
        if self._is_suppressed_mouse(event):
            event.ignore()
            return
        self._move(event.position())
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._forward_target is not None:
            self._forward_mouse(event)
            event.accept()
            return
        if self._is_suppressed_mouse(event) or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        self._finish(event.position(), event.modifiers())
        event.accept()

    def leaveEvent(self, event) -> None:
        if self._spotlight.active:
            self._spotlight.pointer_leave()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        mods = event.modifiers()
        if (
            self._spotlight.active
            and bool(mods & Qt.KeyboardModifier.ControlModifier)
            and bool(mods & Qt.KeyboardModifier.ShiftModifier)
        ):
            delta_y = event.angleDelta().y()
            if delta_y != 0:
                self._spotlight.adjust_radius(2 if delta_y > 0 else -2)
                event.accept()
                return
        super().wheelEvent(event)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.TabletEnterProximity:
            self._palm_rejector.pen_proximity(True)
            return super().event(event)
        if event.type() == QEvent.Type.TabletLeaveProximity:
            self._palm_rejector.pen_proximity(False)
            return super().event(event)
        if event.type() in (
            QEvent.Type.TabletPress,
            QEvent.Type.TabletMove,
            QEvent.Type.TabletRelease,
        ):
            tablet = event
            self._suppress_mouse = True
            pos = tablet.position()
            if event.type() == QEvent.Type.TabletPress:
                self._palm_rejector.pen_down()
                if self._spotlight.active and (
                    not self._armed or self._tool is AnnotationTool.SPOTLIGHT
                ):
                    self._spotlight.touch_down(float(pos.x()), float(pos.y()))
                else:
                    self._start(pos, tablet.modifiers())
            elif event.type() == QEvent.Type.TabletMove:
                if self._spotlight.active and (
                    not self._armed or self._tool is AnnotationTool.SPOTLIGHT
                ):
                    self._spotlight.touch_move(float(pos.x()), float(pos.y()))
                else:
                    self._move(pos)
            else:
                if self._spotlight.active and (
                    not self._armed or self._tool is AnnotationTool.SPOTLIGHT
                ):
                    self._spotlight.touch_up(float(pos.x()), float(pos.y()))
                else:
                    self._finish(pos, tablet.modifiers())
                self._palm_rejector.pen_up()
            event.accept()
            return True
        if event.type() in (
            QEvent.Type.TouchBegin,
            QEvent.Type.TouchUpdate,
            QEvent.Type.TouchEnd,
        ):
            touch = event
            points = touch.points()
            if points:
                touch_point = points[0]
                position = touch_point.position()
                diameters = touch_point.ellipseDiameters()
                contact_area = float(diameters.width() * diameters.height())
                if not self._palm_rejector.allow_touch(contact_area):
                    event.ignore()
                    return False
                if event.type() == QEvent.Type.TouchBegin:
                    self._suppress_mouse = True
                    if self._spotlight.active and (
                        not self._armed or self._tool is AnnotationTool.SPOTLIGHT
                    ):
                        self._spotlight.touch_down(float(position.x()), float(position.y()))
                    else:
                        self._start(position, Qt.KeyboardModifier.NoModifier)
                elif event.type() == QEvent.Type.TouchUpdate:
                    if self._spotlight.active and (
                        not self._armed or self._tool is AnnotationTool.SPOTLIGHT
                    ):
                        self._spotlight.touch_move(float(position.x()), float(position.y()))
                    else:
                        self._move(position)
                else:
                    if self._spotlight.active and (
                        not self._armed or self._tool is AnnotationTool.SPOTLIGHT
                    ):
                        self._spotlight.touch_up(float(position.x()), float(position.y()))
                    else:
                        self._finish(position)
                        if self._touch_session:
                            self.touch_stroke_finished.emit()
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._cancel_gesture()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:
        self._cancel_gesture()
        super().focusOutEvent(event)

    def hideEvent(self, event) -> None:
        self._cancel_gesture()
        self._follow_timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self._follow_timer.stop()
        super().closeEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_follow_timer()

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self._cancel_gesture()
        super().changeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._spot_sprite_key = None
        self._spot_sprite = None
        self.update()

    def _color(self, key: str, alpha: float = 1.0) -> QColor:
        color = QColor(self._colors.get(key, self._colors.get("red", "")))
        if not color.isValid():
            color = QColor(255, 255, 255)
            color.setAlphaF(0.6)
        color.setAlphaF(max(0.0, min(1.0, color.alphaF() * alpha)))
        return color

    def _ensure_spotlight_sprite(self, radius_px: float, feather_px: float) -> tuple[QImage, float]:
        """Build or reuse cached pre-rendered cutout mask QImage at current DPR."""
        dpr = max(1.0, float(self.devicePixelRatioF()))
        half_log = math.ceil(radius_px + feather_px + 4.0)
        side_dev = max(8, int(math.ceil(2.0 * half_log * dpr)))
        r_dev_key = int(round(radius_px * dpr * 2.0))
        f_dev_key = int(round(feather_px * dpr * 2.0))
        key = (
            side_dev,
            r_dev_key,
            f_dev_key,
            self._spot_dim_rgb.red(),
            self._spot_dim_rgb.green(),
            self._spot_dim_rgb.blue(),
        )
        if self._spot_sprite is not None and self._spot_sprite_key == key:
            return self._spot_sprite, float(half_log)

        img = QImage(side_dev, side_dev, QImage.Format.Format_ARGB32_Premultiplied)
        opaque_dim = QColor(
            self._spot_dim_rgb.red(),
            self._spot_dim_rgb.green(),
            self._spot_dim_rgb.blue(),
            255,
        )
        img.fill(opaque_dim)

        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        p.setPen(Qt.PenStyle.NoPen)

        cx_dev = side_dev * 0.5
        cy_dev = side_dev * 0.5
        r_dev = radius_px * dpr
        f_dev = feather_px * dpr

        if f_dev <= 0.5:
            p.setBrush(QColor(0, 0, 0, 255))
            p.drawEllipse(QPointF(cx_dev, cy_dev), r_dev, r_dev)
        else:
            r_outer = max(1.0, r_dev + f_dev * 0.5)
            r_inner = max(0.0, r_dev - f_dev * 0.5)
            inner_stop = max(0.0, min(0.98, r_inner / r_outer))
            mid_stop = inner_stop + (1.0 - inner_stop) * 0.5
            grad = QRadialGradient(QPointF(cx_dev, cy_dev), r_outer)
            grad.setColorAt(0.0, QColor(0, 0, 0, 255))
            grad.setColorAt(inner_stop, QColor(0, 0, 0, 255))
            grad.setColorAt(mid_stop, QColor(0, 0, 0, 128))
            grad.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setBrush(grad)
            p.drawEllipse(QPointF(cx_dev, cy_dev), r_outer, r_outer)
        p.end()

        img.setDevicePixelRatio(dpr)
        self._spot_sprite_key = key
        self._spot_sprite = img
        return img, float(half_log)

    def _paint_spotlight(self, painter: QPainter) -> None:
        envelope = self._spotlight.opacity(reduced_motion=self._reduced_motion)
        if envelope <= 0.005:
            return
        cfg = self._spotlight.config
        dim_opacity = max(0.0, min(1.0, (cfg.dim_pct / 100.0) * envelope))
        if dim_opacity <= 0.005:
            return

        w = float(max(1, self.width()))
        h = float(max(1, self.height()))
        raw_centre = self._spotlight.centre or (w * 0.5, h * 0.5)
        cx, cy = clamp_spotlight_centre(raw_centre, w, h)
        r_px = spotlight_radius_px(w, h, cfg.radius_pct)
        sprite, half_log = self._ensure_spotlight_sprite(r_px, float(cfg.feather_px))

        # Work on the device-pixel grid: at fractional scaling (125 %, 150 %) logical
        # coordinates land between device pixels, and antialiased strip edges plus a
        # rescaled sprite left a visible 1px bright box around the cutout.
        dpr = max(1.0, float(self.devicePixelRatioF()))
        side_log = sprite.width() / dpr  # sprite is drawn 1:1 in device pixels

        def snap(v: float) -> float:
            return math.floor(v * dpr + 0.5) / dpr

        sx0 = snap(cx - side_log * 0.5)
        sy0 = snap(cy - side_log * 0.5)
        sx1 = sx0 + side_log
        sy1 = sy0 + side_log

        opaque_dim = QColor(
            self._spot_dim_rgb.red(),
            self._spot_dim_rgb.green(),
            self._spot_dim_rgb.blue(),
            255,
        )

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.setOpacity(dim_opacity)
        # Paint 4 non-overlapping dim strips surrounding the sprite square, plus the sprite itself.
        top_h = max(0.0, min(h, sy0))
        if top_h > 0.0:
            painter.fillRect(QRectF(0.0, 0.0, w, top_h), opaque_dim)

        bot_y = max(0.0, min(h, sy1))
        if bot_y < h:
            painter.fillRect(QRectF(0.0, bot_y, w, h - bot_y), opaque_dim)

        mid_y0 = top_h
        mid_h = max(0.0, bot_y - mid_y0)
        if mid_h > 0.0:
            left_w = max(0.0, min(w, sx0))
            if left_w > 0.0:
                painter.fillRect(QRectF(0.0, mid_y0, left_w, mid_h), opaque_dim)
            right_x = max(0.0, min(w, sx1))
            if right_x < w:
                painter.fillRect(QRectF(right_x, mid_y0, w - right_x, mid_h), opaque_dim)

        painter.drawImage(QPointF(sx0, sy0), sprite)
        painter.restore()

        if cfg.ring:
            painter.save()
            ring_col = QColor(self._spot_ring_color)
            ring_col.setAlphaF(max(0.0, min(1.0, self._spot_ring_alpha * envelope)))
            ring_pen = QPen(ring_col)
            ring_pen.setWidthF(self._spot_ring_width_px)
            painter.setPen(ring_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(cx, cy), r_px, r_px)
            painter.restore()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Spec C24.5.3 paint order: dim mask + cutout -> halo ring -> drawn marks -> stroke preview.
        if self._spotlight.should_render(reduced_motion=self._reduced_motion):
            self._paint_spotlight(painter)
        clip = QRectF(event.rect())
        for mark in self._store.marks(self._pane):
            if mark.bounds is None and not self._mark_box(mark).intersects(clip):
                continue
            a = self._store.alpha(mark)
            self._paint_mark(painter, mark, a * a * (3.0 - 2.0 * a))  # smoothstep fade-out
        if self._press is not None and (self._live_path is not None or self._tool in SHAPE_TOOLS):
            self._paint_preview(painter)
        painter.end()

    # -- the same ink on the projector's own drawing of the code (ui/projector_code.py) --------

    def _live_box(self) -> Optional[QRectF]:
        """Where the stroke being drawn right now is, or None."""
        if self._press is None:
            return None
        pts = self._live_points or [self._point(self._press), self._point(self._current or self._press)]
        xs, ys = [x for x, _ in pts], [y for _, y in pts]
        return QRectF(min(xs), min(ys), max(1.0, max(xs) - min(xs)), max(1.0, max(ys) - min(ys)))

    def is_changing(self) -> bool:
        """True while something here still moves or fades, or there is ink that may be removed."""
        return self._press is not None or self.mark_count() > 0 or self._last_painted_marks > 0 or (
            self._spotlight.active or self._spotlight.is_animating(reduced_motion=self._reduced_motion)
        )

    def focus_point(self) -> Optional[QPointF]:
        """What the lecturer points at: the stroke in progress, the Spotlight, or the newest mark."""
        live = self._live_box()
        if live is not None:
            return live.center()
        spot = self.spotlight_on_screen()
        if spot is not None:
            return QPointF(*spot[0])
        marks = self._store.marks(self._pane)
        return self._mark_box(marks[-1]).center() if marks else None

    def spotlight_on_screen(self) -> Optional[tuple[tuple[float, float], float, float, QColor]]:
        """The Spotlight as (centre, radius, feather, dim colour), or None when it is off."""
        if not self._spotlight.should_render(reduced_motion=self._reduced_motion):
            return None
        cfg = self._spotlight.config
        opacity = cfg.dim_pct / 100.0 * self._spotlight.opacity(reduced_motion=self._reduced_motion)
        if opacity <= 0.005:
            return None
        w, h = float(max(1, self.width())), float(max(1, self.height()))
        centre = clamp_spotlight_centre(self._spotlight.centre or (w / 2, h / 2), w, h)
        dim = QColor(self._spot_dim_rgb)
        dim.setAlphaF(max(0.0, min(1.0, opacity)))
        return centre, spotlight_radius_px(w, h, cfg.radius_pct), float(cfg.feather_px), dim

    def paint_marks_placed(self, painter: QPainter, place: Callable[[QRectF], QTransform]) -> None:
        """Draw every mark through ``place(box)``, which says where a mark goes on another surface."""
        marks = self._store.marks(self._pane)
        self._last_painted_marks = len(marks)
        for mark in marks:
            a = self._store.alpha(mark)
            painter.save()
            painter.setTransform(place(self._bare_box(mark)), True)
            self._paint_mark(painter, mark, a * a * (3.0 - 2.0 * a))
            painter.restore()
        live = self._live_box()
        if live is not None:
            painter.save()
            painter.setTransform(place(live), True)
            self._paint_preview(painter)
            painter.restore()

    def _bare_box(self, mark: Mark) -> QRectF:
        """The mark's own extent, without the room kept for its pen and halo."""
        drawn = self._remapped(mark)
        if drawn.bounds is not None:
            return QRectF(*drawn.bounds)
        xs, ys = [x for x, _ in drawn.points], [y for _, y in drawn.points]
        return QRectF(min(xs), min(ys), max(1.0, max(xs) - min(xs)), max(1.0, max(ys) - min(ys)))

    def _stroke_pen(self, color: QColor, width: float, *, dash: bool = False) -> QPen:
        pen = QPen(color)
        pen.setWidthF(width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        if dash:
            pen.setDashPattern(list(self._green_dash))
        return pen

    def _dark_surface(self) -> bool:
        return self.palette().color(self.backgroundRole()).lightness() < 110

    def _brush_color(self, key: str, alpha: float) -> QColor:
        color = self._color(key, alpha)
        if _brush_is_marker(key):
            factor = MARKER_ALPHA_DARK if self._dark_surface() else MARKER_ALPHA
        else:
            factor = PEN_ALPHA
        color.setAlphaF(color.alphaF() * factor)
        return color

    def _marker_mode(self, painter: QPainter, key: str) -> None:
        """A real highlighter: Screen on dark code (stays bright), Multiply on light."""
        if _brush_is_marker(key):
            painter.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_Screen
                if self._dark_surface()
                else QPainter.CompositionMode.CompositionMode_Multiply
            )
        else:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    def _paint_mark(self, painter: QPainter, mark: Mark, alpha: float) -> None:
        if alpha <= 0.0:
            return
        if mark.tool in SHAPE_TOOLS:
            drawn = self._remapped(mark)
            self._paint_shape(painter, mark.tool, drawn.points[0], drawn.points[-1], mark.color, mark.width, alpha)
            return
        if mark.bounds is not None:
            # Legacy circle marks (older saved state / API callers).
            current_rect = self._logical_rect()
            drawn = remap_mark(mark, self._mark_rects.get(mark.id, current_rect), current_rect)
            painter.setPen(self._stroke_pen(self._color(mark.color, alpha), mark.width, dash=mark.dash))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(*drawn.bounds))
            return
        if mark.halo and self._halo_px > 0:
            painter.setPen(self._stroke_pen(self._halo_color(alpha), mark.width + 2.0 * self._halo_px))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self._cached_path(mark))
        painter.setPen(self._stroke_pen(self._brush_color(mark.color, alpha), mark.width))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        self._marker_mode(painter, mark.color)
        painter.drawPath(self._cached_path(mark))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    def _paint_shape(self, painter: QPainter, tool, start, end, color_key: str, width: float, alpha: float) -> None:
        """P2-14: rounded highlight box (stroke + faint fill) or arrow with a filled head."""
        color = self._color(color_key, alpha)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if tool is AnnotationTool.BOX:
            fill = QColor(color)
            fill.setAlphaF(color.alphaF() * 0.14)
            painter.setPen(self._stroke_pen(color, width))
            painter.setBrush(fill)
            x1, y1 = start
            x2, y2 = end
            rect = QRectF(min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
            radius = min(8.0, rect.width() / 4.0, rect.height() / 4.0)
            painter.drawRoundedRect(rect, radius, radius)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            return
        head = max(12.0, width * 4.0)
        left, right = arrow_head(start, end, head)
        if self._halo_px > 0:
            painter.setPen(self._stroke_pen(self._halo_color(alpha), width + 2.0 * self._halo_px))
            painter.drawLine(QPointF(*start), QPointF(*end))
        painter.setPen(self._stroke_pen(color, width))
        painter.drawLine(QPointF(*start), QPointF(*end))
        painter.setBrush(color)
        painter.drawPolygon([QPointF(*end), QPointF(*left), QPointF(*right)])
        painter.setBrush(Qt.BrushStyle.NoBrush)

    # -- P2-14 pin marks --------------------------------------------------------

    def marks_fade(self) -> bool:
        """False when the mark duration is Hold: marks already stay until cleared."""
        return self._duration is not None

    def pin_last_mark(self) -> Optional[bool]:
        """Pin (or unpin) the newest mark. Returns the new pinned state, or None if no marks."""
        mark_id = self._store.last_mark_id(self._pane)
        if mark_id is None:
            return None
        pinned = not self._store.is_pinned(mark_id)
        self._store.pin(mark_id, pinned, duration_s=self._duration)
        self.update()
        return pinned

    def undo_last_mark(self) -> bool:
        """Remove the newest mark on this pane (the ribbon's annotation Undo)."""
        mark_id = self._store.last_mark_id(self._pane)
        if mark_id is None:
            return False
        removed = self._store.remove(mark_id)
        self.update()
        return removed

    def newest_mark_created(self) -> Optional[float]:
        marks = self._store.marks(self._pane)
        return marks[-1].created if marks else None

    def _paint_preview(self, painter: QPainter) -> None:
        if self._tool in SHAPE_TOOLS and self._press is not None and self._current is not None:
            self._paint_shape(
                painter, self._tool,
                (float(self._press.x()), float(self._press.y())),
                (float(self._current.x()), float(self._current.y())),
                self._brush, max(3.0, self._mark_width_px), 1.0,
            )
            return
        if self._live_path is None:
            return
        painter.setPen(self._stroke_pen(self._brush_color(self._brush, 1.0), self._live_width()))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        self._marker_mode(painter, self._brush)
        painter.drawPath(self._live_path)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
