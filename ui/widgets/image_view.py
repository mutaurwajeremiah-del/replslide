from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QImageReader, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene, QGraphicsView

from contracts.errors import ValidationError


class ImageView(QGraphicsView):
    """Read-only image viewer with fit, cursor-centered zoom, and drag panning."""

    zoom_changed = Signal(float)
    view_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("imageView")
        self.setAccessibleName("Image viewer")
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item: QGraphicsPixmapItem | None = None
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.grabGesture(Qt.GestureType.PinchGesture)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    def load(self, path: Path, *, max_pixels: int = 100_000_000) -> None:
        """Read an image without modifying the source and reject unreadable or oversized files."""
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        dimensions = reader.size()
        if max_pixels < 1 or (dimensions.isValid() and dimensions.width() * dimensions.height() > max_pixels):
            raise ValidationError("IMAGE_UNREADABLE", "Couldn't open this image. It may be damaged or too large.")
        image = reader.read()
        if image.isNull() or image.width() * image.height() > max_pixels:
            raise ValidationError("IMAGE_UNREADABLE", "Couldn't open this image. It may be damaged or too large.")
        self._scene.clear()
        self._item = self._scene.addPixmap(QPixmap.fromImage(image))
        self._scene.setSceneRect(self._item.boundingRect())
        self.reset()

    def content_viewport_rect(self) -> QRectF:
        """Return the displayed image's rectangle in widget-local logical coordinates."""
        if self._item is None:
            return QRectF(self.rect())
        poly = self.mapFromScene(self._item.boundingRect())
        vp_rect = QRectF(poly.boundingRect())
        tl = self.viewport().mapTo(self, vp_rect.topLeft().toPoint())
        br = self.viewport().mapTo(self, vp_rect.bottomRight().toPoint())
        rect = QRectF(QPointF(tl), QPointF(br)).normalized()
        if rect.width() < 1.0 or rect.height() < 1.0:
            return QRectF(self.rect())
        return rect

    def fit(self) -> None:
        """Fit the loaded image in the viewport while preserving its aspect ratio."""
        if self._item is None:
            return
        self.resetTransform()
        self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
        self._update_sampling()
        self.zoom_changed.emit(self.zoom)
        self.view_changed.emit()

    def reset(self) -> None:
        """Restore 100 percent zoom and center the image."""
        if self._item is None:
            return
        self.resetTransform()
        self.centerOn(self._item)
        self._update_sampling()
        self.zoom_changed.emit(self.zoom)
        self.view_changed.emit()

    def zoom_by(self, factor: float) -> None:
        """Scale around the current cursor point, clamped to 5 through 3200 percent."""
        if self._item is None or factor <= 0:
            return
        current = self.zoom
        target = min(32.0, max(0.05, current * float(factor)))
        ratio = target / current if current else 1.0
        self.scale(ratio, ratio)
        self._update_sampling()
        self.zoom_changed.emit(self.zoom)
        self.view_changed.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.view_changed.emit()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self.view_changed.emit()

    @property
    def zoom(self) -> float:
        """Return the current horizontal scale, where 1.0 is 100 percent."""
        return float(self.transform().m11())

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.angleDelta().y():
            self.zoom_by(1.2 ** (event.angleDelta().y() / 120.0))
            event.accept()
            return
        super().wheelEvent(event)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.Gesture:
            gesture = event.gesture(Qt.GestureType.PinchGesture)
            if gesture is not None:
                self.zoom_by(gesture.scaleFactor())
                event.accept(gesture)
                return True
        return super().event(event)

    def _update_sampling(self) -> None:
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.zoom < 2.0)
