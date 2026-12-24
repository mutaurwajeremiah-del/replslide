from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QImageReader, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QLabel, QToolButton, QWidget

from contracts.errors import ValidationError
from ui import chrome
from ui.labels.workflow import (
    IMAGE_NEXT,
    IMAGE_NEXT_ACCESSIBLE_NAME,
    IMAGE_NEXT_TOOLTIP,
    IMAGE_PREVIOUS,
    IMAGE_PREVIOUS_ACCESSIBLE_NAME,
    IMAGE_PREVIOUS_TOOLTIP,
    IMAGE_PROJECTED_LABEL,
    IMAGE_PROJECTED_TOOLTIP,
    IMAGE_SHOW_ANNOTATIONS,
    IMAGE_SIZE_ACCESSIBLE_NAME,
    IMAGE_SIZE_FORMAT,
    IMAGE_TEMP_SLIDE_LABEL_FORMAT,
)


class ImageView(QGraphicsView):
    """Read-only image viewer with fit, cursor-centered zoom, and drag panning."""

    zoom_changed = Signal(float)
    view_changed = Signal()
    image_selected = Signal(object)
    annotations_visible_changed = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("imageView")
        self.setAccessibleName("Image viewer")
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item: QGraphicsPixmapItem | None = None
        self._current_path: Path | None = None
        self._auto_fit = True  # until the teacher zooms: the page may still be hidden when a picture loads
        self._navigation_provider: Callable[[], Sequence[Path]] | None = None
        self._projected_state_provider: Callable[[], bool] | None = None
        self._projected_label_provider: Callable[[], str] | None = None
        self.previous_button: QToolButton | None = None
        self.next_button: QToolButton | None = None
        self.image_size_label: QLabel | None = None
        self.annotations_button: QToolButton | None = None
        self.projected_label: QLabel | None = None
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.grabGesture(Qt.GestureType.PinchGesture)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    @property
    def current_path(self) -> Path | None:
        """Return the path of the image currently shown, if one has loaded."""
        return self._current_path

    def install_controls(self, toolbar: QWidget) -> None:
        """Add project navigation, image details, and annotation visibility to a toolbar."""
        layout = toolbar.layout()
        if layout is None:
            return

        layout.addWidget(chrome.divider(toolbar))
        self.previous_button = chrome.tool_button(
            toolbar,
            text=IMAGE_PREVIOUS,
            tip=IMAGE_PREVIOUS_TOOLTIP,
            object_name="imagePreviousButton",
        )
        self.previous_button.setAccessibleName(IMAGE_PREVIOUS_ACCESSIBLE_NAME)
        self.previous_button.clicked.connect(lambda: self._navigate(-1))
        layout.addWidget(self.previous_button)

        self.next_button = chrome.tool_button(
            toolbar,
            text=IMAGE_NEXT,
            tip=IMAGE_NEXT_TOOLTIP,
            object_name="imageNextButton",
        )
        self.next_button.setAccessibleName(IMAGE_NEXT_ACCESSIBLE_NAME)
        self.next_button.clicked.connect(lambda: self._navigate(1))
        layout.addWidget(self.next_button)

        self.image_size_label = chrome.chip(
            toolbar,
            IMAGE_SIZE_FORMAT.format(width=0, height=0),
            "chip",
        )
        self.image_size_label.setAccessibleName(IMAGE_SIZE_ACCESSIBLE_NAME)
        self.image_size_label.hide()
        layout.addWidget(self.image_size_label)

        self.annotations_button = chrome.tool_button(
            toolbar,
            text=IMAGE_SHOW_ANNOTATIONS,
            tip=IMAGE_SHOW_ANNOTATIONS,
            checkable=True,
            object_name="imageAnnotationsButton",
        )
        self.annotations_button.setAccessibleName(IMAGE_SHOW_ANNOTATIONS)
        self.annotations_button.setChecked(True)
        self.annotations_button.toggled.connect(self.annotations_visible_changed.emit)
        layout.addWidget(self.annotations_button)

        self.projected_label = chrome.chip(toolbar, IMAGE_PROJECTED_LABEL, "chipLive")
        self.projected_label.setToolTip(IMAGE_PROJECTED_TOOLTIP)
        self.projected_label.hide()
        layout.addWidget(self.projected_label)
        self.refresh_navigation_controls()
        self.refresh_projected()

    def set_navigation_provider(self, provider: Callable[[], Sequence[Path]]) -> None:
        """Set the provider for the current project's image paths."""
        self._navigation_provider = provider
        self.refresh_navigation_controls()

    def set_projected_provider(
        self,
        active_provider: Callable[[], bool],
        label_provider: Callable[[], str],
    ) -> None:
        """Set Stage state readers used to identify when the current image is projected."""
        self._projected_state_provider = active_provider
        self._projected_label_provider = label_provider
        self.refresh_projected()

    def refresh_navigation_controls(self) -> None:
        """Refresh Previous/Next visibility and boundary enablement."""
        if self.previous_button is None or self.next_button is None:
            return
        images = list(self._navigation_provider() or ()) if self._navigation_provider else []
        if self._current_path is not None and not images:
            self._scene.clear()
            self._item = None
            self._current_path = None
            if self.image_size_label is not None:
                self.image_size_label.hide()
            self.refresh_projected()
        has_multiple = len(images) > 1
        self.previous_button.setVisible(has_multiple)
        self.next_button.setVisible(has_multiple)
        index = self._path_index(images)
        self.previous_button.setEnabled(has_multiple and index > 0)
        self.next_button.setEnabled(has_multiple and 0 <= index < len(images) - 1)

    def refresh_projected(self) -> None:
        """Refresh the Projected badge from the current Stage temporary-slide state."""
        if self.projected_label is None:
            return
        projected = False
        if (
            self._current_path is not None
            and self._projected_state_provider is not None
            and self._projected_label_provider is not None
        ):
            expected = IMAGE_TEMP_SLIDE_LABEL_FORMAT.format(name=self._current_path.name)
            projected = bool(self._projected_state_provider()) and self._projected_label_provider() == expected
        self.projected_label.setVisible(projected)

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
        self._current_path = Path(path)
        if self.image_size_label is not None:
            self.image_size_label.setText(IMAGE_SIZE_FORMAT.format(width=image.width(), height=image.height()))
            self.image_size_label.show()
        self.refresh_navigation_controls()
        self.refresh_projected()
        self._auto_fit = True
        self._fit_to_page()

    def _path_index(self, paths: Sequence[Path]) -> int:
        if self._current_path is None:
            return -1
        current = str(self._current_path.resolve()).casefold()
        for index, path in enumerate(paths):
            if str(Path(path).resolve()).casefold() == current:
                return index
        return -1

    def _navigate(self, offset: int) -> None:
        if self._navigation_provider is None or self._current_path is None:
            return
        paths = list(self._navigation_provider() or ())
        index = self._path_index(paths)
        target = index + offset
        if 0 <= target < len(paths):
            self.image_selected.emit(Path(paths[target]))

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

    def _fit_to_page(self) -> None:
        """The whole picture, as large as the page allows; a small one keeps its own size."""
        if self._item is None:
            return
        self.resetTransform()
        room, size = self.viewport().size(), self._item.boundingRect().size()
        if size.width() > room.width() or size.height() > room.height():
            self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
        else:
            self.centerOn(self._item)
        self._update_sampling()
        self.zoom_changed.emit(self.zoom)
        self.view_changed.emit()

    def fit(self) -> None:
        """Fit the loaded image in the viewport while preserving its aspect ratio."""
        if self._item is None:
            return
        self._auto_fit = False
        self.resetTransform()
        self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
        self._update_sampling()
        self.zoom_changed.emit(self.zoom)
        self.view_changed.emit()

    def reset(self) -> None:
        """Restore 100 percent zoom and center the image."""
        if self._item is None:
            return
        self._auto_fit = False
        self.resetTransform()
        self.centerOn(self._item)
        self._update_sampling()
        self.zoom_changed.emit(self.zoom)
        self.view_changed.emit()

    def zoom_by(self, factor: float) -> None:
        """Scale around the current cursor point, clamped to 5 through 3200 percent."""
        if self._item is None or factor <= 0:
            return
        self._auto_fit = False
        current = self.zoom
        target = min(32.0, max(0.05, current * float(factor)))
        ratio = target / current if current else 1.0
        self.scale(ratio, ratio)
        self._update_sampling()
        self.zoom_changed.emit(self.zoom)
        self.view_changed.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._auto_fit:
            self._fit_to_page()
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
