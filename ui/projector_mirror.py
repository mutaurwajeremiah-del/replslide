"""Live copy of a workbench surface for the projector (ReplSlide Stage).

Code is not copied: ``ProjectorCodeView`` draws it at projector size. The whiteboard or image is re-rendered about 30 times a second while the projector shows it, so
typing, scrolling, ink and Spotlight (all drawn on the surface itself) appear on the
projector as they happen. Nothing is rendered while the projector is hidden.
"""
from __future__ import annotations

from typing import Callable, Optional, Sequence

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from application.projector_layout import MIRROR_CODE, MIRROR_WHITEBOARD
from ui.projector_code import ProjectorCodeView
from ui.widgets.board_paper import BoardPaper

# surface name -> widgets to stack top to bottom with their share of the height.
SurfaceProvider = Callable[[str], Sequence[tuple]]

_FRAME_MS = 33


class ProjectorMirror(QWidget):
    """Paints letterboxed snapshots of one or more source widgets."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("projectorMirror")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._provider: Optional[SurfaceProvider] = None
        self._surface: Optional[str] = None
        self._frames: list[tuple[QPixmap, float]] = []
        self._bg = QColor(Qt.GlobalColor.black)
        self._paper = QColor(self._bg)  # beside a whiteboard: more board, not black bars
        self._gap = QColor(Qt.GlobalColor.darkGray)
        self._timer = QTimer(self)
        self._timer.setInterval(_FRAME_MS)
        self._timer.timeout.connect(self.refresh)
        self.code = ProjectorCodeView(self)
        self.code.hide()

    # -- configuration ----------------------------------------------------

    def set_provider(self, provider: SurfaceProvider) -> None:
        self._provider = provider

    def set_colors(self, background: str, gap: str, paper: str = "") -> None:
        self._bg = QColor(background)
        self._paper = QColor(paper or background)
        self._gap = QColor(gap)
        self.update()

    def set_surface(self, surface: Optional[str]) -> None:
        self._surface = surface
        self._frames = []
        self.code.setGeometry(self.rect())
        self.code.setVisible(surface == MIRROR_CODE)
        self._sync_timer()
        self.refresh()

    @property
    def surface(self) -> Optional[str]:
        return self._surface

    # -- rendering --------------------------------------------------------

    def refresh(self) -> None:
        if self._provider is None or not self._surface or not self.isVisible() or not self.code.isHidden():
            return
        self._frames = [
            (widget.picture() if isinstance(widget, BoardPaper) else widget.grab(), max(0.05, float(share)))
            for widget, share in self._provider(self._surface)
            if widget is not None and widget.width() >= 2 and widget.height() >= 2
        ]
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self._paper if self._surface == MIRROR_WHITEBOARD else self._bg)
        if not self._frames:
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        total = sum(f[1] for f in self._frames)
        gap = 10 if len(self._frames) > 1 else 0
        avail_h = self.height() - gap * (len(self._frames) - 1)
        y = 0
        for i, (pm, share) in enumerate(self._frames):
            h = int(round(avail_h * share / total)) if i < len(self._frames) - 1 else self.height() - y
            cell = QRect(0, y, self.width(), max(1, h))
            self._draw_fitted(p, pm, cell)
            y += h
            if gap and i < len(self._frames) - 1:
                p.fillRect(QRect(0, y, self.width(), gap), self._gap)
                y += gap
        p.end()

    @staticmethod
    def _draw_fitted(p: QPainter, pm: QPixmap, cell: QRect) -> None:
        dpr = pm.devicePixelRatio() or 1.0
        src = QSize(int(pm.width() / dpr), int(pm.height() / dpr))
        if src.width() <= 0 or src.height() <= 0:
            return
        scale = min(cell.width() / src.width(), cell.height() / src.height())
        w, h = src.width() * scale, src.height() * scale
        x = cell.x() + (cell.width() - w) / 2.0
        y = cell.y() + (cell.height() - h) / 2.0
        p.drawPixmap(QRectF(x, y, w, h), pm, QRectF(pm.rect()))

    # -- lifecycle --------------------------------------------------------

    def _sync_timer(self) -> None:
        if self._surface and self.isVisible() and self.code.isHidden():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()
        self.refresh()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.code.setGeometry(self.rect())
