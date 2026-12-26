"""Classroom Share frames: what students' phones show is what the lecturer presents.

While sharing is on and a phone has joined, this keeps two images current for the LAN page:

* ``slide`` - the Stage exactly as shown: live PowerPoint (builds and animations as they
  stand), slide images or a temporary slide, with the lecturer's ink and Spotlight on top;
* ``board`` - the whiteboard or image the lecturer has open.

It also tells the share service which surfaces are presented (slides first, plus a second
one such as code), which drives the "show code" invitation on the phones. Qt-side only: it
reads widgets and hands JPEG bytes to the Qt-free ``ClassroomShareService``.
"""
from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path
from typing import Optional, Tuple

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QRegion
from PySide6.QtWidgets import QWidget

from ui.widgets.board_paper import BoardPaper

from contracts.enums import WorkbenchMode

logger = logging.getLogger(__name__)

TICK_MS = 400
MAX_W = 1280
JPEG_QUALITY = 72
MIN_SHARED_SLIDE_W = 480  # below this the live/pane frame is replaced by the slide's still
_MIRROR_SURFACE = {"code": "code", "code_output": "code", "whiteboard": "whiteboard", "image": "image"}
_WORKBENCH_SURFACE = {WorkbenchMode.CODE: "code", WorkbenchMode.BOARD: "whiteboard", WorkbenchMode.IMAGE: "image"}


def presenting_surfaces(
    *,
    has_deck: bool,
    projector_open: bool,
    projector_slides: bool,
    projector_mirror: Optional[str],
    stage_visible: bool,
    workbench_visible: bool,
    workbench_mode: object,
) -> Tuple[str, str]:
    """(main, second) surfaces the lecturer presents. Slides come first whenever shown.

    With the projector open it is the authority (what the room sees); otherwise it is what
    is on the lecturer's screen: the Stage, and the Lab's code / whiteboard / image beside it.
    Notes are private and never count as a presented surface."""
    if projector_open:
        mirror = _MIRROR_SURFACE.get(projector_mirror or "", "")
        if projector_slides and has_deck:
            return ("slides", mirror)
        return (mirror or ("slides" if has_deck else ""), "")
    lab = _WORKBENCH_SURFACE.get(workbench_mode, "") if workbench_visible else ""  # type: ignore[call-overload]
    if has_deck and stage_visible:
        return ("slides", lab)
    if lab:
        return (lab, "")
    return ("slides" if has_deck else "", "")


def _to_jpeg(img: QImage) -> bytes:
    if img.width() > MAX_W:
        img = img.scaledToWidth(MAX_W, Qt.TransformationMode.SmoothTransformation)
    if img.hasAlphaChannel():
        img = img.convertToFormat(QImage.Format.Format_RGB32)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPG", JPEG_QUALITY)
    buf.close()
    return bytes(data.data())


