"""Unified Qt motion system for ReplSlide v2.5.0.

All curves, durations, reduced-motion checks, theme-switch suppression, and
reusable interruptible animation recipes live here.
"""
from __future__ import annotations

import math
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QColorDialog,
    QDialog,
    QFileDialog,
    QFontDialog,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from theme.tokens import ThemeTokens

_REDUCED_MOTION_PROVIDER: Callable[[], bool] = lambda: False
_TOUCH_MODE_PROVIDER: Callable[[], bool] = lambda: False
_SUPPRESS_DEPTH = 0
_TOKEN_CACHE: Optional[ThemeTokens] = None


def set_tokens(tokens: ThemeTokens) -> None:
    """Optionally inject the active ThemeTokens instance."""
    global _TOKEN_CACHE
    _TOKEN_CACHE = tokens


def _tokens() -> ThemeTokens:
    global _TOKEN_CACHE
    if _TOKEN_CACHE is None:
        import sys

        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
        _TOKEN_CACHE = ThemeTokens.load(root / "design" / "design_tokens.json")
    return _TOKEN_CACHE


def set_reduced_motion_provider(provider: Callable[[], bool]) -> None:
    """Register the live reduced-motion callback (typically DisplayManager.reduced_motion)."""
    global _REDUCED_MOTION_PROVIDER
    _REDUCED_MOTION_PROVIDER = provider


def is_reduced_motion() -> bool:
    """Return True when OS / DisplayManager reduced-motion mode is active."""
    try:
        return bool(_REDUCED_MOTION_PROVIDER())
    except Exception:
        return False


def set_touch_mode_provider(provider: Callable[[], bool]) -> None:
    """Register the live touch-friendly callback (appearance.touch_friendly)."""
    global _TOUCH_MODE_PROVIDER
    _TOUCH_MODE_PROVIDER = provider


def is_touch_mode() -> bool:
    """Return True when touch-friendly mode is active (disables hover motion)."""
    try:
        return bool(_TOUCH_MODE_PROVIDER())
    except Exception:
        return False


def is_motion_suppressed() -> bool:
    """Return True while theme switches or other bulk updates suppress motion."""
    return _SUPPRESS_DEPTH > 0


@contextmanager
def suppress_motion() -> Iterator[None]:
    """Suppress all motion durations to 0 for the duration of the block."""
    global _SUPPRESS_DEPTH
    _SUPPRESS_DEPTH += 1
    try:
        yield
    finally:
        _SUPPRESS_DEPTH = max(0, _SUPPRESS_DEPTH - 1)


def token_ms(name: str) -> int:
    """Read an integer value from design_tokens.json -> motion_ms."""
    return int(_tokens().motion_ms(name))


def exit_ms(ms: int) -> int:
    """Exits run ~20% faster than entrances."""
    return max(0, int(round(max(0, int(ms)) * 0.8)))


def duration_for(
    token: str,
    *,
    exiting: bool = False,
    allow_reduced_opacity: bool = False,
) -> int:
    """Resolve a token duration with suppression, reduced-motion, and exit scaling."""
    if is_motion_suppressed():
        return 0
    if is_reduced_motion():
        if allow_reduced_opacity:
            return min(100, max(0, token_ms("reduced-fade")))
        return 0
    ms = max(0, token_ms(token))
    return exit_ms(ms) if exiting else ms


def motion_duration(ms: int) -> int:
    """Return 0 when reduced motion or suppression is active, else ``ms``."""
    if is_motion_suppressed() or is_reduced_motion():
        return 0
    return max(0, int(ms))


def press_scale() -> float:
    """Shared subtle press scale (0.97 from design_tokens.json -> press-scale-pct)."""
    return max(0.85, min(1.0, token_ms("press-scale-pct") / 100.0))


