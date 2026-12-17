""""Students see now": a small live copy of the real projector window (Build File 3.1.1).

True by construction: it paints the projector window itself (``QWidget.render``, so other
windows on top never leak in) about four times a second, only while it is on screen. The ink
lives in its own top-level window over the slides, so it is painted on top at its offset.

Live PowerPoint is a native window Qt cannot paint: there the projector screen's pixels are
grabbed (``QScreen.grabWindow``); when that comes back black (or fails) the exported slide
picture is shown instead, labelled as such.
"""
from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ui.labels import presenter as L

_log = logging.getLogger(__name__)

REFRESH_MS = 250  # ~4 times a second


def render_widget_image(source: QWidget, size: QSize, overlay: Optional[QWidget] = None) -> QImage:
    """Paint ``source`` (and ``overlay``, a top-level window over part of it) scaled to fit
    ``size``. Painting at the small size directly costs far less than grab() + scale."""
    sw, sh = max(1, source.width()), max(1, source.height())
    scale = min(size.width() / sw, size.height() / sh)
    out = QImage(max(1, int(sw * scale)), max(1, int(sh * scale)), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.black)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    p.scale(scale, scale)
    flags = QWidget.RenderFlag.DrawWindowBackground | QWidget.RenderFlag.DrawChildren
    source.render(p, QPoint(0, 0), source.rect(), flags)
    if overlay is not None and overlay.isVisible():
        offset = overlay.mapToGlobal(QPoint(0, 0)) - source.mapToGlobal(QPoint(0, 0))
        overlay.render(p, offset, overlay.rect(), QWidget.RenderFlag.DrawChildren)
    p.end()
    return out


