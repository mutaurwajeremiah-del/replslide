"""Live copy of a workbench surface for the projector (ReplSlide Stage).

The surface is re-rendered about 30 times a second while the projector shows it, so
typing, scrolling, ink and Spotlight (all drawn on the surface itself) appear on the
projector as they happen. Nothing is rendered while the projector is hidden.
"""
from __future__ import annotations

from typing import Callable, Optional, Sequence

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

# The part of a surface (top, bottom in its own pixels) that must stay on the projector,
# optionally with where the content ends (a short file is then shown whole).
FocusRange = Callable[[], Optional[tuple[int, ...]]]

# surface name -> widgets to stack top to bottom with their share of the height, and
# optionally the range to keep in view (text surfaces: then the copy fills the width).
SurfaceProvider = Callable[[str], Sequence[tuple]]

_FRAME_MS = 33
# A narrow pane filling a wide projector is scaled up at most this much.
_MAX_UPSCALE = 2.5
# Room kept under the last line of a short file shown whole, in source pixels.
_END_MARGIN = 12


class ProjectorMirror(QWidget):
    """Paints letterboxed snapshots of one or more source widgets."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("projectorMirror")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._provider: Optional[SurfaceProvider] = None
        self._surface: Optional[str] = None
        self._frames: list[tuple[QPixmap, float, Optional[tuple[int, ...]]]] = []
        self._tops: dict[int, float] = {}  # per frame: the source line shown at the top
        self._bg = QColor(Qt.GlobalColor.black)
        self._gap = QColor(Qt.GlobalColor.darkGray)
        self._timer = QTimer(self)
        self._timer.setInterval(_FRAME_MS)
        self._timer.timeout.connect(self.refresh)

    # -- configuration ----------------------------------------------------

    def set_provider(self, provider: SurfaceProvider) -> None:
        self._provider = provider

    def set_colors(self, background: str, gap: str) -> None:
        self._bg = QColor(background)
        self._gap = QColor(gap)
        self.update()

    def set_surface(self, surface: Optional[str]) -> None:
        self._surface = surface
        self._frames = []
        self._tops = {}
        self._sync_timer()
        self.refresh()

    @property
    def surface(self) -> Optional[str]:
        return self._surface

    # -- rendering --------------------------------------------------------

    def refresh(self) -> None:
        if self._provider is None or not self._surface or not self.isVisible():
            return
        frames: list[tuple[QPixmap, float, Optional[tuple[int, ...]]]] = []
        for entry in self._provider(self._surface):
            widget, share = entry[0], entry[1]
            focus_fn = entry[2] if len(entry) > 2 else None
            if widget is None or widget.width() < 2 or widget.height() < 2:
                continue
            focus = None
            if focus_fn is not None:
                try:
                    focus = focus_fn()
                except RuntimeError:  # the widget went away mid-refresh
                    focus = None
                if focus is None:
                    focus = (0, 0)
            frames.append((widget.grab(), max(0.05, float(share)), focus))
        self._frames = frames
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self._bg)
        if not self._frames:
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        total = sum(f[1] for f in self._frames)
        gap = 10 if len(self._frames) > 1 else 0
        avail_h = self.height() - gap * (len(self._frames) - 1)
        y = 0
        for i, (pm, share, focus) in enumerate(self._frames):
            h = int(round(avail_h * share / total)) if i < len(self._frames) - 1 else self.height() - y
            cell = QRect(0, y, self.width(), max(1, h))
            if focus is None:
                self._draw_fitted(p, pm, cell)
            else:
                self._draw_filled(p, pm, cell, focus, i)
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

    def _draw_filled(self, p: QPainter, pm: QPixmap, cell: QRect, focus: tuple[int, ...], idx: int) -> None:
        """Text surfaces: fill the width so the code is as big as the room can read, and show
        the band of lines around ``focus``. A tall narrow pane letterboxed into a wide
        projector left the code as a thin strip in the middle (2.0.3)."""
        dpr = pm.devicePixelRatio() or 1.0
        sw, sh = pm.width() / dpr, pm.height() / dpr
        if sw <= 0 or sh <= 0:
            return
        if sw / sh >= cell.width() / max(1, cell.height()):
            self._draw_fitted(p, pm, cell)  # already wider than the cell: show it whole
            return
        scale = min(cell.width() / sw, _MAX_UPSCALE)
        lo, hi = focus[0], focus[1]
        end = focus[2] if len(focus) > 2 else 0
        if 0 < end < sh and end * scale > cell.height():
            # A short file: show all of it, as big as fits (never smaller than letterboxed),
            # rather than crop its last lines off (2.0.3 live check hid main()).
            fit_all = cell.height() / (end + _END_MARGIN)
            scale = max(fit_all, min(cell.width() / sw, cell.height() / sh))
        view_h = min(sh, cell.height() / scale)
        top = self._tops.get(idx, 0.0)
        margin = min(view_h / 4.0, 48.0)
        if lo - margin < top:
            top = lo - margin
        elif hi + margin > top + view_h:
            top = hi + margin - view_h
        top = max(0.0, min(top, sh - view_h))
        self._tops[idx] = top
        w = sw * scale
        x = cell.x() + (cell.width() - w) / 2.0
        h = view_h * scale
        y = cell.y() + (cell.height() - h) / 2.0
        p.drawPixmap(QRectF(x, y, w, h), pm, QRectF(0, top * dpr, sw * dpr, view_h * dpr))

    # -- lifecycle --------------------------------------------------------

    def _sync_timer(self) -> None:
        if self._surface and self.isVisible():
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
