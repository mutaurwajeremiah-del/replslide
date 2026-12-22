"""Shared v2.0 visual system components: squircle surfaces, StudioPopover, ThumbnailCard,
RibbonCardShell, reduced-motion animation helpers, and screen-clamped dialog geometry.

All colours are read dynamically from ThemeTokens / ui.chrome.current_colors() with RGB
fallbacks so zero hex colour literals appear in UI source code.
"""
from __future__ import annotations

import weakref

from dataclasses import dataclass
from typing import Callable, Mapping, Optional, Sequence

from PySide6.QtCore import (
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
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui import chrome, motion as _motion
from ui.studio_art import is_dark_colors, paint_studio_backdrop


def set_reduced_motion_provider(provider: Callable[[], bool]) -> None:
    """Register the live reduced-motion callback (typically DisplayManager.reduced_motion)."""
    _motion.set_reduced_motion_provider(provider)


def is_reduced_motion() -> bool:
    """Return True when OS / DisplayManager reduced-motion mode is active."""
    return _motion.is_reduced_motion()


def motion_duration(ms: int) -> int:
    """Return 0 when reduced motion or suppression is enabled, else ``ms``."""
    return _motion.motion_duration(ms)


def token_qcolor(key: str, colors: Optional[Mapping[str, str]] = None, alpha: int = 255) -> QColor:
    """Resolve a semantic colour token into a QColor without hardcoded hex literals."""
    active = dict(colors) if colors is not None else chrome.current_colors()
    raw = active.get(key, "")
    if raw:
        col = QColor(raw)
        if col.isValid():
            if alpha < 255:
                col.setAlpha(alpha)
            return col
    fallbacks: dict[str, tuple[int, int, int]] = {
        "chrome-bg": (8, 10, 14),
        "bg": (14, 17, 23),
        "surface": (20, 24, 33),
        "surface-sunken": (10, 12, 16),
        "surface-elevated": (27, 32, 44),
        "surface-hover": (34, 41, 56),
        "surface-active": (40, 49, 69),
        "border": (36, 42, 58),
        "border-strong": (104, 115, 143),
        "text": (238, 241, 248),
        "text-muted": (152, 163, 188),
        "text-disabled": (86, 96, 118),
        "accent": (91, 140, 255),
        "accent-hover": (116, 158, 255),
        "accent-subtle": (24, 37, 68),
        "on-accent": (255, 255, 255),
        "attention": (245, 183, 73),
        "success": (61, 214, 140),
        "warning": (245, 183, 73),
        "error": (255, 107, 123),
        "live": (52, 211, 153),
    }
    r, g, b = fallbacks.get(key, (152, 163, 188))
    return QColor(r, g, b, alpha)


def squircle_path(
    rect: QRectF,
    radius: float,
    *,
    corners: tuple[bool, bool, bool, bool] = (True, True, True, True),
) -> QPainterPath:
    """Build a continuous-curvature squircle (superellipse approximation) QPainterPath.

    ``corners`` specifies ``(top_left, top_right, bottom_right, bottom_left)``.
    """
    path = QPainterPath()
    w = max(0.0, rect.width())
    h = max(0.0, rect.height())
    if w <= 0.0 or h <= 0.0:
        return path
    r = max(0.0, min(float(radius), w * 0.5, h * 0.5))
    if r <= 0.5 or not any(corners):
        path.addRect(rect)
        return path

    tl, tr, br, bl = corners
    # Superellipse shoulder reach (1.28 * r clamped to half-side) with tight corner pull.
    reach = min(r * 1.28, w * 0.5, h * 0.5)
    pull = r * 0.14

    left, top, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()

    path.moveTo(left + (reach if tl else 0.0), top)

    # Top edge -> Top-right corner
    if tr:
        path.lineTo(right - reach, top)
        path.cubicTo(
            QPointF(right - pull, top),
            QPointF(right, top + pull),
            QPointF(right, top + reach),
        )
    else:
        path.lineTo(right, top)

    # Right edge -> Bottom-right corner
    if br:
        path.lineTo(right, bottom - reach)
        path.cubicTo(
            QPointF(right, bottom - pull),
            QPointF(right - pull, bottom),
            QPointF(right - reach, bottom),
        )
    else:
        path.lineTo(right, bottom)

    # Bottom edge -> Bottom-left corner
    if bl:
        path.lineTo(left + reach, bottom)
        path.cubicTo(
            QPointF(left + pull, bottom),
            QPointF(left, bottom - pull),
            QPointF(left, bottom - reach),
        )
    else:
        path.lineTo(left, bottom)

    # Left edge -> Top-left corner
    if tl:
        path.lineTo(left, top + reach)
        path.cubicTo(
            QPointF(left, top + pull),
            QPointF(left + pull, top),
            QPointF(left + reach, top),
        )
    else:
        path.lineTo(left, top)

    path.closeSubpath()
    return path


class _PressFeedbackFilter(QObject):
    """Non-blocking icon/widget press-scale animation (0.97 -> 1.0 over t-fast)."""

    def __init__(self, button: QAbstractButton, base_icon_size: QSize, duration_ms: Optional[int] = None) -> None:
        super().__init__(button)
        self._btn_ref = weakref.ref(button)
        self._base = QSize(base_icon_size)
        self._duration_ms = duration_ms
        self._scale = 1.0
        self._anim: Optional[QVariantAnimation] = None

    def _get_btn(self) -> Optional[QAbstractButton]:
        return self._btn_ref()

    def _ensure_anim(self) -> QVariantAnimation:
        if self._anim is None:
            anim = QVariantAnimation(self)
            anim.setEasingCurve(_motion.ease_out())
            anim.valueChanged.connect(self._apply_scale)
            self._anim = anim
        return self._anim

    def _apply_scale(self, value: object) -> None:
        btn = self._get_btn()
        if btn is None:
            return
        try:
            scale = float(value)
            self._scale = scale
            if not btn.icon().isNull() and self._base.width() > 0:
                w = max(8, int(round(self._base.width() * scale)))
                h = max(8, int(round(self._base.height() * scale)))
                btn.setIconSize(QSize(w, h))
        except RuntimeError:
            return

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        btn = self._get_btn()
        if btn is not None and watched is btn and btn.isEnabled():
            et = event.type()
            target_press = _motion.press_scale()
            if et == QEvent.Type.MouseButtonPress:
                if self._anim is not None:
                    self._anim.stop()
                if self._scale == 1.0 and btn.iconSize().width() > 0:
                    self._base = btn.iconSize()  # the icon may have changed size since this was installed
                if is_reduced_motion() or _motion.is_motion_suppressed():
                    self._apply_scale(1.0)
                else:
                    self._apply_scale(target_press)
            elif et in (QEvent.Type.MouseButtonRelease, QEvent.Type.Leave):
                running = self._anim is not None and self._anim.state() == QVariantAnimation.State.Running
                if self._scale == 1.0 and not running:
                    return False
                anim = self._ensure_anim()
                cur = float(anim.currentValue()) if running else self._scale
                anim.stop()
                dur = (
                    _motion.duration_for("t-fast")
                    if self._duration_ms is None
                    else motion_duration(self._duration_ms)
                )
                if dur <= 0:
                    self._apply_scale(1.0)
                else:
                    anim.setEasingCurve(_motion.ease_out())
                    anim.setDuration(dur)
                    anim.setStartValue(cur)
                    anim.setEndValue(1.0)
                    anim.start()
        return False


def install_press_feedback(button: QAbstractButton, *, duration_ms: Optional[int] = None) -> QAbstractButton:
    """Attach reduced-motion-safe press-scale (0.97 -> 1.0) icon feedback to a button."""
    base = button.iconSize()
    if base.width() <= 0:
        base = QSize(16, 16)
    prev = getattr(button, "_press_feedback_filter", None)
    if isinstance(prev, _PressFeedbackFilter):
        prev._base = QSize(base)
        prev._duration_ms = duration_ms
        return button
    filt = _PressFeedbackFilter(button, base, duration_ms=duration_ms)
    button._press_feedback_filter = filt  # type: ignore[attr-defined]
    button.installEventFilter(filt)
    return button


class SquircleFrame(QFrame):
    """Elevated or content surface painted with continuous squircle corners."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        radius: int = 12,
        fill_token: str = "surface-elevated",
        border_token: Optional[str] = "border",
        corners: tuple[bool, bool, bool, bool] = (True, True, True, True),
        studio_gradient: bool = False,
    ) -> None:
        super().__init__(parent)
        self._radius = radius
        self._fill_token = fill_token
        self._border_token = border_token
        self._corners = corners
        self._studio_gradient = studio_gradient
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def set_squircle(
        self,
        *,
        radius: Optional[int] = None,
        fill_token: Optional[str] = None,
        border_token: Optional[str] = None,
        corners: Optional[tuple[bool, bool, bool, bool]] = None,
    ) -> None:
        if radius is not None:
            self._radius = radius
        if fill_token is not None:
            self._fill_token = fill_token
        if border_token is not None:
            self._border_token = border_token
        if corners is not None:
            self._corners = corners
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tl, tr, br, bl = self._corners
        rect = QRectF(self.rect()).adjusted(
            0.5 if (tl or bl) else -1.0,
            0.5 if (tl or tr) else -1.0,
            -0.5 if (tr or br) else 1.0,
            -0.5 if (br or bl) else 1.0,
        )
        path = squircle_path(rect, float(self._radius), corners=self._corners)
        colors = chrome.current_colors()
        if self._studio_gradient:
            painter.save()
            painter.setClipPath(path)
            paint_studio_backdrop(
                painter,
                rect,
                colors,
                is_dark=is_dark_colors(colors) if colors else True,
                variant="home",
            )
            painter.restore()
        else:
            painter.fillPath(path, token_qcolor(self._fill_token, colors))
        if self._border_token:
            painter.setPen(QPen(token_qcolor(self._border_token, colors), 1.0))
            painter.drawPath(path)
        painter.end()


class RibbonCardShell(SquircleFrame):
    """Floating rounded card shell (r-lg = 12 px) for the Office-style workspace ribbon."""

    def __init__(self, parent: Optional[QWidget] = None, *, classic_height: int = 92, single_height: int = 40) -> None:
        super().__init__(
            parent,
            radius=12,
            fill_token="surface-elevated",
            border_token="border",
            corners=(True, True, True, True),
        )
        self.setObjectName("ribbonCard")
        self._classic_height = classic_height
        self._single_height = single_height
        self._layout_mode = "classic"
        self.setMinimumHeight(classic_height)
        self.setMaximumHeight(classic_height)

    @property
    def layout_mode(self) -> str:
        return self._layout_mode

    def set_layout_mode(self, mode: str) -> None:
        """Switch between 'classic' (~92 px) and 'single' (~40 px) ribbon heights."""
        self._layout_mode = "single" if mode == "single" else "classic"
        target_h = self._single_height if self._layout_mode == "single" else self._classic_height
        self.setMinimumHeight(target_h)
        self.setMaximumHeight(target_h)
        self.updateGeometry()
        self.update()


@dataclass
class PopoverItem:
    """Declarative row specification for StudioPopover."""

    title: str
    on_trigger: Optional[Callable[[], None]] = None
    icon: Optional[str] = None
    shortcut: str = ""
    description: str = ""
    checked: bool = False
    checkable: bool = False
    enabled: bool = True
    disabled_reason: str = ""
    danger: bool = False
    submenu_items: Optional[Sequence["PopoverItem"]] = None
    command_id: str = ""


class _PopoverRowWidget(QFrame):
    """32-36 px interactive row inside StudioPopover with r-sm hover and keyboard focus."""

    activated = Signal()
    hovered = Signal()

    def __init__(self, item: PopoverItem, parent: QWidget) -> None:
        super().__init__(parent)
        self.item = item
        self._highlighted = False
        self.setCursor(Qt.CursorShape.PointingHandCursor if item.enabled else Qt.CursorShape.ArrowCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row_h = 46 if item.description else 34
        self.setMinimumHeight(row_h)
        if not item.enabled and item.disabled_reason:
            self.setToolTip(item.disabled_reason)
        elif item.shortcut:
            self.setToolTip(f"{item.title} ({item.shortcut})")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(10)

        self.icon_btn = QToolButton(self)
        self.icon_btn.setObjectName("popoverIcon")
        self.icon_btn.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.icon_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.icon_btn.setFixedSize(18, 18)
        self.icon_btn.setStyleSheet(
            "background: transparent; border: none; padding: 0; "
            "min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px;"
        )
        if item.icon:
            role = "error" if item.danger else "muted"
            chrome.bind_icon(self.icon_btn, item.icon, role=role, size=16)
            self.icon_btn.setEnabled(item.enabled)
        lay.addWidget(self.icon_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)
        self.lbl_title = QLabel(item.title, self)
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.lbl_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text_col.addWidget(self.lbl_title)
        if item.description:
            self.lbl_desc = QLabel(item.description, self)
            self.lbl_desc.setObjectName("captionLabel")
            self.lbl_desc.setWordWrap(True)
            self.lbl_desc.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            text_col.addWidget(self.lbl_desc)
        else:
            self.lbl_desc = None
        lay.addLayout(text_col, 1)

        if item.shortcut:
            self.lbl_shortcut = QLabel(item.shortcut, self)
            self.lbl_shortcut.setObjectName("captionLabel")
            self.lbl_shortcut.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
            self.lbl_shortcut.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            lay.addWidget(self.lbl_shortcut, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            self.lbl_shortcut = None

        if item.checkable or item.checked:
            self.chk_icon = QToolButton(self)
            self.chk_icon.setObjectName("popoverIcon")
            self.chk_icon.setFixedSize(16, 16)
            self.chk_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.chk_icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.chk_icon.setStyleSheet(
                "background: transparent; border: none; padding: 0; "
                "min-width: 16px; max-width: 16px; min-height: 16px; max-height: 16px;"
            )
            if item.checked:
                chrome.bind_icon(self.chk_icon, "check", role="accent", size=15)
            lay.addWidget(self.chk_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        if item.submenu_items is not None:
            self.sub_icon = QToolButton(self)
            self.sub_icon.setObjectName("popoverIcon")
            self.sub_icon.setFixedSize(14, 14)
            self.sub_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.sub_icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.sub_icon.setStyleSheet(
                "background: transparent; border: none; padding: 0; "
                "min-width: 14px; max-width: 14px; min-height: 14px; max-height: 14px;"
            )
            chrome.bind_icon(self.sub_icon, "chevron-right", role="muted", size=14)
            lay.addWidget(self.sub_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        self._refresh_text_colors()

    def _refresh_text_colors(self) -> None:
        colors = chrome.current_colors()
        if not self.item.enabled:
            col = colors.get("text-disabled", "")
        elif self.item.danger:
            col = colors.get("error", "")
        else:
            col = colors.get("text", "")
        if col:
            self.lbl_title.setStyleSheet(f"color: {col}; font-weight: 500; background: transparent;")

    def set_highlighted(self, on: bool) -> None:
        if self._highlighted != on:
            self._highlighted = on
            self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.hovered.emit()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self.item.enabled:
                self.activated.emit()
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._highlighted:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            fill = token_qcolor("surface-hover" if self.item.enabled else "surface")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(2, 1, -2, -1), 6.0, 6.0)
            painter.end()


class StudioPopover(SquircleFrame):
    """Shared popover / dropdown surface (r-lg = 12 px) used across ReplSlide v2.0.

    Supports single-click-outside dismissal (standard dropdowns) and strict
    double-click-outside dismissal (Machine Readiness popover per Section 2.2),
    keyboard navigation (Up/Down/Enter/Right/Left/Esc), type-to-filter, and submenus.
    """

    closed = Signal()

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        anchor: Optional[QWidget] = None,
        close_on_double_outside_click: bool = False,
        min_width: int = 240,
        max_width: int = 440,
        searchable: bool = False,
        search_placeholder: str = "Filter…",
    ) -> None:
        super().__init__(
            parent,
            radius=12,
            fill_token="surface-elevated",
            border_token="border",
            corners=(True, True, True, True),
        )
        self.setObjectName("studioPopover")
        # Tool + FramelessWindowHint gives a true floating surface whose outside clicks we control explicitly.
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        if parent is not None and parent.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._anchor = anchor
        self._double_outside = close_on_double_outside_click
        self._min_w = min_width
        self._max_w = max_width
        self._rows: list[_PopoverRowWidget] = []
        self._active_idx = -1
        self._child_popover: Optional["StudioPopover"] = None
        self._parent_popover: Optional["StudioPopover"] = None
        self._app_filter_installed = False

        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(6, 6, 6, 6)
        self.root_layout.setSpacing(2)

        self.header_bar = QWidget(self)
        self.header_layout = QHBoxLayout(self.header_bar)
        self.header_layout.setContentsMargins(6, 4, 6, 4)
        self.header_layout.setSpacing(6)
        self.header_bar.hide()
        self.root_layout.addWidget(self.header_bar)

        self.search_edit: Optional[QLineEdit] = None
        if searchable:
            self.search_edit = QLineEdit(self)
            self.search_edit.setPlaceholderText(search_placeholder)
            self.search_edit.setClearButtonEnabled(True)
            self.search_edit.textChanged.connect(self._apply_filter)
            self.root_layout.addWidget(self.search_edit)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("background: transparent;")
        self.body_widget = QWidget(self.scroll)
        self.body_widget.setStyleSheet("background: transparent;")
        self.body_layout = QVBoxLayout(self.body_widget)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(2)
        self.scroll.setWidget(self.body_widget)
        self.root_layout.addWidget(self.scroll, 1)
        self._geo_anim = QPropertyAnimation(self, b"geometry", self)
        self._op_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._closing = False
        self._close_slot_connected = False
        self._anchor_corner = "top_left"
        self._final_rect = QRect()

        if not (parent is not None and parent.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)):
            shadow = QGraphicsDropShadowEffect(self)
            shadow.setBlurRadius(24)
            shadow.setOffset(0, 6)
            shadow.setColor(QColor(0, 0, 0, 90))
            self.setGraphicsEffect(shadow)

    @property
    def row_widgets(self) -> Sequence[_PopoverRowWidget]:
        return tuple(self._rows)

    def clear_items(self) -> None:
        self._close_child_popover()
        self._rows.clear()
        self._active_idx = -1
        while self.body_layout.count():
            child = self.body_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()

    def add_section_label(self, text: str) -> QLabel:
        lbl = QLabel(text, self.body_widget)
        lbl.setObjectName("crumbSection")
        lbl.setContentsMargins(10, 6, 10, 2)
        self.body_layout.addWidget(lbl)
        return lbl

    def add_separator(self) -> QFrame:
        sep = QFrame(self.body_widget)
        sep.setObjectName("hairline")
        sep.setFixedHeight(1)
        wrap = QWidget(self.body_widget)
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.addWidget(sep)
        self.body_layout.addWidget(wrap)
        return sep

    def add_custom_widget(self, widget: QWidget) -> None:
        widget.setParent(self.body_widget)
        self.body_layout.addWidget(widget)

    def add_item(self, item: PopoverItem) -> _PopoverRowWidget:
        row = _PopoverRowWidget(item, self.body_widget)
        idx = len(self._rows)
        self._rows.append(row)
        row.hovered.connect(lambda i=idx: self._on_row_hovered(i))
        row.activated.connect(lambda i=idx: self._activate_index(i))
        self.body_layout.addWidget(row)
        return row

    def set_items(self, items: Sequence[Optional[PopoverItem]]) -> None:
        """Populate rows; ``None`` entries insert a horizontal separator."""
        self.clear_items()
        for item in items:
            if item is None:
                self.add_separator()
            else:
                self.add_item(item)

    def _apply_filter(self, query: str) -> None:
        q = query.strip().casefold()
        first_visible = -1
        for idx, row in enumerate(self._rows):
            hay = f"{row.item.title} {row.item.description} {row.item.command_id}".casefold()
            vis = not q or q in hay
            row.setVisible(vis)
            if vis and first_visible < 0 and row.item.enabled:
                first_visible = idx
        self._set_active_index(first_visible)

    def _on_row_hovered(self, idx: int) -> None:
        self._set_active_index(idx)
        if 0 <= idx < len(self._rows):
            row = self._rows[idx]
            if row.item.submenu_items is not None and row.item.enabled:
                self._open_submenu(row)
            else:
                self._close_child_popover()

    def _set_active_index(self, idx: int) -> None:
        self._active_idx = idx
        for i, row in enumerate(self._rows):
            row.set_highlighted(i == idx)
        if 0 <= idx < len(self._rows):
            self.scroll.ensureWidgetVisible(self._rows[idx])

    def _move_highlight(self, delta: int) -> None:
        if not self._rows:
            return
        indices = [i for i, r in enumerate(self._rows) if not r.isHidden()]
        if not indices:
            return
        if self._active_idx not in indices:
            self._set_active_index(indices[0 if delta > 0 else -1])
            return
        pos = indices.index(self._active_idx)
        self._set_active_index(indices[(pos + delta) % len(indices)])

    def _activate_index(self, idx: int) -> None:
        if not (0 <= idx < len(self._rows)):
            return
        row = self._rows[idx]
        if not row.item.enabled:
            return
        if row.item.submenu_items is not None:
            self._open_submenu(row)
            return
        cb = row.item.on_trigger
        self._close_root_chain()
        if cb is not None:
            cb()

    def _open_submenu(self, row: _PopoverRowWidget) -> None:
        if self._child_popover is not None and getattr(self._child_popover, "_submenu_owner", None) is row:
            return
        self._close_child_popover()
        if not row.item.submenu_items:
            return
        sub = StudioPopover(self.parentWidget(), anchor=row, min_width=220, max_width=360)
        sub._parent_popover = self
        sub._submenu_owner = row  # type: ignore[attr-defined]
        sub.set_items(list(row.item.submenu_items))
        self._child_popover = sub
        top_right = row.mapToGlobal(QPoint(row.width() + 4, -4))
        sub.popup_at(top_right, side="right")

    def _close_child_popover(self) -> None:
        if self._child_popover is not None:
            child = self._child_popover
            self._child_popover = None
            child.close_popover(restore_focus=False)

    def _close_root_chain(self) -> None:
        root: StudioPopover = self
        while root._parent_popover is not None:
            root = root._parent_popover
        root.close_popover(restore_focus=True)

    def popup_beside(self, anchor: QWidget, *, side: str = "below") -> None:
        """Position and open the popover beside or below ``anchor``, clamped to screen."""
        self._anchor = anchor
        if side == "right":
            pt = anchor.mapToGlobal(QPoint(anchor.width() + 6, 0))
        elif side == "above":
            pt = anchor.mapToGlobal(QPoint(0, -8))
        else:
            pt = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        self.popup_at(pt, side=side)

    def popup_at(self, global_pos: QPoint, *, side: str = "below") -> None:
        """Size to content, clamp inside QScreen.availableGeometry(), and animate open."""
        self.body_widget.adjustSize()
        content_h = self.body_layout.sizeHint().height()
        header_h = (self.header_bar.sizeHint().height() if not self.header_bar.isHidden() else 0) + (
            self.search_edit.sizeHint().height() + 6 if self.search_edit is not None else 0
        )
        self.setMaximumWidth(self._max_w)
        hint_w = max(self._min_w, min(self._max_w, self.body_layout.sizeHint().width() + 28))

        screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1366, 768)
        max_h = max(160, int(avail.height() * 0.85))
        total_h = min(max_h, content_h + header_h + 18)
        self.resize(min(hint_w, max(200, avail.width() - 16)), total_h)

        x = global_pos.x()
        y = global_pos.y()
        if side == "above":
            y = global_pos.y() - self.height()
        if x + self.width() > avail.right() - 6:
            x = max(avail.left() + 6, avail.right() - self.width() - 6)
        if y + self.height() > avail.bottom() - 6:
            y = max(avail.top() + 6, avail.bottom() - self.height() - 6)
        x = max(avail.left() + 6, x)
        y = max(avail.top() + 6, y)
        final_rect = QRect(x, y, self.width(), self.height())
        self._final_rect = final_rect
        corner_y = "bottom" if side == "above" else "top"
        corner_x = "left"
        if self._anchor is not None:
            try:
                ax = self._anchor.mapToGlobal(QPoint(0, 0)).x()
                ar = self._anchor.mapToGlobal(QPoint(self._anchor.width(), 0)).x()
                if global_pos.x() < ax and x + self.width() >= ar - 12:
                    corner_x = "right"
            except RuntimeError:
                pass
        self._anchor_corner = f"{corner_y}_{corner_x}"
        start_rect = _motion.corner_scale_rect(final_rect, scale=0.95, corner=self._anchor_corner)

        app = QApplication.instance()
        if app is not None and not self._app_filter_installed and self._parent_popover is None:
            app.installEventFilter(self)
            self._app_filter_installed = True

        was_anim = (
            self._geo_anim.state() == QPropertyAnimation.State.Running
            or self._op_anim.state() == QPropertyAnimation.State.Running
        )
        cur_geo = self.geometry() if (was_anim or self._closing) else start_rect
        cur_op = float(self.windowOpacity()) if (was_anim or self._closing) else 0.0
        self._closing = False
        self._geo_anim.stop()
        self._op_anim.stop()
        if self._close_slot_connected:
            self._close_slot_connected = False
            try:
                self._op_anim.finished.disconnect(self._finish_close_popover)
            except (RuntimeError, TypeError):
                pass

        no_screen = self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        geo_dur = 0 if no_screen else _motion.duration_for("dur-fast")
        op_dur = 0 if no_screen else _motion.duration_for("dur-fast", allow_reduced_opacity=True)
        if op_dur > 0:
            self.setWindowOpacity(cur_op)
            self.setGeometry(cur_geo if geo_dur > 0 else final_rect)
            self.show()
            self._op_anim.setDuration(op_dur)
            self._op_anim.setEasingCurve(_motion.ease_out())
            self._op_anim.setStartValue(cur_op)
            self._op_anim.setEndValue(1.0)
            self._op_anim.start()
            if geo_dur > 0:
                self._geo_anim.setDuration(geo_dur)
                self._geo_anim.setEasingCurve(_motion.ease_out())
                self._geo_anim.setStartValue(cur_geo)
                self._geo_anim.setEndValue(final_rect)
                self._geo_anim.start()
        else:
            self.setGeometry(final_rect)
            self.setWindowOpacity(1.0)
            self.show()

        self.raise_()
        if not no_screen:
            self.activateWindow()
        if self.search_edit is not None:
            self.search_edit.setFocus()
        else:
            self.setFocus()

    def close_popover(self, *, restore_focus: bool = True, animate: bool = True) -> None:
        self._close_child_popover()
        app = QApplication.instance()
        if app is not None and self._app_filter_installed:
            app.removeEventFilter(self)
            self._app_filter_installed = False
        was_visible = self.isVisible()
        self._restore_focus_on_close = restore_focus
        self._geo_anim.stop()
        self._op_anim.stop()
        if self._close_slot_connected:
            self._close_slot_connected = False
            try:
                self._op_anim.finished.disconnect(self._finish_close_popover)
            except (RuntimeError, TypeError):
                pass

        no_screen = self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        geo_dur = 0 if (not animate or not was_visible or no_screen) else _motion.duration_for("dur-fast", exiting=True)
        op_dur = (
            0
            if (not animate or not was_visible or no_screen)
            else _motion.duration_for("dur-fast", exiting=True, allow_reduced_opacity=True)
        )
        if op_dur > 0:
            self._closing = True
            self._op_anim.setDuration(op_dur)
            self._op_anim.setEasingCurve(_motion.ease_out())
            self._op_anim.setStartValue(float(self.windowOpacity()))
            self._op_anim.setEndValue(0.0)
            self._op_anim.finished.connect(self._finish_close_popover)
            self._close_slot_connected = True
            if geo_dur > 0 and self._final_rect.isValid():
                target_rect = _motion.corner_scale_rect(self._final_rect, scale=0.95, corner=self._anchor_corner)
                self._geo_anim.setDuration(geo_dur)
                self._geo_anim.setEasingCurve(_motion.ease_out())
                self._geo_anim.setStartValue(self.geometry())
                self._geo_anim.setEndValue(target_rect)
                self._geo_anim.start()
            self._op_anim.start()
            return
        self._closing = False
        self.hide()
        if self._final_rect.isValid():
            self.setGeometry(self._final_rect)
        self.setWindowOpacity(1.0)
        if restore_focus and self._anchor is not None:
            try:
                if self._anchor.isVisible():
                    self._anchor.setFocus()
            except RuntimeError:
                pass
        if was_visible:
            self.closed.emit()

    def _finish_close_popover(self) -> None:
        if self._close_slot_connected:
            self._close_slot_connected = False
            try:
                self._op_anim.finished.disconnect(self._finish_close_popover)
            except (RuntimeError, TypeError):
                pass
        if not self._closing:
            return
        self._closing = False
        self.hide()
        if self._final_rect.isValid():
            self.setGeometry(self._final_rect)
        self.setWindowOpacity(1.0)
        if getattr(self, "_restore_focus_on_close", False) and self._anchor is not None:
            try:
                if self._anchor.isVisible():
                    self._anchor.setFocus()
            except RuntimeError:
                pass
        self.closed.emit()

    def _contains_global_point(self, global_pt: QPoint) -> bool:
        if self.isVisible() and self.frameGeometry().contains(global_pt):
            return True
        if self._child_popover is not None and self._child_popover._contains_global_point(global_pt):
            return True
        return False

    def handle_outside_mouse_event(self, event_type: QEvent.Type, global_pt: QPoint) -> bool:
        """Evaluate an application mouse press or double-click; return True if popover closed."""
        if not self.isVisible():
            return False
        if self._contains_global_point(global_pt):
            return False
        # Clicking the anchor button itself toggles/closes immediately in both modes.
        if self._anchor is not None:
            try:
                anchor_rect = QRect(self._anchor.mapToGlobal(QPoint(0, 0)), self._anchor.size())
                if anchor_rect.contains(global_pt) and event_type == QEvent.Type.MouseButtonPress:
                    self.close_popover(restore_focus=True)
                    return True
            except RuntimeError:
                pass
        if self._double_outside:
            if event_type == QEvent.Type.MouseButtonDblClick:
                self.close_popover(restore_focus=True)
                return True
            return False
        if event_type == QEvent.Type.MouseButtonPress:
            self.close_popover(restore_focus=True)
            return True
        return False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        et = event.type()
        if et in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and isinstance(event, QMouseEvent):
            # Ignore synthesized duplicate filtering over non-widget QWindow targets if needed,
            # but handle first widget event cleanly.
            if isinstance(watched, QWidget):
                gpos = event.globalPosition().toPoint()
                if self.handle_outside_mouse_event(et, gpos):
                    return False
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key.Key_Escape:
            if self._parent_popover is not None:
                parent = self._parent_popover
                parent._close_child_popover()
                parent.setFocus()
            else:
                self.close_popover(restore_focus=True)
            event.accept()
            return
        if key == Qt.Key.Key_Down:
            self._move_highlight(1)
            event.accept()
            return
        if key == Qt.Key.Key_Up:
            self._move_highlight(-1)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._active_idx >= 0:
                self._activate_index(self._active_idx)
                event.accept()
                return
        if key == Qt.Key.Key_Right and 0 <= self._active_idx < len(self._rows):
            row = self._rows[self._active_idx]
            if row.item.submenu_items is not None and row.item.enabled:
                self._open_submenu(row)
                if self._child_popover is not None:
                    self._child_popover._move_highlight(1)
                    self._child_popover.setFocus()
                event.accept()
                return
        if key == Qt.Key.Key_Left and self._parent_popover is not None:
            parent = self._parent_popover
            parent._close_child_popover()
            parent.setFocus()
            event.accept()
            return
        super().keyPressEvent(event)


def wrap_lines(fm: QFontMetrics, text: str, width: int, most: int) -> list[str]:
    """``text`` broken between words into at most ``most`` lines; only the last may end in "…"."""
    lines: list[str] = []
    words = text.split()
    while words and len(lines) < most - 1:
        n = 1
        while n < len(words) and fm.horizontalAdvance(" ".join(words[: n + 1])) < width:
            n += 1
        lines.append(fm.elidedText(" ".join(words[:n]), Qt.TextElideMode.ElideRight, width))
        words = words[n:]
    if words:
        lines.append(fm.elidedText(" ".join(words), Qt.TextElideMode.ElideRight, width))
    return lines


class ThumbnailCard(QAbstractButton):
    """Designed 16:10 ReplSlide thumbnail card for Welcome New / Template Gallery rows."""

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        *,
        motif: str = "blank",
        badge: str = "",
        card_width: int = 182,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setText(title)
        self._subtitle = subtitle
        self._motif = motif
        self._badge = badge
        self._hovered = False
        self._scale = 1.0
        self._hover_lift = 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"{title}. {subtitle}" if subtitle else title)
        self.setToolTip(f"{title}\n{subtitle}" if subtitle else title)
        art_h = int(round((card_width - 16) * 10.0 / 16.0))
        self.setFixedSize(card_width, art_h + 76)

        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(_motion.ease_out())
        self._anim.valueChanged.connect(self._on_scale)
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setEasingCurve(_motion.ease_out())
        self._hover_anim.valueChanged.connect(self._on_hover_lift)

    def _on_scale(self, val: object) -> None:
        self._scale = float(val)
        self.update()

    def _on_hover_lift(self, val: object) -> None:
        self._hover_lift = float(val)
        self.update()

    def _animate_hover(self, target: float) -> None:
        self._hover_anim.stop()
        dur = _motion.duration_for("t-fast")
        if dur <= 0:
            self._hover_lift = 0.0 if _motion.is_touch_mode() or _motion.is_reduced_motion() else target
            self.update()
            return
        self._hover_anim.setDuration(dur)
        self._hover_anim.setEasingCurve(_motion.ease_out())
        self._hover_anim.setStartValue(self._hover_lift)
        self._hover_anim.setEndValue(target)
        self._hover_anim.start()

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        if not _motion.is_touch_mode():
            self._hovered = True
            self._animate_hover(-2.0)
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self._hovered = False
        self._animate_hover(0.0)
        if self._scale != 1.0:
            self._animate_to(1.0)
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if is_reduced_motion() or _motion.is_motion_suppressed():
                self._scale = 1.0
            else:
                self._anim.stop()
                self._scale = _motion.press_scale()
                self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._scale != 1.0:
            self._animate_to(1.0)
        super().mouseReleaseEvent(event)

    def _animate_to(self, target: float) -> None:
        self._anim.stop()
        dur = _motion.duration_for("t-fast")
        if dur <= 0:
            self._scale = target
            self.update()
            return
        self._anim.setEasingCurve(_motion.ease_out())
        self._anim.setDuration(dur)
        self._anim.setStartValue(self._scale)
        self._anim.setEndValue(target)
        self._anim.start()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        colors = chrome.current_colors()
        dark = is_dark_colors(colors) if colors else True

        cx, cy = self.width() * 0.5, self.height() * 0.5
        painter.translate(cx, cy + self._hover_lift)
        painter.scale(self._scale, self._scale)
        painter.translate(-cx, -cy)

        outer = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        card_path = squircle_path(outer, 12.0)

        fill_key = "surface-hover" if self._hovered else "surface-elevated"
        painter.fillPath(card_path, token_qcolor(fill_key, colors))

        if self.hasFocus():
            painter.setPen(QPen(token_qcolor("accent", colors), 2.0))
        elif self._hovered:
            painter.setPen(QPen(token_qcolor("border-strong", colors), 1.0))
        else:
            painter.setPen(QPen(token_qcolor("border", colors), 1.0))
        painter.drawPath(card_path)

        # 16:10 artwork canvas inside top of card
        art_w = outer.width() - 16.0
        art_h = round(art_w * 10.0 / 16.0)
        art_rect = QRectF(outer.left() + 8.0, outer.top() + 8.0, art_w, art_h)
        art_path = squircle_path(art_rect, 8.0)

        painter.save()
        painter.setClipPath(art_path)
        self._paint_motif(painter, art_rect, colors, dark)
        painter.restore()
        painter.setPen(QPen(token_qcolor("border", colors, 150), 1.0))
        painter.drawPath(art_path)

        if self._badge:
            f_badge = QFont(self.font())
            f_badge.setPixelSize(10)
            f_badge.setWeight(QFont.Weight.DemiBold)
            painter.setFont(f_badge)
            bw = painter.fontMetrics().horizontalAdvance(self._badge) + 12
            brect = QRectF(art_rect.right() - bw - 6, art_rect.top() + 6, bw, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(token_qcolor("surface-elevated", colors, 225))
            painter.drawRoundedRect(brect, 5.0, 5.0)
            painter.setPen(token_qcolor("accent", colors))
            painter.drawText(brect, Qt.AlignmentFlag.AlignCenter, self._badge)

        # Title + muted description on up to two lines
        f_title = QFont(self.font())
        f_title.setPixelSize(13)
        f_title.setWeight(QFont.Weight.DemiBold)
        painter.setFont(f_title)
        painter.setPen(token_qcolor("text", colors))
        title_rect = QRectF(outer.left() + 10.0, art_rect.bottom() + 7.0, outer.width() - 20.0, 18.0)
        elided_t = painter.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, int(title_rect.width()))
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_t)

        if self._subtitle:
            f_sub = QFont(self.font())
            f_sub.setPixelSize(11)
            painter.setFont(f_sub)
            painter.setPen(token_qcolor("text-muted", colors))
            y = title_rect.bottom() + 2.0
            for line in wrap_lines(painter.fontMetrics(), self._subtitle, int(outer.width() - 20.0), 2):
                sub_rect = QRectF(outer.left() + 10.0, y, outer.width() - 20.0, 15.0)
                painter.drawText(sub_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)
                y += 14.0

        painter.end()

    def _paint_motif(self, painter: QPainter, r: QRectF, colors: Mapping[str, str], dark: bool) -> None:
        bg_grad = QLinearGradient(r.topLeft(), r.bottomRight())
        base_a = token_qcolor("surface-sunken", colors)
        accent = token_qcolor("accent", colors)
        live = token_qcolor("live", colors)
        warn = token_qcolor("warning", colors)
        ctrl = token_qcolor("ed-control", colors)
        text = token_qcolor("text", colors)
        muted = token_qcolor("text-muted", colors)

        tint = QColor(accent)
        tint.setAlpha(38 if dark else 24)
        bg_grad.setColorAt(0.0, base_a)
        bg_grad.setColorAt(1.0, token_qcolor("accent-subtle", colors))
        painter.fillRect(r, bg_grad)

        m = self._motif
        cx, cy = r.center().x(), r.center().y()

        if m == "blank":
            # Crisp plus inside dashed studio canvas
            box = r.adjusted(26, 16, -26, -16)
            pen = QPen(token_qcolor("border-strong", colors, 170), 1.2, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(token_qcolor("surface", colors, 180))
            painter.drawRoundedRect(box, 6.0, 6.0)
            painter.setPen(QPen(accent, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(cx - 9, cy), QPointF(cx + 9, cy))
            painter.drawLine(QPointF(cx, cy - 9), QPointF(cx, cy + 9))
        elif m == "import":
            # Folder + upward import arrow motif
            fld = QRectF(cx - 26, cy - 12, 52, 30)
            painter.setPen(QPen(accent, 1.4))
            painter.setBrush(token_qcolor("surface", colors, 210))
            painter.drawRoundedRect(QRectF(fld.left(), fld.top() - 5, 20, 8), 3.0, 3.0)
            painter.drawRoundedRect(fld, 5.0, 5.0)
            painter.setPen(QPen(live, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(cx, cy + 10), QPointF(cx, cy - 3))
            painter.drawLine(QPointF(cx - 5, cy + 2), QPointF(cx, cy - 3))
            painter.drawLine(QPointF(cx + 5, cy + 2), QPointF(cx, cy - 3))
        elif m in ("live_coding", "python_lesson", "lab_practical"):
            # Dual-pane code + slide deck miniature
            pane = r.adjusted(14, 12, -14, -12)
            painter.setPen(QPen(token_qcolor("border", colors), 1.0))
            painter.setBrush(token_qcolor("ed-bg", colors))
            painter.drawRoundedRect(pane, 6.0, 6.0)
            mid_x = pane.left() + pane.width() * 0.52
            painter.drawLine(QPointF(mid_x, pane.top()), QPointF(mid_x, pane.bottom()))
            line_col = live if m == "python_lesson" else (warn if m == "lab_practical" else accent)
            painter.setPen(Qt.PenStyle.NoPen)
            for idx, w_frac in enumerate((0.34, 0.24, 0.38, 0.28)):
                ly = pane.top() + 10 + idx * 9
                if ly + 4 < pane.bottom() - 4:
                    painter.setBrush(line_col if idx % 2 == 0 else muted)
                    painter.drawRoundedRect(QRectF(pane.left() + 7, ly, pane.width() * w_frac, 3.5), 1.7, 1.7)
            slide_r = QRectF(mid_x + 7, pane.top() + 10, pane.right() - mid_x - 14, (pane.right() - mid_x - 14) * 0.58)
            painter.setBrush(token_qcolor("accent-subtle", colors))
            painter.setPen(QPen(line_col, 1.2))
            painter.drawRoundedRect(slide_r, 4.0, 4.0)
        elif m == "algorithm_race":
            # Empirical growth curves (O(n log n) vs O(n^2))
            plot = r.adjusted(20, 14, -20, -14)
            painter.setPen(QPen(muted, 1.1))
            painter.drawLine(plot.bottomLeft(), plot.bottomRight())
            painter.drawLine(plot.bottomLeft(), plot.topLeft())
            p_fast = QPainterPath(QPointF(plot.left() + 2, plot.bottom() - 3))
            p_fast.quadTo(QPointF(plot.center().x(), plot.bottom() - 14), QPointF(plot.right() - 3, plot.center().y()))
            painter.setPen(QPen(live, 2.0))
            painter.drawPath(p_fast)
            p_quad = QPainterPath(QPointF(plot.left() + 2, plot.bottom() - 3))
            p_quad.quadTo(QPointF(plot.center().x() + 8, plot.bottom() - 8), QPointF(plot.right() - 6, plot.top() + 4))
            painter.setPen(QPen(accent, 2.0))
            painter.drawPath(p_quad)
        elif m == "visualise":
            # Animated sorting bars motif
            bars = (0.35, 0.62, 0.48, 0.85, 0.55, 0.95)
            area = r.adjusted(24, 16, -24, -14)
            bw = (area.width() - 5 * 5) / 6.0
            painter.setPen(Qt.PenStyle.NoPen)
            for idx, frac in enumerate(bars):
                bh = area.height() * frac
                bx = area.left() + idx * (bw + 5)
                painter.setBrush(warn if idx == 3 else (live if idx == 5 else accent))
                painter.drawRoundedRect(QRectF(bx, area.bottom() - bh, bw, bh), 2.5, 2.5)
        elif m == "chalk_talk":
            # Whiteboard curve + math sigma/pi glyph
            board = r.adjusted(16, 12, -16, -12)
            painter.setPen(QPen(token_qcolor("border-strong", colors, 140), 1.0))
            painter.setBrush(token_qcolor("surface", colors, 210))
            painter.drawRoundedRect(board, 6.0, 6.0)
            wave = QPainterPath(QPointF(board.left() + 10, board.center().y() + 8))
            wave.cubicTo(
                QPointF(board.left() + 34, board.top() + 6),
                QPointF(board.right() - 34, board.bottom() - 6),
                QPointF(board.right() - 10, board.center().y() - 8),
            )
            painter.setPen(QPen(ctrl, 2.0))
            painter.drawPath(wave)
            f_math = QFont(self.font())
            f_math.setPixelSize(15)
            f_math.setWeight(QFont.Weight.Bold)
            painter.setFont(f_math)
            painter.setPen(text)
            painter.drawText(board.adjusted(10, 6, 0, 0), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, "∑ π")
        elif m == "interactive_class":
            # Poll bars + live audience dot
            card = r.adjusted(20, 14, -20, -14)
            painter.setPen(QPen(accent, 1.2))
            painter.setBrush(token_qcolor("surface", colors, 210))
            painter.drawRoundedRect(card, 6.0, 6.0)
            painter.setPen(Qt.PenStyle.NoPen)
            for idx, (frac, col) in enumerate(((0.72, accent), (0.44, live), (0.28, muted))):
                by = card.top() + 11 + idx * 12
                painter.setBrush(col)
                painter.drawRoundedRect(QRectF(card.left() + 10, by, (card.width() - 20) * frac, 6.0), 3.0, 3.0)
        elif m == "debugging":
            # Trace step lines + breakpoint highlight
            ed = r.adjusted(16, 12, -16, -12)
            painter.setPen(QPen(token_qcolor("border", colors), 1.0))
            painter.setBrush(token_qcolor("ed-bg", colors))
            painter.drawRoundedRect(ed, 6.0, 6.0)
            hi = QRectF(ed.left() + 3, ed.center().y() - 5, ed.width() - 6, 11)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(token_qcolor("warning-bg", colors))
            painter.drawRoundedRect(hi, 3.0, 3.0)
            painter.setBrush(token_qcolor("error", colors))
            painter.drawEllipse(QPointF(ed.left() + 9, hi.center().y()), 3.0, 3.0)
            for idx, dy in enumerate((-15, 0, 15)):
                ly = ed.center().y() + dy - 1.5
                painter.setBrush(warn if idx == 1 else muted)
                painter.drawRoundedRect(QRectF(ed.left() + 18, ly, ed.width() * (0.58 if idx == 1 else 0.42), 3.5), 1.7, 1.7)
        else:
            # Gallery / More templates 2x2 grid motif + arrow
            for gx in (0, 1):
                for gy in (0, 1):
                    cell = QRectF(cx - 28 + gx * 30, cy - 19 + gy * 21, 24, 16)
                    painter.setPen(QPen(accent if (gx + gy) == 1 else muted, 1.2))
                    painter.setBrush(token_qcolor("surface", colors, 200))
                    painter.drawRoundedRect(cell, 4.0, 4.0)
            tri = QPolygonF([QPointF(cx + 34, cy), QPointF(cx + 28, cy - 5), QPointF(cx + 28, cy + 5)])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawPolygon(tri)


def clamp_dialog_to_screen(
    dialog: QWidget,
    owner: Optional[QWidget] = None,
    *,
    size_tier: Optional[str] = None,
    preferred_height: Optional[int] = None,
) -> QRect:
    """Centre ``dialog`` on ``owner`` and clamp to <= 90% of QScreen.availableGeometry().

    ``size_tier`` supports ``'S'`` (420 px), ``'M'`` (640 px), and ``'L'`` (880 px).
    """
    tiers = {"S": 420, "M": 640, "L": 880}
    screen = None
    if owner is not None:
        screen = owner.screen() or QGuiApplication.screenAt(owner.frameGeometry().center())
    if screen is None:
        screen = dialog.screen() or QGuiApplication.primaryScreen()
    avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1366, 768)

    max_w = max(320, int(avail.width() * 0.94))
    max_h = max(280, int(avail.height() * 0.90))

    target_w = tiers.get((size_tier or "").upper(), dialog.width() or dialog.sizeHint().width() or 560)
    target_h = preferred_height or dialog.height() or dialog.sizeHint().height() or 420

    # Relax minimum sizes when running on high-DPI small displays (e.g. 1366x768 @ 150% -> 911x512 logical).
    if dialog.minimumWidth() > max_w:
        dialog.setMinimumWidth(max_w)
    if dialog.minimumHeight() > max_h:
        dialog.setMinimumHeight(max_h)

    w = min(max_w, max(dialog.minimumWidth(), target_w))
    h = min(max_h, max(dialog.minimumHeight(), target_h))

    if owner is not None and owner.isVisible():
        og = owner.frameGeometry()
        x = og.center().x() - w // 2
        y = og.center().y() - h // 2
    else:
        x = avail.center().x() - w // 2
        y = avail.center().y() - h // 2

    x = max(avail.left() + 8, min(x, avail.right() - w - 8))
    y = max(avail.top() + 8, min(y, avail.bottom() - h - 8))
    geom = QRect(x, y, w, h)
    dialog.setGeometry(geom)
    return geom


@dataclass
class ToolTabSpec:
    """Metadata for a non-file tool tab hosted in the Lab tab strip."""

    tool_id: str
    title: str
    icon: str
    widget: QWidget


class AnimatedFold(QFrame):
    """Reusable collapsible section using Stage 2 clip-without-squash motion (R2-4).

    Animates ``body.maximumHeight`` while holding inner ``_content`` at its natural
    height so controls clip cleanly instead of squashing vertically.
    """

    toggled = Signal(bool)

    def __init__(self, title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsFold")
        self.title = title
        self._open = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.header = QToolButton(self)
        self.header.setObjectName("foldHeader")
        self.header.setText(title)
        self.header.setCheckable(True)
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header.setMinimumHeight(30)
        chrome.bind_icon(self.header, "chevron-right", role="muted", size=13)
        lay.addWidget(self.header)

        self.body = QWidget(self)
        self.body.setObjectName("foldBody")
        body_lay = QVBoxLayout(self.body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)

        self._content = QWidget(self.body)
        self._content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.content_layout = QVBoxLayout(self._content)
        self.content_layout.setContentsMargins(8, 6, 8, 6)
        self.content_layout.setSpacing(6)
        body_lay.addWidget(self._content, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.body)

        self._height_anim = QPropertyAnimation(self.body, b"maximumHeight", self)
        self._height_anim.setEasingCurve(_motion.ease_in_out())
        self._height_anim.finished.connect(self._on_anim_finished)
        self.body.setMaximumHeight(0)
        self.body.hide()
        self.header.toggled.connect(lambda on: self._show(on, animate=True))
        self._show(False, animate=False)

    def is_open(self) -> bool:
        return self._open

    def set_open(self, on: bool, *, animate: bool = True) -> None:
        want = bool(on)
        if self.header.isChecked() != want:
            self.header.blockSignals(True)
            self.header.setChecked(want)
            self.header.blockSignals(False)
            self._show(want, animate=animate)
        elif self._open != want:
            self._show(want, animate=animate)

    def _on_anim_finished(self) -> None:
        self._content.setMinimumHeight(0)
        if self._open:
            self.body.setMaximumHeight(16777215)
        else:
            self.body.setMaximumHeight(0)
            self.body.hide()

    def _show(self, on: bool, *, animate: bool) -> None:
        was_open = self._open
        self._open = bool(on)
        if animate and was_open != self._open:
            _motion.animate_icon_swap(self.header, "chevron-down" if self._open else "chevron-right", role="muted", size=13)
        else:
            chrome.set_icon_name(self.header, "chevron-down" if self._open else "chevron-right", role="muted")
        self._height_anim.stop()
        if not animate or _motion.is_reduced_motion() or _motion.is_motion_suppressed():
            self._content.setMinimumHeight(0)
            if self._open:
                self.body.show()
                self.body.setMaximumHeight(16777215)
            else:
                self.body.setMaximumHeight(0)
                self.body.hide()
            if was_open != self._open:
                self.toggled.emit(self._open)
            return

        if self._content.layout() is not None:
            self._content.layout().activate()
        full_h = max(1, self._content.sizeHint().height())
        if self._open:
            self.body.show()
            cur_h = self.body.height() if self.body.maximumHeight() < 16777215 else 0
            self._content.setMinimumHeight(full_h)
            self._height_anim.setDuration(_motion.duration_for("dur-base"))
            self._height_anim.setStartValue(cur_h)
            self._height_anim.setEndValue(full_h)
        else:
            cur_h = self.body.height() if self.body.isVisible() else full_h
            self._content.setMinimumHeight(full_h)
            self._height_anim.setDuration(_motion.duration_for("dur-base", is_exit=True))
            self._height_anim.setStartValue(max(0, cur_h))
            self._height_anim.setEndValue(0)
        self._height_anim.start()
        if was_open != self._open:
            self.toggled.emit(self._open)


class ToolTabRegistry:
    """Track non-file tool tabs (Benchmark, Complexity Studio, Visualizer, Settings, etc.)
    alongside file buffers in the Lab tab strip, preserving widget state across tab switches.
    """

    PREFIX = "tool::"

    def __init__(self) -> None:
        self._tabs: dict[str, ToolTabSpec] = {}
        self._order: list[str] = []

    @classmethod
    def make_key(cls, tool_id: str) -> str:
        return f"{cls.PREFIX}{tool_id}"

    @classmethod
    def is_tool_key(cls, key: str) -> bool:
        return isinstance(key, str) and key.startswith(cls.PREFIX)

    @classmethod
    def parse_tool_id(cls, key: str) -> str:
        return key[len(cls.PREFIX) :] if cls.is_tool_key(key) else ""

    def register_or_activate(self, tool_id: str, title: str, icon: str, factory: Callable[[], QWidget]) -> ToolTabSpec:
        if tool_id in self._tabs:
            spec = self._tabs[tool_id]
            spec.title = title
            if tool_id not in self._order:
                self._order.append(tool_id)
            return spec
        widget = factory()
        spec = ToolTabSpec(tool_id=tool_id, title=title, icon=icon, widget=widget)
        self._tabs[tool_id] = spec
        self._order.append(tool_id)
        return spec

    def get(self, tool_id: str) -> Optional[ToolTabSpec]:
        return self._tabs.get(tool_id)

    def close(self, tool_id: str, *, destroy: bool = False) -> Optional[ToolTabSpec]:
        if tool_id in self._order:
            self._order.remove(tool_id)
        if destroy:
            spec = self._tabs.pop(tool_id, None)
            if spec is not None:
                spec.widget.deleteLater()
            return spec
        return self._tabs.get(tool_id)

    def open_specs(self) -> list[ToolTabSpec]:
        return [self._tabs[tid] for tid in self._order if tid in self._tabs]