def looks_black(img: QImage, samples: int = 8) -> bool:
    """A screen grab of a native window Qt couldn't read comes back (nearly) black."""
    if img.isNull():
        return True
    w, h = img.width(), img.height()
    for i in range(1, samples + 1):
        for j in range(1, samples + 1):
            c = img.pixelColor(w * i // (samples + 1), h * j // (samples + 1))
            if max(c.red(), c.green(), c.blue()) > 10:
                return False
    return True


def image_hash(img: QImage) -> str:
    if img.isNull():
        return ""
    view = img.constBits()
    return hashlib.blake2b(bytes(view)[: img.sizeInBytes()], digest_size=12).hexdigest()


class StudentsSeePreview(QFrame):
    """The preview card: heading naming the projector, Following you / Fixed badge, picture."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("toolbarStrip")
        self.setAccessibleName(L.STUDENTS_SEE_NOW)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 8)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.lbl_heading = QLabel(L.preview_heading(""), self)
        self.lbl_heading.setObjectName("crumbSection")
        self.lbl_heading.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.lbl_heading, 1)
        self.badge = QLabel(L.FIXED, self)
        self.badge.setObjectName("chip")
        self.badge.setAccessibleName("Projector state")
        head.addWidget(self.badge)
        lay.addLayout(head)
        self.image = QLabel(self)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setMinimumSize(160, 90)
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.image.setAccessibleName("Picture of what the projector shows")
        lay.addWidget(self.image, 1)
        self.caption = QLabel("", self)
        self.caption.setObjectName("captionLabel")
        self.caption.setWordWrap(True)
        self.caption.hide()
        lay.addWidget(self.caption)

        self._projector: Optional[QWidget] = None
        self._overlay: Optional[QWidget] = None
        self._live: Callable[[], bool] = lambda: False
        self._blanked: Callable[[], bool] = lambda: False
        self._fallback: Callable[[], str] = lambda: ""
        self._covers: Callable[[], Sequence[QWidget]] = lambda: ()
        self.last_hash = ""
        self.last_cost_ms = 0.0
        self.showing_fallback = False
        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)

    # -- wiring
    def set_sources(
        self,
        projector: QWidget,
        overlay: Optional[QWidget],
        *,
        live: Callable[[], bool],
        blanked: Callable[[], bool],
        slide_picture: Callable[[], str],
    ) -> None:
        self._projector, self._overlay = projector, overlay
        self._live, self._blanked, self._fallback = live, blanked, slide_picture

    def set_covers(self, covers: Callable[[], Sequence[QWidget]]) -> None:
        """Windows laid over the projector (join slide, Pause & Predict card): when one is
        up, that is what students see, so the preview shows it."""
        self._covers = covers

    def set_heading(self, output: str) -> None:
        self.lbl_heading.setText(L.preview_heading(output))
        self.lbl_heading.setToolTip(self.lbl_heading.text())

    def set_badge(self, badge: str) -> None:
        following = badge == "following"
        text = L.FOLLOWING_YOU if following else L.FIXED
        if self.badge.text() != text:
            self.badge.setText(text)
            self.badge.setObjectName("chipAccent" if following else "chip")
            self.badge.style().unpolish(self.badge)
            self.badge.style().polish(self.badge)
        self.badge.setToolTip(L.FOLLOWING_YOU_TIP if following else L.FIXED_TIP)

    # -- refresh loop: only while the preview is on screen
    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._timer.start()
        QTimer.singleShot(0, self, self.refresh)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._timer.stop()
        super().hideEvent(event)

    @property
    def refreshing(self) -> bool:
        return self._timer.isActive()

    def refresh(self) -> None:
        if not self.isVisible():
            return
        t0 = time.perf_counter()
        img, note = self.capture(self.image.size())
        self.last_cost_ms = (time.perf_counter() - t0) * 1000.0
        self._show(img, note)

    def capture(self, size: QSize) -> tuple[QImage, str]:
        """The picture and, when it is not the projector itself, a note saying what it is."""
        proj = self._projector
        if proj is None or not proj.isVisible():
            return QImage(), L.PREVIEW_NO_PROJECTOR
        for cover in self._covers():
            if cover is not None and cover.isVisible():
                return render_widget_image(cover, size), ""
        if self._live() and not self._blanked():
            grabbed = self._grab_screen(proj, size)
            if grabbed is not None and not looks_black(grabbed):
                return grabbed, ""
            return self._slide_picture_over(proj, size), L.PREVIEW_SLIDE_PICTURE
        return render_widget_image(proj, size, self._overlay), ""

    def _grab_screen(self, proj: QWidget, size: QSize) -> Optional[QImage]:
        scr = proj.screen()
        if scr is None:
            return None
        try:
            top_left = proj.mapToGlobal(QPoint(0, 0)) - scr.geometry().topLeft()
            pix = scr.grabWindow(0, top_left.x(), top_left.y(), proj.width(), proj.height())
        except Exception as exc:  # noqa: BLE001 - fall back to the slide picture
            _log.debug("Projector screen grab failed: %s", exc)
            return None
        if pix.isNull():
            return None
        return pix.toImage().scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)

    def _slide_picture_over(self, proj: QWidget, size: QSize) -> QImage:
        """The projector as Qt paints it, with the exported slide picture in the slide area."""
        img = render_widget_image(proj, size, None)
        path = self._fallback()
        canvas = getattr(proj, "canvas", None)
        if path and Path(path).is_file() and canvas is not None and canvas.isVisible():
            scale = img.width() / max(1, proj.width())
            r = QRect(canvas.mapTo(proj, QPoint(0, 0)), canvas.size())
            target = QRect(int(r.x() * scale), int(r.y() * scale), int(r.width() * scale), int(r.height() * scale))
            pic = QPixmap(path).scaled(target.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            p = QPainter(img)
            p.fillRect(target, Qt.GlobalColor.black)
            p.drawPixmap(target.x() + (target.width() - pic.width()) // 2,
                         target.y() + (target.height() - pic.height()) // 2, pic)
            p.end()
        return img

    def _show(self, img: QImage, note: str) -> None:
        self.showing_fallback = bool(note)
        if note != self.caption.text():
            self.caption.setText(note)
        self.caption.setVisible(bool(note))
        if img.isNull():
            self.last_hash = ""
            self.image.setPixmap(QPixmap())
            self.image.setText(note)
            return
        h = image_hash(img)
        if h == self.last_hash and self.image.pixmap() is not None and not self.image.pixmap().isNull():
            return
        self.last_hash = h
        self.image.setText("")
        self.image.setPixmap(QPixmap.fromImage(img))
        self.image.setAccessibleDescription(note or self.lbl_heading.text())