def _bezier(c1: tuple[float, float], c2: tuple[float, float], fallback: QEasingCurve.Type) -> QEasingCurve:
    try:
        curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
        curve.addCubicBezierSegment(QPointF(c1[0], c1[1]), QPointF(c2[0], c2[1]), QPointF(1.0, 1.0))
        mid = curve.valueForProgress(0.5)
        if not (0.0 <= mid <= 1.0) or abs(curve.valueForProgress(1.0) - 1.0) > 1e-3:
            return QEasingCurve(fallback)
        return curve
    except Exception:
        return QEasingCurve(fallback)


def ease_out() -> QEasingCurve:
    """cubic-bezier(0.23, 1, 0.32, 1) for entrances and exits."""
    return _bezier((0.23, 1.0), (0.32, 1.0), QEasingCurve.Type.OutQuint)


def ease_in_out() -> QEasingCurve:
    """cubic-bezier(0.77, 0, 0.175, 1) for things moving across the screen."""
    return _bezier((0.77, 0.0), (0.175, 1.0), QEasingCurve.Type.InOutQuart)


def ease_drawer() -> QEasingCurve:
    """cubic-bezier(0.32, 0.72, 0, 1) for sheets, toasts, and drawers."""
    return _bezier((0.32, 0.72), (0.0, 1.0), QEasingCurve.Type.OutCubic)


def curve_for(name: str) -> QEasingCurve:
    if name == "in_out":
        return ease_in_out()
    if name == "drawer":
        return ease_drawer()
    return ease_out()


def _theme_color(key: str, alpha: int = 255) -> QColor:
    from ui import chrome

    raw = chrome.current_colors().get(key, "")
    col = QColor(raw) if raw else QColor(152, 163, 188)
    if not col.isValid():
        col = QColor(152, 163, 188)
    if alpha < 255:
        col.setAlpha(alpha)
    return col


def apply_tabular_digits(label: QLabel) -> None:
    """Keep ticking numeric labels from shifting width horizontally."""
    f = QFont(label.font())
    try:
        f.setFeature(QFont.Tag(b"tnum"), 1)
    except Exception:
        pass
    label.setFont(f)
    label.setProperty("tabularDigits", True)


def _anim_cache(owner: QObject) -> dict[str, Any]:
    cache = getattr(owner, "_motion_anims", None)
    if cache is None:
        cache = {}
        setattr(owner, "_motion_anims", cache)
    return cache


def _replace_finished_handler(anim: QObject, cache: dict[str, Any], key: str, cb: Optional[Callable[[], None]]) -> None:
    prev_slot = cache.get(f"{key}__cb")
    if prev_slot is not None:
        try:
            anim.finished.disconnect(prev_slot)  # type: ignore[attr-defined]
        except (RuntimeError, TypeError):
            pass
        cache.pop(f"{key}__cb", None)
    if cb is not None:
        def _once() -> None:
            cache.pop(f"{key}__cb", None)
            try:
                anim.finished.disconnect(_once)  # type: ignore[attr-defined]
            except (RuntimeError, TypeError):
                pass
            cb()

        cache[f"{key}__cb"] = _once
        anim.finished.connect(_once)  # type: ignore[attr-defined]


def retarget_property(
    widget: QWidget,
    prop: bytes,
    target: Any,
    *,
    token: str = "dur-fast",
    curve: str = "out",
    exiting: bool = False,
    allow_reduced_opacity: bool = False,
    start_if_stopped: Any = None,
    cache_key: Optional[str] = None,
    on_finished: Optional[Callable[[], None]] = None,
) -> QPropertyAnimation:
    """Reuse one QPropertyAnimation per widget/property and retarget interruptibly."""
    key = cache_key or f"prop:{prop.decode('ascii', errors='ignore')}"
    cache = _anim_cache(widget)
    anim = cache.get(key)
    if not isinstance(anim, QPropertyAnimation):
        anim = QPropertyAnimation(widget, prop, widget)
        cache[key] = anim

    was_running = anim.state() == QPropertyAnimation.State.Running
    if was_running:
        current = anim.currentValue()
        anim.stop()
    else:
        current = start_if_stopped if start_if_stopped is not None else widget.property(prop.decode("ascii", errors="ignore"))

    _replace_finished_handler(anim, cache, key, on_finished)
    dur = duration_for(token, exiting=exiting, allow_reduced_opacity=allow_reduced_opacity)
    if dur <= 0:
        widget.setProperty(prop.decode("ascii", errors="ignore"), target)
        if on_finished is not None:
            _replace_finished_handler(anim, cache, key, None)
            on_finished()
        return anim

    anim.setDuration(dur)
    anim.setEasingCurve(curve_for(curve))
    anim.setStartValue(current)
    anim.setEndValue(target)
    anim.start()
    return anim


