from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRect, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.presenter_timer import format_clock, timer_display_seconds
from application.powerpoint_diagnosis import is_fallback_error
from contracts.enums import (
    AnnotationTool,
    BackendMode,
    BlankKind,
    CapabilityName,
    CapabilityStatus,
    SessionState,
    TargetPane,
    WindowMode,
)
from contracts.ports import Clock, Scheduler
from contracts.view_states import PresentationViewState, SlideSummary
from domain.presentation_state import NavSnapshot, step_label
from theme.icons import IconProvider
from theme.tokens import ThemeTokens
import ui.labels.presenter as L
from ui import chrome
from ui.widgets.mini_filmstrip import MiniFilmstrip
from ui.widgets.step_dots import StepDots
from ui.slide_badges import decorate_item, sorter_signature
from ui.overlays.annotation_overlay import AnnotationOverlay
from ui.overlays.annotation_palette import AnnotationPalette
from ui.overlays.touch_ink import TouchInkWatcher
from ui.live_show_host import EmbedTarget, LiveShowHost


from ui import motion as _motion

BUILD_MS = _motion.token_ms("slide_build")
TRANSITION_MS = _motion.token_ms("slide_transition")


class _StageCanvas(QWidget):
    """16:9 letterboxed stage host rendering slide stills, outlines, blank curtains, or COM target rect."""

    geometry_changed = Signal()
    attach_requested = Signal()
    retry_requested = Signal()
    static_fallback_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("stageCanvas")
        self.setAccessibleName("Presentation slide stage")
        self._state = PresentationViewState()
        self._letterbox_color = QColor(14, 16, 20)
        self._surface_color = QColor(26, 30, 37)
        self._text_color = QColor(231, 234, 240)
        self._muted_color = QColor(162, 172, 186)
        self._accent_color = QColor(120, 162, 255)
        self._cached_still_path = ""
        self.on_projector = False  # the students' copy: edge to edge, and no still under a live show
        self._cached_pixmap: Optional[QPixmap] = None
        self._temp_slide: Optional[QPixmap] = None  # P3-26 whiteboard/image shown as a slide

        # Motion: bullet builds fade + rise in, slide changes cross-fade.
        self._reduced_motion = False
        self._build_from = 0  # bullets at index >= this are mid-reveal
        self._build_t = 1.0
        self._build_anim = QVariantAnimation(self)
        self._build_anim.setDuration(BUILD_MS)
        self._build_anim.setStartValue(0.0)
        self._build_anim.setEndValue(1.0)
        self._build_anim.setEasingCurve(_motion.ease_out())
        self._build_anim.valueChanged.connect(self._on_build_tick)
        self._prev_frame: Optional[QPixmap] = None
        self._prev_rect = QRect()
        self._trans_dir = 1
        self._trans_t = 1.0
        self._trans_anim = QVariantAnimation(self)
        self._trans_anim.setDuration(TRANSITION_MS)
        self._trans_anim.setStartValue(0.0)
        self._trans_anim.setEndValue(1.0)
        self._trans_anim.setEasingCurve(_motion.ease_out())
        self._trans_anim.valueChanged.connect(self._on_trans_tick)
        self._trans_anim.finished.connect(self._drop_prev_frame)

        # Centered Empty / Error overlay card
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.card = QFrame(self)
        self.card.setObjectName("cardSurface")
        self.card.setMaximumWidth(420)
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(24, 20, 24, 20)
        cl.setSpacing(10)

        self.card_title = QLabel("No Presentation Attached", self.card)
        tf = QFont(self.font())
        tf.setPixelSize(16)
        tf.setWeight(QFont.Weight.DemiBold)
        self.card_title.setFont(tf)
        self.card_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.card_body = QLabel(
            "Attach a PowerPoint (.pptx) deck to run live animations or browse slides side by side with your code.",
            self.card,
        )
        self.card_body.setWordWrap(True)
        self.card_body.setAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_row = QHBoxLayout()
        self.btn_attach = QPushButton("Attach slides…", self.card)
        self.btn_attach.setObjectName("primaryButton")
        self.btn_attach.clicked.connect(self.attach_requested.emit)
        self.btn_retry = QPushButton("Retry PowerPoint", self.card)
        self.btn_retry.clicked.connect(self.retry_requested.emit)
        self.btn_static = QPushButton("Use Outline View", self.card)
        self.btn_static.clicked.connect(self.static_fallback_requested.emit)
        btn_row.addWidget(self.btn_attach)
        btn_row.addWidget(self.btn_retry)
        btn_row.addWidget(self.btn_static)

        cl.addWidget(self.card_title)
        cl.addWidget(self.card_body)
        cl.addLayout(btn_row)
        layout.addWidget(self.card)
        # Live PowerPoint is embedded here (a native child), filling the 16:9 slide area.
        self.show_host = LiveShowHost(self)
        self._refresh_card()

    def is_live_embedded(self) -> bool:
        return self.show_host.isVisibleTo(self)

    def set_live_embedded(self, on: bool) -> None:
        """Show the native box for live PowerPoint (only while a live show is aligned here)."""
        if bool(on) == self.is_live_embedded():
            return
        if on:
            self.show_host.setGeometry(self.slide_viewport_rect())
            self.show_host.show()
        else:
            self.show_host.hide()

    def embed_target(self) -> EmbedTarget:
        """Native parent + size for the slide show, kept in step with the slide area."""
        r = self.slide_viewport_rect()
        if self.show_host.geometry() != r:
            self.show_host.setGeometry(r)
        return self.show_host.target()

    def set_colors(self, colors: dict[str, str]) -> None:
        for attr, key in (
            ("_letterbox_color", "stage-letterbox"),
            ("_surface_color", "surface"),
            ("_text_color", "text"),
            ("_muted_color", "text-muted"),
            ("_accent_color", "accent"),
        ):
            c = QColor(colors.get(key, ""))
            if c.isValid():
                setattr(self, attr, c)
        self.update()

    def set_reduced_motion(self, reduced: bool) -> None:
        self._reduced_motion = bool(reduced)
        if self._reduced_motion:
            self._build_anim.stop()
            self._trans_anim.stop()
            self._build_t = self._trans_t = 1.0
            self._prev_frame = None
            self.update()

    def visible_bullet_count(self, state: Optional[PresentationViewState] = None) -> int:
        """How many bullets of the current slide the build step has revealed."""
        st = state or self._state
        if not (1 <= st.slide_index <= len(st.slides)):
            return 0
        total = len(st.slides[st.slide_index - 1].bullets)
        steps, step = st.step_count, st.step_index
        if not steps or step is None or total == 0:
            return total
        step = max(0, min(int(step), int(steps)))
        if steps == total:
            return step
        return min(total, round(step * total / steps))

    def _animatable(self, state: PresentationViewState) -> bool:
        if self._reduced_motion or not self.isVisible():
            return False
        if state.backend_mode is BackendMode.COM_LIVE and state.window_mode is WindowMode.ALIGNED:
            return False  # the real PowerPoint window animates itself
        return bool(state.deck_name) and state.session_state is not SessionState.ERROR

    def _on_build_tick(self, value) -> None:
        self._build_t = float(value)
        self.update(self.slide_viewport_rect())

    def _on_trans_tick(self, value) -> None:
        self._trans_t = float(value)
        self.update(self.slide_viewport_rect().adjusted(-40, -30, 40, 30))

    def _drop_prev_frame(self) -> None:
        self._prev_frame = None
        self._trans_t = 1.0
        self.update()

    def _begin_motion(self, old: PresentationViewState, new: PresentationViewState) -> None:
        if not self._animatable(new):
            return
        slide_changed = old.deck_name == new.deck_name and old.slide_index != new.slide_index and old.slide_index > 0
        blank_changed = old.blank is not new.blank or old.end_of_show != new.end_of_show
        if slide_changed or blank_changed:
            # Snapshot what is on screen now; it fades out over the new slide.
            rect = self.slide_viewport_rect()
            frame = self.grab(rect)
            if not frame.isNull():
                self._prev_frame = frame
                self._prev_rect = rect
                self._trans_dir = 1 if new.slide_index >= old.slide_index else -1
                self._trans_t = 0.0
                self._trans_anim.stop()
                self._trans_anim.start()
            self._build_anim.stop()
            self._build_t = 1.0
            return
        if old.deck_name == new.deck_name and old.slide_index == new.slide_index:
            before = self.visible_bullet_count(old)
            after = self.visible_bullet_count(new)
            if after > before:
                self._build_from = before
                self._build_t = 0.0
                self._build_anim.stop()
                self._build_anim.start()

    def apply_state(self, state: PresentationViewState) -> None:
        old = self._state
        self._begin_motion(old, state)
        self._state = state
        if state.current_still_path != self._cached_still_path:
            self._cached_still_path = state.current_still_path
            self._cached_pixmap = None
            if state.current_still_path and Path(state.current_still_path).is_file():
                pm = QPixmap(state.current_still_path)
                if not pm.isNull():
                    self._cached_pixmap = pm
        self._refresh_card()
        self.update()

    @property
    def see_through(self) -> bool:
        """The laptop's panel shows around the slide; the students' copy has its own solid surround."""
        return not self.on_projector

    def slide_viewport_rect(self) -> QRect:
        """Compute centered 16:9 letterbox rectangle in widget-local logical coordinates."""
        w = max(1, self.width())
        h = max(1, self.height())
        margin = 0 if self.on_projector else 14 if w > 360 else 8
        aw = max(1, w - 2 * margin)
        ah = max(1, h - 2 * margin)
        tw = aw
        th = round(aw * 9.0 / 16.0)
        if th > ah:
            th = ah
            tw = round(ah * 16.0 / 9.0)
        x = (w - tw) // 2
        y = (h - th) // 2
        return QRect(x, y, max(1, tw), max(1, th))

    def global_slide_rect(self) -> tuple[tuple[int, int, int, int], float]:
        """Return ((global_x, global_y, w, h), dpr) for external PowerPoint HWND alignment."""
        r = self.slide_viewport_rect()
        tl = self.mapToGlobal(QPoint(r.x(), r.y()))
        return ((tl.x(), tl.y(), r.width(), r.height()), float(self.devicePixelRatioF()))

    def set_temp_slide(self, pixmap: Optional[QPixmap]) -> None:
        """P3-26: show a whiteboard/image as a temporary slide (never written into the .pptx)."""
        self._temp_slide = pixmap if pixmap is not None and not pixmap.isNull() else None
        self._refresh_card()
        self.update()

    @property
    def has_temp_slide(self) -> bool:
        return self._temp_slide is not None

    def _refresh_card(self) -> None:
        st = self._state
        if getattr(self, "_temp_slide", None) is not None:
            self.card.hide()
            return
        if not st.deck_name:
            self.card.show()
            self.card_title.setText("No Presentation Attached")
            self.card_body.setText(
                "Attach a PowerPoint (.pptx) deck or drop a .pptx file onto this window."
            )
            self.btn_attach.show()
            self.btn_retry.hide()
            self.btn_static.hide()
        elif st.session_state is SessionState.ERROR:
            self.card.show()
            self.card_title.setText("Presentation Needs Attention")
            self.card_body.setText(
                st.error.safe_message if st.error is not None else "PowerPoint stopped responding."
            )
            self.btn_attach.hide()
            self.btn_retry.show()
            self.btn_static.show()
        else:
            self.card.hide()

    def _stage_content_rect(self) -> tuple[float, float, float, float]:
        r = self.canvas.slide_viewport_rect()
        offset = self.canvas.mapTo(self.stage_overlay, QPoint(0, 0))
        return (
            float(r.x() + offset.x()),
            float(r.y() + offset.y()),
            float(max(1, r.width())),
            float(max(1, r.height())),
        )

    def _on_canvas_geometry_changed(self) -> None:
        self.stage_overlay.setGeometry(self.canvas_host.rect())
        self.stage_overlay.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.show_host.setGeometry(self.slide_viewport_rect())
        self.geometry_changed.emit()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self.geometry_changed.emit()

    def _paint_temp_slide(self) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if self.on_projector:
            painter.fillRect(self.rect(), self._letterbox_color)
        target = self.slide_viewport_rect()
        self._round_corners(painter, target)
        painter.fillRect(target, QColor(255, 255, 255))
        pm = self._temp_slide.scaled(target.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        painter.drawPixmap(target.x() + (target.width() - pm.width()) // 2, target.y() + (target.height() - pm.height()) // 2, pm)
        painter.end()

    def paintEvent(self, event) -> None:
        self._paint_stage(event)
        if self._prev_frame is not None and self._trans_t < 1.0:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            t = self._trans_t
            painter.setOpacity(1.0 - t)
            shift = -self._trans_dir * 28.0 * t
            painter.drawPixmap(QPointF(self._prev_rect.x() + shift, self._prev_rect.y()), self._prev_frame)
            painter.end()

    def _paint_stage(self, event) -> None:
        del event
        if self._temp_slide is not None:
            self._paint_temp_slide()
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if self.on_projector:
            painter.fillRect(self.rect(), self._letterbox_color)

        st = self._state
        if not st.deck_name or st.session_state is SessionState.ERROR:
            painter.end()
            return

        target = self.slide_viewport_rect()
        blank_area = self.rect() if self.on_projector else target

        if st.blank is BlankKind.BLACK:
            painter.fillRect(blank_area, QColor(0, 0, 0))
            painter.end()
            return
        if st.blank is BlankKind.WHITE:
            painter.fillRect(blank_area, QColor(255, 255, 255))
            painter.end()
            return

        if st.end_of_show:
            painter.fillRect(target, QColor(0, 0, 0))
            painter.setPen(QColor(240, 240, 240))
            painter.drawText(target, Qt.AlignmentFlag.AlignCenter, "End of slide show — click Next or Esc to exit")
            painter.end()
            return

        if (
            st.backend_mode is BackendMode.COM_LIVE
            and st.session_state is SessionState.RUNNING
            and st.window_mode is WindowMode.ALIGNED
            and (self.on_projector or self._cached_pixmap is None)
        ):
            # PowerPoint covers this. On the laptop it may be on the projector instead, so the slide's
            # picture is drawn there (below); never on the projector, where it would flash hidden builds.
            painter.fillRect(target, QColor(18, 20, 26))
            painter.setPen(self._muted_color)
            painter.drawText(
                target,
                Qt.AlignmentFlag.AlignCenter,
                f"Live PowerPoint Slide Show · Slide {st.slide_index} of {st.slide_count}",
            )
            painter.end()
            return

        if self._cached_pixmap is not None:
            scaled = self._cached_pixmap.scaled(
                target.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            px = target.x() + (target.width() - scaled.width()) // 2
            py = target.y() + (target.height() - scaled.height()) // 2
            self._round_corners(painter, QRect(px, py, scaled.width(), scaled.height()))
            painter.drawPixmap(px, py, scaled)
            painter.end()
            return

        # Structured Slide Outline Card (Mode D or READY without exported thumbnail)
        if self._prev_frame is not None and self._trans_t < 1.0:
            painter.translate(self._trans_dir * 28.0 * (1.0 - self._trans_t), 0.0)
        painter.save()
        self._round_corners(painter, target)
        painter.fillRect(target, self._surface_color)
        summary: Optional[SlideSummary] = None
        if 1 <= st.slide_index <= len(st.slides):
            summary = st.slides[st.slide_index - 1]

        pad = max(20, target.width() // 16)
        inner = QRectF(
            target.x() + pad,
            target.y() + pad * 0.9,
            max(40, target.width() - 2 * pad),
            max(40, target.height() - 1.8 * pad),
        )
        scale = max(0.45, min(1.6, target.height() / 300.0))

        # Title with accent bar
        if summary is not None:
            title_text = summary.title
        elif st.slide_index >= 1:
            title_text = f"Slide {st.slide_index}"
        elif st.session_state is SessionState.OPENING:
            title_text = "Opening slides…"
        else:
            title_text = "No slides yet"
        t_font = QFont(self.font())
        t_font.setPixelSize(int(max(12, min(34, 24 * scale))))
        t_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(t_font)
        fm = painter.fontMetrics()
        title_h = min(fm.height() * 2 + 4, inner.height() * 0.4)
        bar_h = fm.ascent()
        painter.fillRect(QRectF(inner.x(), inner.y() + (fm.height() - bar_h) / 2 + 1, max(3.0, 4 * scale), bar_h), self._accent_color)
        painter.setPen(self._text_color)
        title_rect = QRectF(inner.x() + 12 * scale + 4, inner.y(), inner.width() - 16 * scale, title_h)
        painter.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
            title_text,
        )
        used = painter.boundingRect(title_rect, Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, title_text).height()
        used = min(used, title_h)

        # Bullets with accent dots
        footer_h = 22 * scale
        y = inner.y() + min(title_h, used) + 16 * scale
        if summary is not None and summary.bullets:
            b_font = QFont(self.font())
            b_font.setPixelSize(int(max(10, min(22, 15 * scale))))
            painter.setFont(b_font)
            bfm = painter.fontMetrics()
            dot_r = max(2.0, 3.0 * scale)
            text_x = inner.x() + 20 * scale
            limit = inner.bottom() - footer_h
            shown = self.visible_bullet_count()
            for b_idx, raw in enumerate(summary.bullets):
                if b_idx >= shown:
                    break  # not built yet: waits for the next click
                text = raw.lstrip("•").strip()
                rising = b_idx >= self._build_from and self._build_t < 1.0
                if rising:
                    painter.save()
                    painter.setOpacity(self._build_t)
                    painter.translate(0.0, (1.0 - self._build_t) * 14.0 * scale)
                rect = QRectF(text_x, y, inner.right() - text_x, limit - y)
                if rect.height() < bfm.height():
                    break
                bound = painter.boundingRect(rect, Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, text)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(self._accent_color)
                painter.drawEllipse(QRectF(inner.x() + 4 * scale, y + bfm.height() / 2 - dot_r, 2 * dot_r, 2 * dot_r))
                painter.setPen(self._text_color)
                painter.drawText(rect, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, text)
                if rising:
                    painter.restore()
                y += bound.height() + 10 * scale
            remaining = len(summary.bullets) - shown
            if remaining > 0:
                hint_font = QFont(self.font())
                hint_font.setPixelSize(int(max(9, min(13, 10 * scale))))
                painter.setFont(hint_font)
                hint = QColor(self._muted_color)
                hint.setAlpha(150)
                painter.setPen(hint)
                painter.drawText(
                    QRectF(inner.x(), inner.bottom() - footer_h * 2.1, inner.width(), footer_h),
                    Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
                    f"Next ▸ reveals {remaining} more",
                )

        # Footer: deck name · slide counter
        f_font = QFont(self.font())
        f_font.setPixelSize(int(max(9, min(14, 10 * scale))))
        painter.setFont(f_font)
        painter.setPen(self._muted_color)
        foot = QRectF(inner.x(), inner.bottom() - footer_h, inner.width(), footer_h)
        painter.drawText(foot, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft, Path(st.deck_name).stem.replace("_", " "))
        painter.drawText(
            foot,
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
            f"{st.slide_index:02d} / {max(st.slide_count, 1):02d}",
        )
        # Progress line along the bottom edge
        if st.slide_count > 0:
            frac = max(0.0, min(1.0, st.slide_index / st.slide_count))
            painter.fillRect(QRectF(target.x(), target.bottom() - 2, target.width() * frac, 3), self._accent_color)
        painter.restore()
        painter.end()

    def _round_corners(self, painter: QPainter, target: QRect) -> None:
        """On the laptop the slide is a rounded card (as drawn); the projector shows it whole."""
        if self.on_projector:
            return
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(target), 16, 16)
        painter.setClipPath(clip)


class StagePane(QWidget):
    _live = False
    _said_above = False

    """Right presentation stage pane with capability banner, sorter, notes, and 48 px control bar (D6)."""

    attach_presentation_requested = Signal()
    start_show_requested = Signal(bool)
    end_show_requested = Signal()
    next_requested = Signal()
    prev_requested = Signal()
    goto_slide_requested = Signal(int)
    temp_slide_closed = Signal()  # P3-26
    goto_step_requested = Signal(int)  # P3-29 build-step dots
    maximise_toggled = Signal()  # P3-29 Stage-only layout
    blank_requested = Signal(object)
    clicker_toggled = Signal(bool)
    timer_toggle_requested = Signal()
    timer_reset_requested = Signal()
    reload_deck_requested = Signal()
    retry_requested = Signal()
    mode_switch_requested = Signal(object)
    com_fallback_requested = Signal()  # P1-7
    unblock_requested = Signal()  # v2.1 A13: remove the Mark of the Web, then retry
    try_powerpoint_requested = Signal()  # v2.1 A13
    stage_mode_requested = Signal()
    stage_alignment_changed = Signal(object, float)

    def __init__(
        self,
        tokens: ThemeTokens,
        clock: Clock,
        scheduler: Scheduler,
        *,
        icons: Optional[IconProvider] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("stagePane")
        self.setAccessibleName("Presentation stage pane")
        self.setMinimumWidth(tokens.size("pane_min_stage"))

        self._tokens = tokens
        self._icons = icons
        self._state = PresentationViewState()
        self._syncing = False
        self._live_elsewhere = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header: deck name, how the slides are shown (a pill with the choices), three buttons
        self.header = chrome.PaneHeader("No presentation", self)
        hdr = self.header
        self.lbl_deck = QLabel("Presentation Stage", hdr)
        self.lbl_deck.hide()  # accessible mirror of the full deck name (header title is elided)

        # v2.1 A12 (Build File 3.2.14): a red pill while students see the slides; the tooltip of the
        # name says "only you see this" the rest of the time.
        self.lbl_projection = chrome.chip(hdr, L.STAGE_PREVIEW, "chip")
        self.lbl_projection.setToolTip(L.STAGE_PREVIEW_TIP)
        self.lbl_projection.setAccessibleName("Stage: " + L.STAGE_PREVIEW)
        self.lbl_projection.hide()
        hdr.insert_after_title(self.lbl_projection)
        self.lbl_badges = chrome.chip(hdr, "", "chipAccent")
        self.lbl_badges.hide()
        hdr.insert_after_title(self.lbl_badges)
        self.lbl_temp_slide = chrome.chip(hdr, "Temporary slide", "chipLive")  # P3-26
        self.lbl_temp_slide.setToolTip("Shown for now; not added to the presentation")
        self.lbl_temp_slide.hide()
        hdr.insert_after_title(self.lbl_temp_slide)
        self.btn_close_temp = chrome.tool_button(hdr, icon="x", tip="Back to the slides")
        self.btn_close_temp.setAccessibleName("Close temporary slide")
        self.btn_close_temp.clicked.connect(self.clear_temp_slide)
        self.btn_close_temp.hide()
        hdr.insert_after_title(self.btn_close_temp)

        self.mode_combo = QComboBox(hdr)
        self.mode_combo.setObjectName("backendPill")
        self.mode_combo.setFixedHeight(24)
        self.mode_combo.setAccessibleName("Presentation backend mode")
        self.mode_combo.setToolTip("How slides are shown: live PowerPoint, exported slide images, or text outline")
        for text, mode, tip in (  # v2.1 A12: backend in words; Outline is approximate
            (L.BACKEND_POWERPOINT, BackendMode.COM_LIVE, L.BACKEND_POWERPOINT_TIP),
            (L.BACKEND_PICTURES, BackendMode.COM_STILLS, L.BACKEND_PICTURES_TIP),
            (L.BACKEND_PDF, BackendMode.LIBREOFFICE_PDF, L.BACKEND_PICTURES_TIP),
            (L.BACKEND_OUTLINE, BackendMode.OUTLINE_ONLY, L.BACKEND_OUTLINE_TIP),
        ):
            self.mode_combo.addItem(text, mode)
            self.mode_combo.setItemData(self.mode_combo.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.mode_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_combo_changed)
        self.mode_combo.currentIndexChanged.connect(self._fit_mode_pill)
        hdr.insert_after_title(self.mode_combo)

        self.btn_spot = chrome.tool_button(hdr, icon="spotlight", tip="Stage Spotlight (Ctrl+Shift+L)", checkable=True)
        self.btn_spot.setAccessibleName("Toggle stage Spotlight")
        self.btn_spot.toggled.connect(self._on_stage_spot_toggled)
        hdr.add_widget(self.btn_spot)

        self.btn_annot = chrome.tool_button(hdr, icon="highlighter", tip="Draw on the slide (Ctrl+Shift+M)", checkable=True)
        self.btn_annot.setAccessibleName("Draw on the slide")
        self.btn_annot.toggled.connect(self._on_stage_annot_toggled)
        hdr.add_widget(self.btn_annot)

        self.btn_max_stage = chrome.tool_button(hdr, icon="maximize", tip="Maximise Stage (Ctrl+Shift+2)")
        self.btn_max_stage.setAccessibleName("Maximise Stage")
        self.btn_max_stage.clicked.connect(self.maximise_toggled.emit)
        hdr.add_widget(self.btn_max_stage)

        root.addWidget(hdr)

        # Persistent Capability Banner (D6.2 — 6 variants)
        self.cap_banner = QFrame(self)
        self.cap_banner.setObjectName("bannerInfo")
        cbl = QHBoxLayout(self.cap_banner)
        cbl.setContentsMargins(12, 3, 4, 3)
        cbl.setSpacing(8)
        self.lbl_cap_icon = QLabel(self.cap_banner)
        self.lbl_cap_icon.setFixedSize(16, 16)
        cbl.addWidget(self.lbl_cap_icon)
        self.lbl_cap = QLabel("", self.cap_banner)
        self.lbl_cap.setWordWrap(True)
        cbl.addWidget(self.lbl_cap, 1)
        self._cap_dismissed_text = ""

        self.btn_reload_deck = QPushButton("Reload Deck", self.cap_banner)
        self.btn_reload_deck.clicked.connect(self.reload_deck_requested.emit)
        self.btn_reload_deck.hide()
        cbl.addWidget(self.btn_reload_deck)
        # P1-7: one-click recovery when Windows blocks PowerPoint automation.
        self.btn_cap_fallback = QPushButton("Switch to Stills / Outline", self.cap_banner)
        self.btn_cap_fallback.setAccessibleName("Switch to Stills or Outline mode")
        self.btn_cap_fallback.setToolTip("Show the deck without PowerPoint automation")
        self.btn_cap_fallback.clicked.connect(self.com_fallback_requested.emit)
        self.btn_cap_fallback.hide()
        cbl.addWidget(self.btn_cap_fallback)
        self.btn_cap_close = chrome.tool_button(self.cap_banner, icon="x", tip="Dismiss this notice", size=14)
        self.btn_cap_close.clicked.connect(self._dismiss_cap_banner)
        cbl.addWidget(self.btn_cap_close)
        self.cap_banner.hide()
        self._add_banner(root, self.cap_banner)
        # v2.1 A13 (3.1.10): why PowerPoint isn't showing the deck, and the fix.
        self.open_banner = QFrame(self)
        self.open_banner.setObjectName("bannerWarning")
        obl = QHBoxLayout(self.open_banner)
        obl.setContentsMargins(12, 3, 4, 3)
        obl.setSpacing(8)
        self.lbl_open = QLabel("", self.open_banner)
        self.lbl_open.setWordWrap(True)
        obl.addWidget(self.lbl_open, 1)
        self.btn_unblock = QPushButton(L.OPEN_UNBLOCK, self.open_banner)
        self.btn_unblock.setToolTip(L.OPEN_UNBLOCK_TIP)
        self.btn_unblock.clicked.connect(self.unblock_requested.emit)
        obl.addWidget(self.btn_unblock)
        self.btn_try_powerpoint = QPushButton(L.OPEN_TRY_POWERPOINT, self.open_banner)
        self.btn_try_powerpoint.clicked.connect(self.try_powerpoint_requested.emit)
        obl.addWidget(self.btn_try_powerpoint)
        self.btn_open_close = chrome.tool_button(self.open_banner, icon="x", tip="Dismiss this notice", size=14)
        self.btn_open_close.clicked.connect(self.open_banner.hide)
        obl.addWidget(self.btn_open_close)
        self.open_banner.hide()
        self._add_banner(root, self.open_banner)

        # Canvas Host + In-Pane AnnotationOverlay
        self.canvas_host = QWidget(self)
        chl = QVBoxLayout(self.canvas_host)
        chl.setContentsMargins(0, 0, 0, 0)
        chl.setSpacing(0)
        self.canvas = _StageCanvas(self.canvas_host)
        self.canvas.attach_requested.connect(self.attach_presentation_requested.emit)
        self.canvas.retry_requested.connect(self.retry_requested.emit)
        self.canvas.static_fallback_requested.connect(
            lambda: self.mode_switch_requested.emit(BackendMode.OUTLINE_ONLY)
        )
        self.canvas.geometry_changed.connect(self._emit_alignment)
        chl.addWidget(self.canvas, 1)

        self.stage_overlay = AnnotationOverlay(
            TargetPane.STAGE,
            clock,
            scheduler,
            {},
            self.canvas_host,
        )
        self.stage_overlay.set_content_rect_provider(self._stage_content_rect)
        self.canvas.geometry_changed.connect(self._on_canvas_geometry_changed)
        self.stage_overlay.raise_()
        root.addWidget(self.canvas_host, 1)

        # Collapsible Slide Sorter Drawer
        self.sorter_list = QListWidget(self)
        self.sorter_list.setFlow(QListWidget.Flow.LeftToRight)
        self.sorter_list.setFixedHeight(84)
        self.sorter_list.setIconSize(QSize(64, 36))  # P3-30 thumbnails / hidden badge
        self.sorter_list.setAccessibleName("All slides")
        self.sorter_list.itemActivated.connect(self._on_sorter_item_activated)
        self.sorter_list.itemClicked.connect(self._on_sorter_item_activated)
        self.sorter_list.hide()
        root.addWidget(self.sorter_list)

        # Collapsible Speaker Notes Strip
        self.speaker_notes_box = QPlainTextEdit(self)
        self.speaker_notes_box.setReadOnly(True)
        self.speaker_notes_box.setMaximumHeight(110)
        self.speaker_notes_box.setPlaceholderText("No speaker notes on this slide.")
        self.speaker_notes_box.setAccessibleName("Speaker notes")
        self.speaker_notes_box.hide()
        root.addWidget(self.speaker_notes_box)

        # v2.0 (spec 2.8): horizontal mini thumbnail filmstrip replacing numeric spin_goto.
        self.filmstrip = MiniFilmstrip(self)
        self.filmstrip.slide_clicked.connect(self.goto_slide_requested.emit)
        self.filmstrip.hide()
        root.addWidget(self.filmstrip)

        # 48 px Stage Control Bar:  [<] Preview · X / Y ...  [#] [B][W] [clicker] 00:00 [timer] [Present] [>]
        self.ctrl_bar = QFrame(self)
        self.ctrl_bar.setObjectName("stageControlBar")
        self.ctrl_bar.setFixedHeight(tokens.size("stage_bar"))
        bar = QHBoxLayout(self.ctrl_bar)
        bar.setContentsMargins(7, 0, 14, 0)
        bar.setSpacing(3)

        nav_sz = 32
        self.btn_prev = QToolButton(self.ctrl_bar)
        self.btn_prev.setObjectName("iconButton")
        self.btn_prev.setFixedSize(nav_sz, nav_sz)
        self.btn_prev.setAccessibleName("Previous animation step or slide")
        self.btn_prev.setToolTip("Previous step (Alt+Left)")
        self.btn_prev.clicked.connect(self.prev_requested.emit)
        chrome.bind_icon(self.btn_prev, "chevron-left", role="text", size=16)
        bar.addWidget(self.btn_prev)

        self.lbl_position = QLabel("No deck", self.ctrl_bar)
        self.lbl_position.setObjectName("positionLabel")
        self.lbl_position.setAccessibleName("Slide and animation step indicator")
        self.lbl_position.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.lbl_position)
        self.btn_next = QToolButton(self.ctrl_bar)
        self.btn_next.setObjectName("iconButton")
        self.btn_next.setFixedSize(nav_sz, nav_sz)
        self.btn_next.setAccessibleName("Next animation step or slide")
        self.btn_next.setToolTip("Next step (Alt+Right)")
        self.btn_next.clicked.connect(self.next_requested.emit)
        chrome.bind_icon(self.btn_next, "chevron-right", role="text", size=16)
        bar.addWidget(self.btn_next)
        self.step_dots = StepDots(self.ctrl_bar)
        self.step_dots.step_clicked.connect(self.goto_step_requested.emit)
        bar.addWidget(self.step_dots)
        bar.addWidget(chrome.divider(self.ctrl_bar))

        self.btn_sorter = chrome.tool_button(self.ctrl_bar, icon="layout-grid", tip="All slides (Alt+S)", checkable=True)
        self.btn_sorter.setAccessibleName("Toggle slide sorter")
        self.btn_sorter.toggled.connect(lambda on: self.sorter_list.setVisible(on))
        bar.addWidget(self.btn_sorter)

        self.btn_notes = chrome.tool_button(self.ctrl_bar, icon="sticky-note", tip="Speaker notes (Alt+N)", checkable=True)
        self.btn_notes.setAccessibleName("Toggle speaker notes")
        self.btn_notes.toggled.connect(lambda on: self.speaker_notes_box.setVisible(on))
        bar.addWidget(self.btn_notes)

        
        self.btn_black = chrome.tool_button(self.ctrl_bar, text="B", tip="Blank screen black (Alt+Shift+B)", checkable=True)
        self.btn_black.setAccessibleName("Blank screen black")
        self.btn_black.setObjectName("outlineButton")
        self.btn_black.clicked.connect(lambda: self.blank_requested.emit(BlankKind.BLACK))
        bar.addWidget(self.btn_black)

        self.btn_white = chrome.tool_button(self.ctrl_bar, text="W", tip="Blank screen white (Alt+Shift+W)", checkable=True)
        self.btn_white.setAccessibleName("Blank screen white")
        self.btn_white.setObjectName("outlineButton")
        self.btn_white.clicked.connect(lambda: self.blank_requested.emit(BlankKind.WHITE))
        bar.addWidget(self.btn_white)

        self.btn_clicker = chrome.tool_button(
            self.ctrl_bar, icon="mouse-pointer", tip="Clicker mode: presenter remote PageUp/PageDown work everywhere",
            checkable=True,
        )
        self.btn_clicker.setAccessibleName("Clicker mode")
        self.btn_clicker.toggled.connect(self.clicker_toggled.emit)
        bar.addWidget(self.btn_clicker)

        self.btn_timer = chrome.tool_button(self.ctrl_bar, icon="timer", tip="Start / Pause Presenter Timer (Alt+Shift+T)")
        self.btn_timer.setAccessibleName("Start or pause presenter timer")
        self.btn_timer.clicked.connect(self.timer_toggle_requested.emit)
        bar.addWidget(self.btn_timer)

        self.lbl_timer = QLabel("00:00", self.ctrl_bar)
        self.lbl_timer.setObjectName("mutedLabel")
        self.lbl_timer.setAccessibleName("Presenter timer")
        self.lbl_timer.setMinimumWidth(42)
        bar.addWidget(self.lbl_timer)

        self.btn_start_end = QPushButton("Present", self.ctrl_bar)
        self.btn_start_end.setObjectName("primaryButton")
        self.btn_start_end.setToolTip("Present the lesson, or end the slide show (F5 / Esc)")
        self.btn_start_end.setAccessibleName("Start or end slide show")
        self.btn_start_end.clicked.connect(self._on_start_or_end_clicked)
        chrome.decorate(self.btn_start_end, "play", role="on-accent", size=14)
        # The global command bar owns the visible Present button; this one stays as the
        # pane-local action for keyboard focus zones and standalone use.
        self.btn_start_end.setVisible(False)
        bar.addWidget(self.btn_start_end)

        root.addSpacing(8)
        root.addWidget(self.ctrl_bar, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(12)

        # Floating Stage Annotation Palette
        self.palette_overlay = AnnotationPalette(icons, self)
        self.palette_overlay.hide()
        self.palette_overlay.set_anchor(self)
        self._wire_palette()
        self.stage_touch = TouchInkWatcher(self.stage_overlay, [self.canvas])

    @staticmethod
    def _add_banner(root: QVBoxLayout, banner: QFrame) -> None:
        """In line with the slide, not across the whole panel."""
        row = QHBoxLayout()
        row.setContentsMargins(14, 0, 14, 0)
        row.addWidget(banner)
        root.addLayout(row)

    def _fit_mode_pill(self, *_args) -> None:
        """As wide as the choice shown, not as the longest one in the list."""
        words = self.mode_combo.fontMetrics().horizontalAdvance(self.mode_combo.currentText())
        self.mode_combo.setFixedWidth(words + 54)

    def _wire_palette(self) -> None:
        self.palette_overlay.tool_selected.connect(self._on_palette_tool)
        self.palette_overlay.brush_selected.connect(self.stage_overlay.set_brush)
        self.palette_overlay.pin_requested.connect(self.stage_overlay.pin_last_mark)
        self.palette_overlay.duration_selected.connect(self.stage_overlay.set_duration)
        self.palette_overlay.clear_requested.connect(self.stage_overlay.clear_all)
        self.palette_overlay.exit_requested.connect(self._end_annotation_session)
        self.palette_overlay.spotlight_toggled.connect(lambda on: self.btn_spot.setChecked(on))
        self.palette_overlay.spotlight_pin_toggled.connect(self.stage_overlay.toggle_spotlight_pin)
        self.palette_overlay.spotlight_config_changed.connect(self.stage_overlay.configure_spotlight)
        self.stage_overlay.spotlight_changed.connect(self._on_spotlight_state_changed)

    def _on_palette_tool(self, tool: AnnotationTool) -> None:
        self.stage_overlay.set_tool(tool)
        if tool is AnnotationTool.SPOTLIGHT:
            self.btn_spot.setChecked(True)

    def _end_annotation_session(self) -> None:
        """Done / Esc: annotate and Spotlight both off, toolbar hidden."""
        self.btn_annot.setChecked(False)
        self.btn_spot.setChecked(False)
        self.palette_overlay.set_session_active(False)

    def _on_stage_annot_toggled(self, on: bool) -> None:
        self.stage_overlay.set_armed(on)
        if not on and self.btn_spot.isChecked():
            # Switching annotate off from its button ends the session the toolbar belongs to.
            self.btn_spot.setChecked(False)
        self.palette_overlay.set_session_active(on or self.stage_overlay.spotlight_machine.active)

    def _on_stage_spot_toggled(self, on: bool) -> None:
        self.stage_overlay.set_spotlight_active(on)
        self.palette_overlay.sync_spotlight_state(self.stage_overlay.spotlight_view_state())
        self.palette_overlay.set_session_active(on or self.btn_annot.isChecked())

    def _on_spotlight_state_changed(self, st) -> None:
        if self.btn_spot.isChecked() != st.active:
            self.btn_spot.blockSignals(True)
            self.btn_spot.setChecked(st.active)
            self.btn_spot.blockSignals(False)
        self.palette_overlay.sync_spotlight_state(st)

    def apply_theme(self, colors: dict[str, str], annot_colors: dict[str, str], spot_tokens: dict[str, object]) -> None:
        self.canvas.set_colors(colors)
        self.stage_overlay.set_colors(annot_colors)
        self.stage_overlay.set_spotlight_tokens(spot_tokens)

    def show_temp_slide(self, image, label: str = "Temporary slide") -> None:
        """P3-26: put a whiteboard or image on the Stage as a slide (all backends)."""
        from PySide6.QtGui import QImage

        pm = QPixmap.fromImage(image) if isinstance(image, QImage) else image
        self.canvas.set_temp_slide(pm)
        self.lbl_temp_slide.setText(label)
        self.lbl_temp_slide.show()
        self.btn_close_temp.show()
        self._emit_alignment()  # the temporary slide covers live PowerPoint

    def clear_temp_slide(self) -> None:
        if self.canvas.has_temp_slide:
            self.canvas.set_temp_slide(None)
            self.lbl_temp_slide.hide()
            self.btn_close_temp.hide()
            self.temp_slide_closed.emit()
            self._emit_alignment()

    @property
    def has_temp_slide(self) -> bool:
        return self.canvas.has_temp_slide

    def set_open_problem(self, problem) -> None:
        """A13: a DeckOpenProblem (info None hides the banner)."""
        info = getattr(problem, "info", None)
        if info is None:
            self.open_banner.hide()
            return
        self.lbl_open.setText(info.safe_message)
        self.btn_unblock.setVisible(bool(getattr(problem, "can_unblock", False)))
        self.btn_try_powerpoint.setVisible(info.code not in ("DECK_NOT_FOUND",))
        self.open_banner.show()

    def set_projection(self, output: Optional[str]) -> None:
        """None: only a preview here. A name (or ""): live on the projector of that output."""
        live = output is not None
        self._live = live
        text = L.stage_live(output or "") if live else L.STAGE_PREVIEW
        self.lbl_projection.setText(text)
        self.lbl_projection.setVisible(live and not self._said_above)
        self.header.lbl_title.setAccessibleDescription(text if live else L.STAGE_PREVIEW_TIP)
        self.lbl_projection.setToolTip(text if live else L.STAGE_PREVIEW_TIP)
        self.lbl_projection.setAccessibleName("Stage: " + text)
        name = "chipLive" if live else "chip"
        if self.lbl_projection.objectName() != name:
            self.lbl_projection.setObjectName(name)
            self.lbl_projection.style().unpolish(self.lbl_projection)
            self.lbl_projection.style().polish(self.lbl_projection)

    def set_live_said_above(self, on: bool) -> None:
        """The show bar over this pane says Live already."""
        self._said_above = on
        self.lbl_projection.setVisible(self._live and not on)

    def set_maximised(self, on: bool) -> None:
        """P3-29: header button shows Restore when the Stage fills the window."""
        chrome.set_icon_name(self.btn_max_stage, "shrink" if on else "maximize")
        self.btn_max_stage.setToolTip("Code and slides side by side (Ctrl+Shift+2)" if on else "Slides only (Ctrl+Shift+2)")
        self.btn_max_stage.setAccessibleName("Restore split layout" if on else "Maximise Stage")

    def apply_state(self, state: PresentationViewState) -> None:
        """Render authoritative PresentationViewState across banner, canvas, sorter, and bar."""
        old = self._state
        if self.has_temp_slide and old is not None and (
            state.slide_index != old.slide_index or state.deck_name != old.deck_name
        ):
            # P3-26: navigating, closing the deck or switching project returns to the slides
            # (slide 0 -> 0 on close_project is caught by the deck change).
            self.clear_temp_slide()
        self._syncing = True
        try:
            self._state = state
            self.lbl_deck.setText(state.deck_name or "Presentation Stage")
            self.header.set_title(state.deck_name or "No presentation")
            self.lbl_badges.setText(" · ".join(b.upper() for b in state.badges))
            self.lbl_badges.setVisible(bool(state.badges))
            self.mode_combo.setVisible(bool(state.deck_name))
            self.canvas.apply_state(state)

            # Sync mode combo
            m_idx = self.mode_combo.findData(state.backend_mode)
            if m_idx >= 0:
                self.mode_combo.setCurrentIndex(m_idx)

            # Update Capability Banner (D6.2 6 variants)
            self._update_capability_banner(state)

            # Update Sorter
            sig = sorter_signature(state.slides)
            if getattr(self, "_sorter_sig", None) != sig:  # P3-30: rebuild on hidden/title/thumb changes too
                self._sorter_sig = sig
                self.sorter_list.clear()
                for s in state.slides:
                    self.sorter_list.addItem(decorate_item(QListWidgetItem(), s))
            if 1 <= state.slide_index <= self.sorter_list.count():
                self.sorter_list.setCurrentRow(state.slide_index - 1)

            # Update Speaker Notes
            self.speaker_notes_box.setPlainText(state.current_notes or "")

            # Update mini filmstrip (spec 2.8)
            has_deck = bool(state.deck_name)
            show_strip = has_deck and len(state.slides) > 0
            self.filmstrip.setVisible(show_strip)
            if show_strip:
                self.filmstrip.set_slides(state.slides, state.slide_index or 1)

            # Update Control Bar
            running = state.session_state is SessionState.RUNNING
            self.btn_start_end.setEnabled(
                has_deck
                and state.backend_mode is not BackendMode.NONE
                and state.session_state in (SessionState.READY, SessionState.RUNNING)
            )
            self.btn_start_end.setText("End Show" if running else "Present")
            chrome.set_icon_name(self.btn_start_end, "square-filled" if running else "play")

            # Spec 2.8: pre-show navigation works on all backends (including COM_LIVE when Ready).
            can_nav = has_deck and state.backend_mode is not BackendMode.NONE
            self.btn_prev.setEnabled(can_nav and state.slide_count > 0)
            self.btn_next.setEnabled(can_nav and state.slide_count > 0)

            steps_sup = (
                state.capabilities.get(CapabilityName.STEP_COUNT.value) is not None
                and state.capabilities[CapabilityName.STEP_COUNT.value].status
                is CapabilityStatus.SUPPORTED
                # Live steps mean nothing once the show has ended: it read "Step 3 of 4" after End Show.
                and (running or state.backend_mode is not BackendMode.COM_LIVE)
            )
            snap = (
                NavSnapshot(
                    slide=state.slide_index,
                    slide_count=state.slide_count,
                    click_index=state.step_index,
                    click_count=state.step_count,
                    running=running,
                    end_of_show=state.end_of_show,
                )
                if state.slide_count > 0
                else None
            )
            if has_deck and not running and state.slide_count > 0:
                pos_text = f"{max(1, state.slide_index)} of {state.slide_count}"
            else:
                pos_text = step_label(snap, steps_supported=steps_sup, no_response=state.no_response) or (
                    "Ready" if has_deck else "No presentation"
                )
            self.lbl_position.setText(pos_text)
            self.step_dots.set_steps(
                state.step_count if steps_sup else None, state.step_index,
                # At the end-of-show screen the first Previous only leaves that screen,
                # so a dot click would land one step off: wait until back on the slide.
                enabled=can_nav and state.blank is BlankKind.NONE and not state.end_of_show,
            )

            self.btn_black.setVisible(running)
            self.btn_white.setVisible(running)
            self.btn_black.setEnabled(running)
            self.btn_white.setEnabled(running)
            self.btn_black.setChecked(state.blank is BlankKind.BLACK)
            self.btn_white.setChecked(state.blank is BlankKind.WHITE)
            self.btn_clicker.setChecked(state.clicker_mode)

            self.lbl_timer.setText(format_clock(timer_display_seconds(state.timer)))
            self._emit_alignment()
        finally:
            self._syncing = False

    def _update_capability_banner(self, st: PresentationViewState) -> None:
        if not st.deck_name:
            self.cap_banner.hide()
            return
        # Visibility is decided once, at the end: showing it here and hiding it again below
        # (a dismissed notice) resized the slide area on every poll and shook live PowerPoint.
        self.btn_reload_deck.setVisible(st.deck_changed_on_disk)
        self.btn_cap_fallback.setVisible(
            st.session_state is SessionState.ERROR
            and st.error is not None
            and is_fallback_error(st.error.code, st.error.recovery_action)
        )

        if st.session_state is SessionState.ERROR:
            self.cap_banner.setObjectName("bannerError")
            msg = st.error.safe_message if st.error else "PowerPoint closed unexpectedly."
            self.lbl_cap.setText(msg)
        elif st.session_state is SessionState.OPENING:
            # Was "Separate Slide Show Window" with a "Slide 0" card while PowerPoint started.
            self.cap_banner.setObjectName("bannerInfo")
            self.lbl_cap.setText("Opening the slides in PowerPoint…")
        elif st.deck_changed_on_disk:
            self.cap_banner.setObjectName("bannerWarning")
            self.lbl_cap.setText("The presentation file changed on disk. Reload when ready.")
        elif st.backend_mode is BackendMode.COM_LIVE and st.window_mode is WindowMode.ALIGNED:
            self.cap_banner.setObjectName("bannerSuccess")
            self.lbl_cap.setText("Live PowerPoint — animations and builds play here.")
        elif st.backend_mode is BackendMode.COM_LIVE:
            self.cap_banner.setObjectName("bannerSuccess")
            self.lbl_cap.setText("Live PowerPoint · Separate Slide Show Window")
        elif st.backend_mode is BackendMode.COM_STILLS:
            self.cap_banner.setObjectName("bannerWarning")
            self.lbl_cap.setText("Static Slide Images — animations and media don't play here.")
        elif st.backend_mode is BackendMode.LIBREOFFICE_PDF:
            self.cap_banner.setObjectName("bannerWarning")
            self.lbl_cap.setText("LibreOffice Static PDF preview — no animations.")
        elif st.backend_mode is BackendMode.OUTLINE_ONLY:
            self.cap_banner.setObjectName("bannerWarning")
            self.lbl_cap.setText("Outline Mode — titles, bullets and notes only (no slide renderer found).")
        else:
            self.cap_banner.setObjectName("bannerError")
            self.lbl_cap.setText("No presentation backend available on this machine")
        kind = self.cap_banner.objectName()
        icon_name, role = {
            "bannerError": ("x-circle", "error"),
            "bannerWarning": ("alert-triangle", "warning"),
            "bannerSuccess": ("check", "success"),
        }.get(kind, ("info", "accent"))
        colors = chrome.current_colors()
        key = {"error": "error", "warning": "warning", "success": "success"}.get(role, "accent")
        if self._icons is not None and colors.get(key):
            self.lbl_cap_icon.setPixmap(self._icons.pixmap(icon_name, colors[key], 16, self.devicePixelRatioF()))
        dismissed = kind == "bannerSuccess" or (  # good news is already in the header's pill
            self.lbl_cap.text() == self._cap_dismissed_text
            and kind != "bannerError"
            and not st.deck_changed_on_disk
        )
        if self.cap_banner.isVisibleTo(self) == dismissed:
            self.cap_banner.setVisible(not dismissed)
        self.cap_banner.style().unpolish(self.cap_banner)
        self.cap_banner.style().polish(self.cap_banner)
        for child in self.cap_banner.findChildren(QLabel):
            child.style().unpolish(child)
            child.style().polish(child)

    def _dismiss_cap_banner(self) -> None:
        self._cap_dismissed_text = self.lbl_cap.text()
        self.cap_banner.hide()

    def _stage_content_rect(self) -> tuple[float, float, float, float]:
        r = self.canvas.slide_viewport_rect()
        offset = self.canvas.mapTo(self.stage_overlay, QPoint(0, 0))
        return (
            float(r.x() + offset.x()),
            float(r.y() + offset.y()),
            float(max(1, r.width())),
            float(max(1, r.height())),
        )

    def _on_canvas_geometry_changed(self) -> None:
        self.stage_overlay.setGeometry(self.canvas_host.rect())
        self.stage_overlay.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.stage_overlay.setGeometry(self.canvas_host.rect())
        self._emit_alignment()

    def live_show_here(self) -> bool:
        """True while live PowerPoint should be embedded in this pane's slide area."""
        return (
            self._state.backend_mode is BackendMode.COM_LIVE
            and self._state.session_state is SessionState.RUNNING
            and self._state.window_mode is WindowMode.ALIGNED
            and not self.has_temp_slide
        )

    def _emit_alignment(self) -> None:
        live = self.live_show_here()
        if not live:
            self.canvas.set_live_embedded(False)
            return
        if not self._live_elsewhere:
            self.canvas.set_live_embedded(True)
            # The pane's host exists even while the pane is hidden (Lab layout): PowerPoint
            # stays embedded there, invisible, instead of floating over other windows.
            self.stage_alignment_changed.emit(self.canvas.embed_target(), float(self.devicePixelRatioF()))

    def set_live_elsewhere(self, on: bool) -> None:
        """The projector holds live PowerPoint: keep this pane's box empty until it is back."""
        self._live_elsewhere = bool(on)
        if on:
            self.canvas.set_live_embedded(False)
        else:
            self._emit_alignment()

    def _on_start_or_end_clicked(self) -> None:
        if self._state.session_state is SessionState.RUNNING:
            self.end_show_requested.emit()
        else:
            self.start_show_requested.emit(True)

    def _on_sorter_item_activated(self, item: QListWidgetItem) -> None:
        idx = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(idx, int):
            self.goto_slide_requested.emit(idx)

    def _on_mode_combo_changed(self) -> None:
        if self._syncing:
            return
        mode = self.mode_combo.currentData()
        if isinstance(mode, BackendMode):
            self.mode_switch_requested.emit(mode)