def _signature(img: QImage) -> bytes:
    small = img.scaled(96, 54, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    small = small.convertToFormat(QImage.Format.Format_Grayscale8)
    return hashlib.blake2b(bytes(small.constBits()), digest_size=16).digest()


def _render_overlay(overlay: QWidget, content: Optional[Tuple[float, float, float, float]]) -> Optional[QImage]:
    """The overlay's ink (transparent elsewhere), cropped to the slide content rect."""
    if overlay.width() <= 1 or overlay.height() <= 1:
        return None
    img = QImage(overlay.size(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    overlay.render(p, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    p.end()
    if content is not None:
        x, y, w, h = content
        img = img.copy(QRect(round(x), round(y), max(1, round(w)), max(1, round(h))))
    return img


class ClassroomFramePump(QObject):
    """Owned by MainWindow; runs only while Classroom Share is active."""

    def __init__(self, window) -> None:
        super().__init__(window)
        self._w = window
        self._sig = {"slide": b"", "board": b""}
        self._live_cost = 0.0
        self._last_live = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)

    def set_active(self, on: bool) -> None:
        if on and not self._timer.isActive():
            self._sig = {"slide": b"", "board": b""}
            self._timer.start()
            QTimer.singleShot(0, self.tick)
        elif not on and self._timer.isActive():
            self._timer.stop()

    # ------------------------------------------------------------------ what is shown
    def presenting(self) -> Tuple[str, str]:
        w = self._w
        st = w.controller.presentation.view_state()
        smw = w.stage_mode_window
        lay = smw.projector_layout
        return presenting_surfaces(
            has_deck=bool(st.deck_name),
            projector_open=smw.isVisible(),
            projector_slides=bool(lay.slides),
            projector_mirror=lay.mirror,
            stage_visible=w.stage.isVisible(),
            workbench_visible=w.workbench.isVisible(),
            workbench_mode=w.workbench.mode,
        )

    # ------------------------------------------------------------------ capture
    def _slide_canvas(self):
        w = self._w
        smw = w.stage_mode_window
        if smw.isVisible() and smw.projector_layout.slides:
            return smw.canvas, smw.overlay
        return w.stage.canvas, w.stage.stage_overlay

    def _live_image(self) -> Optional[QImage]:
        now = time.monotonic()
        # PrintWindow asks PowerPoint to paint: back off if it is slow, never block the UI.
        if now - self._last_live < max(TICK_MS / 1000.0, self._live_cost * 4):
            return None
        t0 = time.monotonic()
        got = self._w.controller.presentation.capture_live_frame()
        self._live_cost = time.monotonic() - t0
        self._last_live = now
        if got is None:
            return None
        width, height, bgra = got
        return QImage(bgra, width, height, width * 4, QImage.Format.Format_RGB32).copy()

    def _still_image(self) -> Optional[QImage]:
        st = self._w.controller.presentation.view_state()
        paths = [st.current_still_path]
        if 1 <= st.slide_index <= len(st.slides):
            paths.append(st.slides[st.slide_index - 1].thumbnail_path)
        for p in paths:
            if p and Path(p).is_file():
                img = QImage(p)
                if not img.isNull():
                    return img
        return None

    def capture_slide(self) -> Optional[QImage]:
        w = self._w
        canvas, overlay = self._slide_canvas()
        ext = w.external_stage_overlay
        live = canvas.is_live_embedded() or (ext._target_hwnd > 0 and not w.stage.has_temp_slide)
        frame: Optional[QImage] = None
        if live:
            frame = self._live_image()
            if frame is None and self._sig["slide"]:
                return None  # keep the last good frame rather than flicker to a still
        if frame is None and canvas.isVisible() and canvas.width() > 8:
            r = canvas.slide_viewport_rect()
            frame = canvas.grab(r).toImage()
        if frame is None:
            frame = self._still_image()
        elif frame.width() < MIN_SHARED_SLIDE_W:
            # A short Stage pane gives a postage-stamp frame (seen: 111x63) that is unreadable on
            # a phone: the exported still of the same slide is better than an upscaled thumbnail.
            still = self._still_image()
            if still is not None and still.width() > frame.width():
                frame = still
        if frame is None:
            return None
        frame = frame.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        # Ink and Spotlight on top: the external overlay covers exactly PowerPoint's window.
        ink: Optional[QImage] = None
        if ext._target_hwnd > 0 and ext.isVisible() and live:
            ink = _render_overlay(ext.overlay, None)
        elif overlay.isVisible() and (overlay.mark_count() > 0 or overlay.spotlight_machine.should_render()):
            provider = getattr(overlay, "_content_rect_provider", None)
            ink = _render_overlay(overlay, provider() if provider is not None else None)
        if ink is not None and not ink.isNull():
            p = QPainter(frame)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawImage(QRect(0, 0, frame.width(), frame.height()), ink)
            p.end()
        return frame

    def capture_board(self, surface: str) -> Optional[QImage]:
        wb = self._w.workbench
        host = wb.wb_host if surface == "whiteboard" else wb.img_host
        if not host.isVisible() or host.width() <= 8:
            return None
        picture = host.picture() if isinstance(host, BoardPaper) else host.grab()
        return picture.toImage()

    # ------------------------------------------------------------------ tick
    def tick(self) -> None:
        share = self._w.controller.share
        if not share.active:
            self._timer.stop()
            return
        try:
            view, second = self.presenting()
            vs = share.view_state()
            opts = vs.options
            allowed = {"slides": opts.slide, "code": opts.code, "whiteboard": opts.board, "image": opts.board}
            # A surface the lecturer chose not to share is never announced to phones.
            if not allowed.get(second, False):
                second = ""
            if not allowed.get(view, False):
                view, second = second, ""
            share.set_presenting(view, second)
            shown = {view, second}
            if vs.devices <= 0:
                return  # nobody has joined yet: no captures
            changed = False
            if "slides" in shown:
                changed |= self._publish("slide", self.capture_slide())
            board = "whiteboard" if "whiteboard" in shown else ("image" if "image" in shown else "")
            if board:
                changed |= self._publish("board", self.capture_board(board))
            if changed:
                share.refresh()
        except Exception:
            logger.debug("classroom frame tick failed", exc_info=True)

    def _publish(self, name: str, img: Optional[QImage]) -> bool:
        if img is None or img.isNull():
            return False
        sig = _signature(img)
        if sig == self._sig.get(name):
            return False
        self._sig[name] = sig
        self._w.controller.share.put_frame(name, _to_jpeg(img))
        return True