def retarget_variant(
    owner: QObject,
    key: str,
    start: Any,
    end: Any,
    *,
    token: str = "dur-fast",
    curve: str = "out",
    exiting: bool = False,
    on_value: Callable[[Any], None],
    on_finished: Optional[Callable[[], None]] = None,
) -> QVariantAnimation:
    """Reuse one QVariantAnimation per owner/key and retarget from current value."""
    cache = _anim_cache(owner)
    anim = cache.get(key)
    if not isinstance(anim, QVariantAnimation):
        anim = QVariantAnimation(owner)
        cache[key] = anim

    prev_val = cache.get(f"{key}__val_cb")
    if prev_val is not None:
        try:
            anim.valueChanged.disconnect(prev_val)
        except (RuntimeError, TypeError):
            pass
    cache[f"{key}__val_cb"] = on_value
    anim.valueChanged.connect(on_value)

    was_running = anim.state() == QVariantAnimation.State.Running
    actual_start = anim.currentValue() if was_running else start
    anim.stop()

    def _finish_and_detach() -> None:
        val_cb = cache.pop(f"{key}__val_cb", None)
        if val_cb is not None:
            try:
                anim.valueChanged.disconnect(val_cb)
            except (RuntimeError, TypeError):
                pass
        if on_finished is not None:
            on_finished()

    _replace_finished_handler(anim, cache, key, _finish_and_detach)

    dur = duration_for(token, exiting=exiting)
    if dur <= 0:
        on_value(end)
        _replace_finished_handler(anim, cache, key, None)
        _finish_and_detach()
        return anim

    anim.setDuration(dur)
    anim.setEasingCurve(curve_for(curve))
    anim.setStartValue(actual_start)
    anim.setEndValue(end)
    anim.start()
    return anim


_SKIP_DIALOG_TYPES = (QMessageBox, QFileDialog, QInputDialog, QColorDialog, QFontDialog)


_POPUP_CLASSES = ("QComboBoxPrivateContainer", "QTipLabel")


def _round_popup(window: QWidget) -> None:
    """Without this Windows paints the corners outside a rounded menu, and a square shadow."""
    if window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground) or window.isVisible():
        return
    window.setWindowFlags(
        window.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
    )
    window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)


