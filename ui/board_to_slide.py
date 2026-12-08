"""Whiteboard / Image → Slide and trace-over underlay glue (P3-26).

* **Send to Stage**: the whiteboard (rendered with its underlay) or the open image becomes a
  temporary slide on the Stage in every backend. It is never written into the .pptx. In a
  live PowerPoint show the same picture also covers the aligned PowerPoint window through
  the external stage overlay. Navigating, or the × in the Stage header, returns to the slides.
* **Trace over**: a slide still, the open image or any picture file goes under the board at
  an adjustable opacity. It is copied into ``.pw/`` and the source is never changed.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QWidget

from contracts.enums import BackendMode, SessionState
from domain.whiteboard import Underlay, fit_rect


class _TempSlideLayer(QLabel):
    """Opaque picture over the live PowerPoint window (child of the external overlay)."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAutoFillBackground(True)
        # The overlay window is translucent; the temporary slide must hide PowerPoint beneath it.
        self.setStyleSheet("background-color: black;")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._pm: Optional[QPixmap] = None
        parent.installEventFilter(self)  # follow the overlay as it tracks the slideshow window
        self.hide()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize and self.isVisible():
            self.setGeometry(obj.rect())
        return False

    def show_pixmap(self, pm: QPixmap) -> None:
        self._pm = pm
        self.setGeometry(self.parentWidget().rect())
        self._rescale()
        self.show()
        self.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._pm is not None and self.width() > 0:
            self.setPixmap(self._pm.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))


class BoardToSlide:
    def __init__(self, window) -> None:
        self.w = window
        self.c = window.controller
        wb = window.workbench
        wb.underlay_resolver = self.c.board_underlay_path
        wb.send_to_stage_requested.connect(self.send_to_stage)
        wb.trace_over_requested.connect(self.trace_over)
        window.stage.temp_slide_closed.connect(self._hide_external)
        self._ext_layer: Optional[_TempSlideLayer] = None
        self.pick_image: Callable[[], Optional[str]] = self._pick_image

    # ------------------------------------------------------------------ send to stage
    def _live_com(self) -> bool:
        st = self.c.presentation.view_state()
        return st.backend_mode is BackendMode.COM_LIVE and st.session_state is SessionState.RUNNING

    def send_to_stage(self, source: str) -> bool:
        wb = self.w.workbench
        if source == "board":
            img = wb.whiteboard.render_image(scale=2.0, include_underlay=True)
            label = "Whiteboard (temporary slide)"
        else:
            path = wb.current_image_path()
            img = QImage(str(path)) if path else QImage()
            label = f"{path.name} (temporary slide)" if path else ""
        if img.isNull():
            self.w.toast.show_toast("Nothing to show yet: open or draw something first.")
            return False
        self.w.stage.show_temp_slide(img, label)
        if self._live_com():
            self._show_external(QPixmap.fromImage(img))
        self.w.toast.show_toast("On the Stage as a temporary slide. Press × or move to another slide to go back.")
        return True

    def _show_external(self, pm: QPixmap) -> None:
        overlay = getattr(self.w, "external_stage_overlay", None)
        if overlay is None:
            return
        if self._ext_layer is None:
            self._ext_layer = _TempSlideLayer(overlay)
        self._ext_layer.show_pixmap(pm)
        # The overlay hides itself when it has no ink/Spotlight; keep it up while the slide shows.
        overlay.hold_visible = True
        overlay.sync_geometry_and_styles()

    def _hide_external(self) -> None:
        if self._ext_layer is not None:
            self._ext_layer.hide()
        overlay = getattr(self.w, "external_stage_overlay", None)
        if overlay is not None and getattr(overlay, "hold_visible", False):
            overlay.hold_visible = False
            overlay.sync_geometry_and_styles()

    # ------------------------------------------------------------------ trace over
    def _slide_picture(self) -> Optional[Path]:
        st = self.c.presentation.view_state()
        if st.current_still_path and Path(st.current_still_path).is_file():
            return Path(st.current_still_path)
        if 1 <= st.slide_index <= len(st.slides):
            t = st.slides[st.slide_index - 1].thumbnail_path
            if t and Path(t).is_file():
                return Path(t)
        return None

    def trace_over(self, source: str) -> bool:
        wb = self.w.workbench
        view = wb.whiteboard
        if source == "remove":
            view.set_underlay(None, None)
            self.c.clear_board_underlay()
            return True
        if source == "slide":
            src = self._slide_picture()
            if src is None:
                self.w.toast.show_toast("No picture of this slide is available in this mode. "
                                        "Use Image File… or switch the Stage to slide pictures.")
                return False
        elif source == "image":
            src = wb.current_image_path()
            if src is None:
                self.w.toast.show_toast("Open an image in Image mode first.")
                return False
        else:
            picked = self.pick_image()
            if not picked:
                return False
            src = Path(picked)
        # Validate before the controller replaces (and deletes) the current underlay.
        if QImage(str(src)).isNull():
            self.w.toast.show_toast("That picture could not be read.")
            return False
        try:
            name = self.c.set_board_underlay(src)
        except Exception as exc:
            self.w.toast.show_toast(str(getattr(exc, "user_message", exc)))
            return False
        img = QImage(str(self.c.board_underlay_path(name)))
        if img.isNull():
            self.w.toast.show_toast("That picture could not be read.")
            return False
        vp = view.viewport().rect()
        rect = fit_rect(img.width(), img.height(), max(640, vp.width()), max(360, vp.height()))
        view.set_underlay(Underlay(name, wb.wb_opacity.value() / 100.0, rect), img)
        return True

    def _pick_image(self) -> Optional[str]:
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getOpenFileName(self.w, "Trace Over a Picture", "",
                                              "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        return path or None