class _DialogMotionFilter(QObject):
    """Global event filter giving every non-instant QDialog a smooth fade + 8 px rise,
    and every menu and drop-down list a window that can show round corners."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Polish and isinstance(watched, QWidget) and watched.isWindow():
            if isinstance(watched, QMenu) or watched.metaObject().className() in _POPUP_CLASSES:
                _round_popup(watched)
            return False
        if event.type() == QEvent.Type.Show and isinstance(watched, QDialog):
            if (
                not isinstance(watched, _SKIP_DIALOG_TYPES)
                and not bool(watched.property("instantOpen"))
                and not bool(watched.property("noOpenMotion"))
            ):
                animate_dialog_open(watched)
        elif event.type() == QEvent.Type.Hide and isinstance(watched, QDialog):
            watched.setProperty("_motion_opened_once", False)
            for attr in ("_dialog_open_op_anim", "_dialog_open_pos_anim"):
                anim = getattr(watched, attr, None)
                if anim is not None:
                    try:
                        anim.stop()
                        anim.deleteLater()
                    except RuntimeError:
                        pass
                    try:
                        delattr(watched, attr)
                    except AttributeError:
                        pass
        return False


def install_app_motion(app: Optional[QApplication]) -> None:
    """Install the singleton global dialog-open motion filter on ``app``."""
    if app is None:
        return
    if getattr(app, "_replslide_motion_filter", None) is not None:
        return
    filt = _DialogMotionFilter(app)
    app._replslide_motion_filter = filt  # type: ignore[attr-defined]
    app.installEventFilter(filt)


def animate_dialog_open(dialog: QDialog) -> None:
    """Opacity 0 -> 1 + 8 px rise (dur-base, ease-out). Reduced motion: opacity only."""
    if bool(dialog.property("instantOpen")) or bool(dialog.property("noOpenMotion")):
        return
    if bool(dialog.property("_motion_opened_once")):
        return
    dialog.setProperty("_motion_opened_once", True)
    if dialog.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen) or is_motion_suppressed():
        dialog.setWindowOpacity(1.0)
        return

    reduced = is_reduced_motion()
    op_dur = duration_for("dur-base", allow_reduced_opacity=True)
    if op_dur <= 0:
        dialog.setWindowOpacity(1.0)
        return

    op_anim = getattr(dialog, "_dialog_open_op_anim", None)
    if not isinstance(op_anim, QPropertyAnimation):
        op_anim = QPropertyAnimation(dialog, b"windowOpacity", dialog)
        dialog._dialog_open_op_anim = op_anim  # type: ignore[attr-defined]
    op_anim.stop()
    op_anim.setDuration(op_dur)
    op_anim.setEasingCurve(ease_out())
    op_anim.setStartValue(0.0)
    op_anim.setEndValue(1.0)
    dialog.setWindowOpacity(0.0)
    op_anim.start()

    if not reduced:
        pos_dur = duration_for("dur-base")
        if pos_dur > 0:
            end_pos = dialog.pos()
            start_pos = QPoint(end_pos.x(), end_pos.y() + 8)
            pos_anim = getattr(dialog, "_dialog_open_pos_anim", None)
            if not isinstance(pos_anim, QPropertyAnimation):
                pos_anim = QPropertyAnimation(dialog, b"pos", dialog)
                dialog._dialog_open_pos_anim = pos_anim  # type: ignore[attr-defined]
            pos_anim.stop()
            pos_anim.setDuration(pos_dur)
            pos_anim.setEasingCurve(ease_out())
            pos_anim.setStartValue(start_pos)
            pos_anim.setEndValue(end_pos)
            dialog.move(start_pos)
            pos_anim.start()


def animate_icon_swap(
    button: QAbstractButton,
    icon_name: str,
    *,
    role: str = "muted",
    size: int = 16,
    animate: bool = True,
) -> None:
    """Swap a button icon and scale 0.8 -> 1.0 over dur-fast (instant if reduced/suppressed)."""
    from ui import chrome

    if button.property("boundIconName"):
        chrome.set_icon_name(button, icon_name)
    else:
        chrome.bind_icon(button, icon_name, role=role, size=size)

    base_size = QSize(button.iconSize())  # binding the icon set it, with room before any text
    dur = duration_for("dur-fast") if animate else 0
    if dur <= 0:
        button.setIconSize(base_size)
        return

    anim = getattr(button, "_icon_swap_anim", None)
    if not isinstance(anim, QVariantAnimation):
        anim = QVariantAnimation(button)

        def _apply(val: object, btn: QAbstractButton = button, base: QSize = base_size) -> None:
            try:
                s = float(val)
                w = max(8, int(round(base.width() * s)))
                h = max(8, int(round(base.height() * s)))
                btn.setIconSize(QSize(w, h))
            except RuntimeError:
                return

        anim.valueChanged.connect(_apply)
        button._icon_swap_anim = anim  # type: ignore[attr-defined]

    anim.stop()
    anim.setDuration(dur)
    anim.setEasingCurve(ease_out())
    anim.setStartValue(0.8)
    anim.setEndValue(1.0)
    anim.start()


class _SlideOverlay(QWidget):
    """Temporary visual overlay that slides new page pixmap in without altering layout."""

    def __init__(self, parent: QWidget, prev_pix: QPixmap, next_pix: QPixmap, direction: int) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)
        self.setGeometry(parent.rect())
        self._prev = prev_pix
        self._next = next_pix
        self._dir = 1 if direction >= 0 else -1
        self._t = 0.0
        self.show()
        self.raise_()

    def set_progress(self, t: float) -> None:
        self._t = max(0.0, min(1.0, float(t)))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        w = self.width()
        dx = int(round(w * self._t)) * (-self._dir)
        p.drawPixmap(dx, 0, self._prev)
        p.drawPixmap(dx + (w * self._dir), 0, self._next)
        p.end()


def animate_stack_slide(stack: QStackedWidget, target_index: int, *, direction: int = 1) -> None:
    """Switch QStackedWidget page immediately, sliding visually in the travel direction."""
    if target_index < 0 or target_index >= stack.count():
        return
    if target_index == stack.currentIndex():
        return

    dur = duration_for("dur-base")
    can_slide = dur > 0 and stack.isVisible() and stack.width() > 20 and stack.height() > 20
    if not can_slide or stack.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
        stack.setCurrentIndex(target_index)
        return

    old_overlay = getattr(stack, "_slide_overlay", None)
    if old_overlay is not None:
        old_overlay.hide()
        old_overlay.deleteLater()
        stack._slide_overlay = None  # type: ignore[attr-defined]

    prev_pix = stack.grab()
    stack.setCurrentIndex(target_index)
    next_pix = stack.grab()

    overlay = _SlideOverlay(stack, prev_pix, next_pix, direction)
    stack._slide_overlay = overlay  # type: ignore[attr-defined]

    def _tick(v: object) -> None:
        try:
            overlay.set_progress(float(v))
        except RuntimeError:
            return

    def _done() -> None:
        ov = getattr(stack, "_slide_overlay", None)
        if ov is overlay:
            stack._slide_overlay = None  # type: ignore[attr-defined]
        try:
            overlay.hide()
            overlay.deleteLater()
        except RuntimeError:
            return

    retarget_variant(
        stack,
        "stack_slide",
        0.0,
        1.0,
        token="dur-base",
        curve="in_out",
        on_value=_tick,
        on_finished=_done,
    )


class _PulseOverlay(QWidget):
    """Single non-looping translucent pulse ring painted over a small chip."""

    def __init__(self, target: QWidget) -> None:
        super().__init__(target)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setGeometry(target.rect())
        self._t = 0.0
        self.show()
        self.raise_()

    def set_progress(self, t: float) -> None:
        self._t = max(0.0, min(1.0, float(t)))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        alpha = int(round(120 * math.sin(math.pi * self._t)))
        if alpha <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = _theme_color("success", alpha)
        p.setBrush(col)
        p.setPen(QPen(_theme_color("success", min(200, alpha + 40)), 1.5))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75), 6.0, 6.0)
        p.end()


def pulse_widget_once(widget: QWidget) -> None:
    """Play a single non-looping success pulse overlay on a small chip."""
    dur = duration_for("dur-base")
    if dur <= 0 or not widget.isVisible():
        return
    old = getattr(widget, "_pulse_overlay", None)
    if old is not None:
        old.hide()
        old.deleteLater()
        widget._pulse_overlay = None  # type: ignore[attr-defined]
    ov = _PulseOverlay(widget)
    widget._pulse_overlay = ov  # type: ignore[attr-defined]

    def _done() -> None:
        if getattr(widget, "_pulse_overlay", None) is ov:
            widget._pulse_overlay = None  # type: ignore[attr-defined]
        ov.hide()
        ov.deleteLater()

    def _tick(v: object) -> None:
        try:
            ov.set_progress(float(v))
        except RuntimeError:
            return

    retarget_variant(
        widget,
        "pulse_once",
        0.0,
        1.0,
        token="dur-base",
        curve="out",
        on_value=_tick,
        on_finished=_done,
    )


def shake_widget_once(widget: QWidget, *, amplitude_px: float = 6.0) -> None:
    """Run one non-looping ±6 px horizontal shake (350 ms) without shifting layout pos.

    If ``widget`` exposes a ``shakeOffset`` Qt Property, it is driven directly;
    otherwise a transient ``shakeOffset`` dynamic property is animated.
    """
    dur = duration_for("shake")
    if dur <= 0:
        if hasattr(widget, "set_shake_offset"):
            widget.set_shake_offset(0.0)
        return

    anim = getattr(widget, "_shake_anim", None)
    if not isinstance(anim, QVariantAnimation):
        anim = QVariantAnimation(widget)

        def _apply(val: object, w: QWidget = widget) -> None:
            try:
                t = float(val)
                offset = 0.0 if t >= 1.0 else amplitude_px * math.sin(t * 7.0 * math.pi) * (1.0 - 0.35 * t)
                if hasattr(w, "set_shake_offset"):
                    w.set_shake_offset(offset)
                else:
                    w.setProperty("shakeOffset", offset)
                    w.update()
            except RuntimeError:
                return

        anim.valueChanged.connect(_apply)
        widget._shake_anim = anim  # type: ignore[attr-defined]

    anim.stop()
    anim.setLoopCount(1)
    anim.setDuration(dur)
    anim.setEasingCurve(ease_out())
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.start()


class SuccessCheckBadge(QWidget):
    """Small checkmark badge that draws its stroke on once when a run succeeds."""

    def __init__(self, parent: Optional[QWidget] = None, *, size: int = 16) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._progress = 0.0
        self.setAccessibleName("Run succeeded")
        self._anim = QVariantAnimation(self)
        self._anim.setLoopCount(1)
        self._anim.setEasingCurve(ease_out())
        self._anim.valueChanged.connect(self._on_tick)
        self.hide()

    def _on_tick(self, value: object) -> None:
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    def progress(self) -> float:
        return self._progress

    def play(self) -> None:
        self.show()
        self._anim.stop()
        dur = duration_for("dur-base")
        if dur <= 0:
            self._progress = 1.0
            self.update()
            return
        self._progress = 0.0
        self._anim.setLoopCount(1)
        self._anim.setDuration(dur)
        self._anim.setEasingCurve(ease_out())
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def reset(self) -> None:
        self._anim.stop()
        self._progress = 0.0
        self.hide()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._progress <= 0.0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        p1 = QPointF(w * 0.18, h * 0.54)
        p2 = QPointF(w * 0.42, h * 0.78)
        p3 = QPointF(w * 0.84, h * 0.26)
        len1 = math.hypot(p2.x() - p1.x(), p2.y() - p1.y())
        len2 = math.hypot(p3.x() - p2.x(), p3.y() - p2.y())
        total = max(1e-3, len1 + len2)
        draw_len = total * self._progress

        path = QPainterPath(p1)
        if draw_len <= len1:
            frac = draw_len / max(1e-3, len1)
            path.lineTo(QPointF(p1.x() + (p2.x() - p1.x()) * frac, p1.y() + (p2.y() - p1.y()) * frac))
        else:
            path.lineTo(p2)
            frac = min(1.0, (draw_len - len1) / max(1e-3, len2))
            path.lineTo(QPointF(p2.x() + (p3.x() - p2.x()) * frac, p2.y() + (p3.y() - p2.y()) * frac))

        pen = QPen(_theme_color("success"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPath(path)
        p.end()


class ShimmerLabel(QLabel):
    """QLabel that paints a moving gradient sweep across text for 'AI is working…' states."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self._shimmering = False
        self._phase = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setLoopCount(-1)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._on_phase)

    def _on_phase(self, value: object) -> None:
        self._phase = float(value)
        self.update()

    def is_shimmer_running(self) -> bool:
        return self._shimmering and self._anim.state() == QVariantAnimation.State.Running

    def set_shimmering(self, on: bool) -> None:
        self._shimmering = bool(on)
        self._anim.stop()
        if not self._shimmering:
            self.update()
            return
        dur = duration_for("shimmer")
        if dur <= 0:
            self.update()
            return
        self._anim.setDuration(dur)
        self._anim.start()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self.is_shimmer_running() or not self.text():
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setFont(self.font())
        w = max(1.0, float(self.width()))
        center = (self._phase * 1.6 - 0.3) * w
        band = max(48.0, w * 0.28)
        grad = QLinearGradient(center - band, 0.0, center + band, 0.0)
        muted = _theme_color("text-muted")
        bright = _theme_color("text")
        grad.setColorAt(0.0, muted)
        grad.setColorAt(0.5, bright)
        grad.setColorAt(1.0, muted)
        p.setPen(QPen(grad, 0))
        flags = int(self.alignment()) | (int(Qt.TextFlag.TextWordWrap) if self.wordWrap() else 0)
        p.drawText(self.contentsRect(), flags, self.text())
        p.end()


class _SkeletonBars(QWidget):
    """Lightweight shimmer skeleton rows drawn with theme tokens."""

    def __init__(self, parent: QWidget, *, rows: int = 3) -> None:
        super().__init__(parent)
        self._rows = max(1, int(rows))
        self._phase = 0.0
        self.setMinimumHeight(self._rows * 22 + 8)
        self._anim = QVariantAnimation(self)
        self._anim.setLoopCount(-1)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._on_tick)

    def _on_tick(self, value: object) -> None:
        self._phase = float(value)
        self.update()

    def start(self) -> None:
        self._anim.stop()
        dur = duration_for("shimmer")
        if dur <= 0:
            self.update()
            return
        self._anim.setDuration(dur)
        self._anim.start()

    def stop(self) -> None:
        self._anim.stop()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = max(1.0, float(self.width()))
        base = _theme_color("surface-elevated")
        hi = _theme_color("surface-hover")
        center = (self._phase * 1.6 - 0.3) * w
        band = max(40.0, w * 0.25)
        grad = QLinearGradient(center - band, 0.0, center + band, 0.0)
        grad.setColorAt(0.0, base)
        grad.setColorAt(0.5, hi)
        grad.setColorAt(1.0, base)
        brush = base if (is_reduced_motion() or is_motion_suppressed()) else grad
        widths = (0.92, 0.74, 0.85, 0.6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(brush)
        for i in range(self._rows):
            rw = max(24.0, (w - 8.0) * widths[i % len(widths)])
            p.drawRoundedRect(QRectF(4.0, 4.0 + i * 22.0, rw, 13.0), 5.0, 5.0)
        p.end()


class SkeletonRevealWidget(QWidget):
    """Skeleton shimmer placeholder that reveals a content widget smoothly."""

    def __init__(self, parent: Optional[QWidget] = None, *, rows: int = 3) -> None:
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._skeleton = _SkeletonBars(self, rows=rows)
        self._lay.addWidget(self._skeleton)
        self._content: Optional[QWidget] = None
        self._loading = True
        self._skeleton.start()

    def is_loading(self) -> bool:
        return self._loading

    def show_skeleton(self) -> None:
        self._loading = True
        if self._content is not None:
            self._content.hide()
        self._skeleton.show()
        self._skeleton.start()

    def reveal(self, content: Optional[QWidget] = None) -> None:
        self._loading = False
        self._skeleton.stop()
        self._skeleton.hide()
        if content is not None and content is not self._content:
            if self._content is not None:
                self._lay.removeWidget(self._content)
                self._content.hide()
            self._content = content
            content.setParent(self)
            self._lay.addWidget(content)
        if self._content is not None:
            self._content.show()


class _CrossfadeOverlay(QWidget):
    """Non-blocking overlay fading out a previous frame without touching layout."""

    def __init__(self, parent: QWidget, prev_pix: QPixmap) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setGeometry(parent.rect())
        self._pix = prev_pix
        self._opacity = 1.0
        self.show()
        self.raise_()

    def set_progress(self, t: float) -> None:
        self._opacity = max(0.0, min(1.0, 1.0 - float(t)))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._opacity <= 0.01 or self._pix.isNull():
            return
        p = QPainter(self)
        p.setOpacity(self._opacity)
        p.drawPixmap(0, 0, self._pix)
        p.end()


def crossfade_widget(
    widget: QWidget,
    prev_pix: Optional[QPixmap] = None,
    *,
    token: str = "t-fast",
) -> None:
    """Fade out ``prev_pix`` (or a quick grab) on top of ``widget`` without blocking input."""
    dur = duration_for(token)
    if (
        dur <= 0
        or not widget.isVisible()
        or widget.width() <= 16
        or widget.height() <= 16
        or widget.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    ):
        return
    pix = prev_pix if (prev_pix is not None and not prev_pix.isNull()) else widget.grab()
    if pix.isNull():
        return
    old = getattr(widget, "_crossfade_overlay", None)
    if old is not None:
        old.hide()
        old.deleteLater()
        widget._crossfade_overlay = None  # type: ignore[attr-defined]
    # A splitter takes any child for one more pane and makes room for it: lay it over from outside.
    host = widget
    while isinstance(host, QSplitter) and host.parentWidget() is not None:
        host = host.parentWidget()
    ov = _CrossfadeOverlay(host, pix)
    if host is not widget:
        ov.setGeometry(QRect(widget.mapTo(host, QPoint(0, 0)), widget.size()))
    widget._crossfade_overlay = ov  # type: ignore[attr-defined]

    def _done() -> None:
        if getattr(widget, "_crossfade_overlay", None) is ov:
            widget._crossfade_overlay = None  # type: ignore[attr-defined]
        try:
            ov._pix = QPixmap()
            ov.hide()
            ov.deleteLater()
        except RuntimeError:
            return

    def _tick(v: object) -> None:
        try:
            ov.set_progress(float(v))
        except RuntimeError:
            return

    retarget_variant(
        widget,
        "crossfade",
        0.0,
        1.0,
        token=token,
        curve="out",
        on_value=_tick,
        on_finished=_done,
    )


class ShakeableToolButton(QToolButton):
    """QToolButton that paints a horizontal shake offset without moving its layout slot."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._shake_dx = 0.0

    def set_shake_offset(self, dx: float) -> None:
        self._shake_dx = float(dx)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        if abs(self._shake_dx) < 0.01:
            super().paintEvent(event)
            return
        from PySide6.QtWidgets import QStyleOptionToolButton, QStylePainter

        p = QStylePainter(self)
        p.translate(self._shake_dx, 0.0)
        opt = QStyleOptionToolButton()
        self.initStyleOption(opt)
        p.drawComplexControl(p.style().ComplexControl.CC_ToolButton, opt)
        p.end()


def corner_scale_rect(final_rect: QRect, *, scale: float = 0.95, corner: str = "top_left") -> QRect:
    """Return a rect scaled to ``scale`` anchored at ``corner`` (never scales from 0)."""
    s = max(0.85, min(1.0, float(scale)))
    w = max(1, int(round(final_rect.width() * s)))
    h = max(1, int(round(final_rect.height() * s)))
    x, y = final_rect.x(), final_rect.y()
    if corner == "top_right":
        x = final_rect.right() - w + 1
    elif corner == "bottom_left":
        y = final_rect.bottom() - h + 1
    elif corner == "bottom_right":
        x = final_rect.right() - w + 1
        y = final_rect.bottom() - h + 1
    return QRect(x, y, w, h)
