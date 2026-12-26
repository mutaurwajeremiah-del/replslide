from __future__ import annotations

import math
import os
import tempfile
import uuid
from pathlib import Path
from typing import Mapping, Optional

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QPointingDevice
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
    QStyleOptionGraphicsItem,
)

from contracts.errors import ValidationError
from domain.annotations import simplify_rdp
from domain.ink_refinement import RefineSettings, restored_strokes, tidied_strokes, untidied
from domain.whiteboard import (
    AddItem,
    ClearBoard,
    CommandStack,
    RemoveItems,
    ReplaceItems,
    ShapeItem,
    Stroke,
    TextItem,
    WhiteboardDoc,
    items_at,
    load_board,
    save_board,
)


class _EditableText(QGraphicsTextItem):
    """Temporary in-scene text editor that commits its content after focus leaves."""

    def __init__(self, on_finish, parent=None) -> None:
        super().__init__(parent)
        self._on_finish = on_finish

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._on_finish(self.toPlainText(), self.pos())


def _smooth_path(points) -> QPainterPath:
    """Quadratic mid-point smoothing: the same curve while drawing and after commit."""
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(QPointF(*points[0]))
    if len(points) == 1:
        path.lineTo(QPointF(points[0][0] + 0.01, points[0][1]))
        return path
    for i in range(1, len(points) - 1):
        cx, cy = points[i]
        nx, ny = points[i + 1]
        path.quadTo(QPointF(cx, cy), QPointF((cx + nx) * 0.5, (cy + ny) * 0.5))
    path.lineTo(QPointF(*points[-1]))
    return path


class _LiveStroke(QGraphicsItem):
    """The stroke being drawn right now.

    Its bounding rect is the whole scene, so adding a point never triggers a
    geometry change (which would repaint everything the stroke has covered);
    only the rectangle around the newest segment is invalidated.
    """

    def __init__(self, pen: QPen, scene_rect: QRectF) -> None:
        super().__init__()
        self._pen = pen
        self._rect = QRectF(scene_rect)
        self._points: list[tuple[float, float]] = []
        self._path = QPainterPath()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)
        self.setZValue(1e9)

    def set_scene_rect(self, rect: QRectF) -> None:
        if rect != self._rect:
            self.prepareGeometryChange()
            self._rect = QRectF(rect)

    def boundingRect(self) -> QRectF:  # noqa: N802
        return self._rect

    def add_point(self, x: float, y: float) -> None:
        pts = self._points
        if pts and abs(pts[-1][0] - x) < 0.4 and abs(pts[-1][1] - y) < 0.4:
            return
        pts.append((x, y))
        n = len(pts)
        if n == 1:
            self._path = QPainterPath(QPointF(x, y))
            self._path.lineTo(QPointF(x + 0.01, y))
        elif n == 2:
            self._path = QPainterPath(QPointF(*pts[0]))
            self._path.lineTo(QPointF(x, y))
        else:
            # Rebuild short tails exactly; extend long strokes in O(1).
            if n <= 48:
                self._path = _smooth_path(pts)
            else:
                bx, by = pts[-2]
                self._path.quadTo(QPointF(bx, by), QPointF((bx + x) * 0.5, (by + y) * 0.5))
        half = self._pen.widthF() / 2.0 + 2.0
        tail = pts[-4:]
        xs = [p[0] for p in tail]
        ys = [p[1] for p in tail]
        self.update(QRectF(min(xs) - half, min(ys) - half, max(xs) - min(xs) + 2 * half, max(ys) - min(ys) + 2 * half))

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipRect(option.exposedRect)
        painter.setPen(self._pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self._path)


#: P2-20 maths symbol stamps (deliberately no circle marks).
MATH_STAMPS: tuple[str, ...] = (
    "∑", "∫", "√", "π", "∞", "≤", "≥", "≠", "≈", "→", "⇒", "⇔",
    "±", "×", "÷", "∂", "∇", "Δ", "θ", "λ", "α", "β", "∈", "∀", "∃",
)
STAMP_PX = 32
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.5, 3.0, 1.25


class WhiteboardView(QGraphicsView):
    """Interactive scene whose persistent graphics are derived from an undoable document."""

    changed = Signal()
    zoom_changed = Signal(float)
    #: Ink refinement finished: (strokes tidied, "auto" | "now" | "preview" | "restore").
    ink_tidied = Signal(int, str)
    preview_changed = Signal(bool)  # a tidy preview is (no longer) waiting for Accept / Cancel

    #: Pause after the last pen stroke before auto-tidy runs (ms): long enough to finish a word.
    AUTO_TIDY_DELAY_MS = 900

    def __init__(self, doc: WhiteboardDoc, colors: Mapping[str, str], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("whiteboardView")
        self.setAccessibleName("Whiteboard")
        self._doc = doc
        self._commands = CommandStack(doc)
        self._underlay_img: Optional[QImage] = None
        self._colors = {str(key): str(value) for key, value in colors.items()}
        self._scene = QGraphicsScene(self)
        # A fixed canvas anchored top-left: the scene must not grow/re-centre while drawing,
        # otherwise view->scene mapping shifts and new strokes "jump" away from the pointer.
        self._scene.setSceneRect(QRectF(0.0, 0.0, 640.0, 360.0))
        self.setScene(self._scene)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # The dot grid never changes while drawing: render it once and blit it.
        self.setCacheMode(QGraphicsView.CacheModeFlag.CacheBackground)
        self.setOptimizationFlag(QGraphicsView.OptimizationFlag.DontSavePainterState, True)
        self._grid_tile: Optional[QPixmap] = None
        self._grid_key: tuple = ()
        self._live: Optional[_LiveStroke] = None
        self.setMouseTracking(True)
        self._graphics: dict[str, QGraphicsItem] = {}
        self._graphic_src: dict[str, object] = {}  # the item object each graphic was built from
        # Ink refinement (handwriting cleaner)
        self._refine_on = False
        self._refine = RefineSettings()
        self._refine_pending: set[str] = set()
        self._refine_timer = QTimer(self)
        self._refine_timer.setSingleShot(True)
        self._refine_timer.setInterval(self.AUTO_TIDY_DELAY_MS)
        self._refine_timer.timeout.connect(self._auto_tidy)
        self._preview_new: list = []
        self._preview_items: list[QGraphicsItem] = []
        self._tool = "pen"
        self._pen_color = "text"
        self._pen_width = 3.0
        self._points: list[tuple[float, float]] = []
        self._shape_start: Optional[QPointF] = None
        self._preview: Optional[QGraphicsPathItem] = None
        self._erase_ids: set[str] = set()
        self._erase_last: Optional[QPointF] = None
        self._tablet_eraser_restore: Optional[str] = None
        self._editable: Optional[_EditableText] = None
        # P2-20 comfort pack
        self._zoom = 1.0
        self._stamp = MATH_STAMPS[0]
        self._sync_scene()

    # -- P2-20: zoom -------------------------------------------------------------

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, factor: float) -> float:
        """Scale the board view (drawing positions stay exact: input maps through the view)."""
        z = min(ZOOM_MAX, max(ZOOM_MIN, float(factor)))
        if abs(z - self._zoom) < 1e-6:
            return self._zoom
        self._zoom = z
        self.resetTransform()
        self.scale(z, z)
        self._fit_scene_rect()
        self.zoom_changed.emit(z)
        return z

    def zoom_in(self) -> float:
        return self.set_zoom(self._zoom * ZOOM_STEP)

    def zoom_out(self) -> float:
        return self.set_zoom(self._zoom / ZOOM_STEP)

    def reset_zoom(self) -> float:
        return self.set_zoom(1.0)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            dy = event.angleDelta().y()
            if dy:  # a horizontal Ctrl+wheel (dy == 0) is not a zoom
                (self.zoom_in if dy > 0 else self.zoom_out)()
            event.accept()
            return
        super().wheelEvent(event)

    # -- P2-20: maths symbol stamps -------------------------------------------

    @property
    def stamp(self) -> str:
        return self._stamp

    def set_stamp(self, symbol: str) -> None:
        """Choose the symbol the Stamp tool places (no circles)."""
        if symbol not in MATH_STAMPS:
            raise ValidationError("UNKNOWN_STAMP", f"'{symbol}' is not a whiteboard stamp.")
        self._stamp = symbol
        self.set_tool("stamp")

    def _place_stamp(self, point: QPointF) -> None:
        size = STAMP_PX
        top_left = (point.x() - size * 0.3, point.y() - size * 0.65)
        self._execute(AddItem(TextItem(str(uuid.uuid4()), self._stamp, top_left, float(size), self._pen_color)))

    def set_tool(self, tool: str) -> None:
        """Choose one of the supported drawing, shape, text, stamp, or eraser tools."""
        allowed = {"pen", "highlighter", "eraser", "rect", "ellipse", "line", "arrow", "text", "stamp"}
        if tool not in allowed:
            raise ValidationError("UNKNOWN_WHITEBOARD_TOOL", f"The whiteboard tool '{tool}' is not available.")
        if tool != self._tool:
            self.commit_pending_text()
        self._tool = tool

    def set_pen(self, color: str, width: float) -> None:
        """Set the color token or literal and width for new strokes and outlines."""
        if not math.isfinite(width) or width <= 0:
            raise ValidationError("BAD_PEN_WIDTH", "The whiteboard pen width must be positive.")
        self._pen_color = str(color)
        self._pen_width = float(width)

    # -- Ink refinement (handwriting cleaner) ------------------------------------

    @property
    def refine_enabled(self) -> bool:
        return self._refine_on

    @property
    def refine_settings(self) -> RefineSettings:
        return self._refine

    def set_refine(self, enabled: bool, settings: Optional[RefineSettings] = None) -> None:
        """Auto-tidy on/off and the writing size / strength used by every tidy."""
        if settings is not None:
            self._refine = settings
        self._refine_on = bool(enabled)
        if not self._refine_on:
            self._refine_timer.stop()
            self._refine_pending.clear()

    def _auto_tidy(self) -> None:
        ids, self._refine_pending = self._refine_pending, set()
        if not self._refine_on or not ids or self._points or self.preview_active:
            return
        new = tidied_strokes(untidied(self._doc.items, ids), self._refine)
        if new:
            self._execute(ReplaceItems(new))
        self.ink_tidied.emit(len(new), "auto")

    def tidy_now(self) -> int:
        """Tidy every pen stroke not tidied yet, as one undoable step."""
        self.cancel_preview()
        self.commit_pending_text()
        self._refine_timer.stop()
        self._refine_pending.clear()
        new = tidied_strokes(untidied(self._doc.items), self._refine)
        if new:
            self._execute(ReplaceItems(new))
        self.ink_tidied.emit(len(new), "now")
        return len(new)

    def restore_original_writing(self) -> int:
        """Put the raw strokes back for everything that was tidied (undoable)."""
        self.cancel_preview()
        self._refine_timer.stop()
        self._refine_pending.clear()
        new = restored_strokes([i for i in self._doc.items if isinstance(i, Stroke)])
        if new:
            self._execute(ReplaceItems(new))
        self.ink_tidied.emit(len(new), "restore")
        return len(new)

    def tidied_count(self) -> int:
        return sum(1 for i in self._doc.items if isinstance(i, Stroke) and i.original is not None)

    @property
    def preview_active(self) -> bool:
        return bool(self._preview_new)

    def preview_tidy(self) -> int:
        """Show what a tidy would do (accent-coloured) over the dimmed raw writing."""
        self.cancel_preview()
        self.commit_pending_text()
        new = tidied_strokes(untidied(self._doc.items), self._refine)
        if not new:
            self.ink_tidied.emit(0, "preview")
            return 0
        self._preview_new = new
        accent = self._resolve_color("accent")
        for s in new:
            g = self._graphics.get(s.id)
            if g is not None:
                g.setOpacity(0.25)
            ghost = QGraphicsPathItem(_smooth_path(s.points))
            pen = QPen(accent)
            pen.setWidthF(s.width)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            ghost.setPen(pen)
            ghost.setZValue(1e8)
            self._scene.addItem(ghost)
            self._preview_items.append(ghost)
        self.preview_changed.emit(True)
        self.ink_tidied.emit(len(new), "preview")
        return len(new)

    def accept_preview(self) -> int:
        new = self._preview_new
        self._drop_preview()
        if new:
            # the board may have changed since the preview: only strokes still untidied
            current = {s.id for s in untidied(self._doc.items)}
            new = [s for s in new if s.id in current]
            if new:
                self._execute(ReplaceItems(new))
        self.ink_tidied.emit(len(new), "now")
        return len(new)

    def cancel_preview(self) -> None:
        if self._preview_new or self._preview_items:
            self._drop_preview()

    def _drop_preview(self) -> None:
        for ghost in self._preview_items:
            self._scene.removeItem(ghost)
        self._preview_items = []
        for s in self._preview_new:
            g = self._graphics.get(s.id)
            if g is not None:
                g.setOpacity(1.0)
        had = bool(self._preview_new)
        self._preview_new = []
        if had:
            self.preview_changed.emit(False)

    def undo(self) -> bool:
        """Undo the most recent board command and synchronize its graphics."""
        self.cancel_preview()
        self._refine_timer.stop()
        self._refine_pending.clear()
        if not self._commands.undo():
            return False
        self._sync_scene()
        self.changed.emit()
        return True

    def redo(self) -> bool:
        """Redo the most recently undone board command and synchronize its graphics."""
        self.cancel_preview()
        if not self._commands.redo():
            return False
        self._sync_scene()
        self.changed.emit()
        return True

    def clear_board(self) -> None:
        """Clear all document items as one undoable command."""
        self.commit_pending_text()
        self.cancel_preview()
        self._refine_timer.stop()
        self._refine_pending.clear()
        self._execute(ClearBoard())

    def commit_pending_text(self) -> None:
        """Commit (or drop, if empty) a text box still being typed, so none is left orphaned."""
        editor = self._editable
        if editor is not None:
            self._finish_text(editor.toPlainText(), editor.pos())

    def load_doc(self, doc: WhiteboardDoc) -> None:
        """Replace the document and reset undo history to the loaded contents."""
        self.cancel_preview()
        self._refine_timer.stop()
        self._refine_pending.clear()
        self._doc = doc
        self._commands = CommandStack(doc)
        self._underlay_img = None  # the pane resolves doc.underlay and calls set_underlay_image
        self._sync_scene()

    def save(self, path: Path) -> None:
        """Save the current board using the domain's atomic persistence helper."""
        save_board(Path(path), self._doc)

    # -- P3-26 trace-over underlay ------------------------------------------------
    def set_underlay_image(self, image: Optional[QImage]) -> None:
        """The picture for ``doc.underlay`` (resolved by the pane from ``.pw/``)."""
        self._underlay_img = image if image is not None and not image.isNull() else None
        self._refresh_underlay()

    def _refresh_underlay(self) -> None:
        # The underlay is painted in drawBackground and the view caches its background
        # (CacheBackground): drop the cache or the old picture keeps showing.
        self.resetCachedContent()
        self._fit_scene_rect()
        self.viewport().update()

    def set_underlay(self, underlay, image: Optional[QImage]) -> None:
        self._doc.underlay = underlay
        self.set_underlay_image(image)
        self.changed.emit()

    def set_underlay_opacity(self, opacity: float) -> None:
        u = self._doc.underlay
        if u is not None:
            from dataclasses import replace as _replace

            from domain.whiteboard import clamp_opacity

            self._doc.underlay = _replace(u, opacity=clamp_opacity(opacity))
            self._refresh_underlay()
            self.changed.emit()

    def underlay_rect(self) -> Optional[QRectF]:
        u = getattr(self._doc, "underlay", None)
        if u is None or getattr(self, "_underlay_img", None) is None:
            return None
        return QRectF(*u.rect)

    def _paint_underlay(self, painter: QPainter, offset: QPointF = QPointF(0.0, 0.0)) -> None:
        r = self.underlay_rect()
        if r is None:
            return
        painter.save()
        painter.setOpacity(self._doc.underlay.opacity)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(r.translated(offset), self._underlay_img)
        painter.restore()

    def render_image(self, *, scale: float = 1.0, include_underlay: bool = True, background: bool = True) -> QImage:
        """The board (and optionally its underlay) as an image, cropped to the content + margin."""
        if not math.isfinite(scale) or scale <= 0:
            raise ValidationError("BAD_EXPORT_SCALE", "The whiteboard export scale must be positive.")
        bounds = self._scene.itemsBoundingRect()
        ur = self.underlay_rect() if include_underlay else None
        if ur is not None:
            bounds = ur if bounds.isNull() or not bounds.isValid() else bounds.united(ur)
        if bounds.isNull() or not bounds.isValid():
            bounds = QRectF(0.0, 0.0, 1.0, 1.0)
        bounds = bounds.adjusted(-16.0, -16.0, 16.0, 16.0)
        width = max(1, math.ceil(bounds.width() * scale))
        height = max(1, math.ceil(bounds.height() * scale))
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        bg = QColor(self._colors.get("surface", "white"))
        image.fill(bg if background and bg.isValid() else QColor("white"))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if ur is not None:
            painter.save()
            painter.scale(scale, scale)
            self._paint_underlay(painter, QPointF(-bounds.x(), -bounds.y()))
            painter.restore()
        self._scene.render(painter, QRectF(0.0, 0.0, float(width), float(height)), bounds)
        painter.end()
        return image

    def export_png(self, path: Path, *, scale: float = 1.0, include_underlay: bool = True) -> None:
        """Render the scene bounds with a margin, then atomically replace the destination PNG."""
        image = self.render_image(scale=scale, include_underlay=include_underlay)
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=f".{target.stem}-", suffix=".png", dir=str(target.parent))
        os.close(descriptor)
        try:
            if not image.save(temporary, "PNG"):
                raise ValidationError("WHITEBOARD_EXPORT_FAILED", f"The whiteboard image '{target.name}' could not be saved.")
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _fit_scene_rect(self) -> None:
        """Scene origin stays at the viewport's top-left; it only grows to include drawn items."""
        vp = self.viewport().rect()
        bounds = self._scene.itemsBoundingRect()
        ur = self.underlay_rect() if hasattr(self, "_doc") else None
        if ur is not None and ur.isValid():
            bounds = ur if bounds.isNull() else bounds.united(ur)
        z = max(ZOOM_MIN, getattr(self, "_zoom", 1.0))
        width = max(float(vp.width()) / z, bounds.right() + 24.0 if not bounds.isNull() else 0.0)
        height = max(float(vp.height()) / z, bounds.bottom() + 24.0 if not bounds.isNull() else 0.0)
        new_rect = QRectF(0.0, 0.0, width, height)
        if new_rect != self._scene.sceneRect():
            self._scene.setSceneRect(new_rect)
            if getattr(self, "_live", None) is not None:
                self._live.set_scene_rect(new_rect)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_scene_rect()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._fit_scene_rect()
        self.horizontalScrollBar().setValue(0)
        self.verticalScrollBar().setValue(0)

    def paper(self) -> str:
        """The board's own colour."""
        return self._colors.get("ed-bg") or self._colors.get("surface") or "white"

    def _grid_brush(self) -> QBrush:
        bg = QColor(Qt.GlobalColor.transparent)  # the board's paper is painted behind the view
        dot = QColor(self._colors.get("border") or "gray")
        dpr = max(1.0, float(self.devicePixelRatioF()))
        key = (bg.rgba(), dot.rgba(), dpr)
        if self._grid_tile is None or key != self._grid_key:
            step = 24
            tile = QPixmap(int(step * dpr), int(step * dpr))
            tile.setDevicePixelRatio(dpr)
            tile.fill(bg)
            p = QPainter(tile)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot)
            p.drawEllipse(QPointF(0.0, 0.0), 0.9, 0.9)
            p.drawEllipse(QPointF(step, 0.0), 0.9, 0.9)
            p.drawEllipse(QPointF(0.0, step), 0.9, 0.9)
            p.drawEllipse(QPointF(step, step), 0.9, 0.9)
            p.end()
            self._grid_tile = tile
            self._grid_key = key
        return QBrush(self._grid_tile)

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:  # noqa: N802
        """A subtle dot grid on whatever is behind the board (one tiled fill, cached by the view)."""
        painter.save()
        painter.setBrushOrigin(QPointF(0.0, 0.0))
        painter.fillRect(rect, self._grid_brush())
        painter.restore()
        self._paint_underlay(painter)  # P3-26: under every stroke

    def set_colors(self, colors: Mapping[str, str]) -> None:
        """Replace the rendering colors and update existing scene items in place by id."""
        self._colors = {str(key): str(value) for key, value in colors.items()}
        for item in self._doc.items:
            graphic = self._graphics.get(item.id)
            if graphic is not None:
                self._scene.removeItem(graphic)
                replacement = self._make_graphic(item)
                self._graphics[item.id] = replacement
                self._graphic_src[item.id] = item
                self._scene.addItem(replacement)
        self._set_z_order()
        self._grid_tile = None
        self.resetCachedContent()
        self.viewport().update()

    def _execute(self, command) -> None:
        self._commands.execute(command)
        self._sync_scene()
        self.changed.emit()

    def _resolve_color(self, value: str) -> QColor:
        if value.startswith("#"):
            color = QColor(value)
        else:
            color = QColor(self._colors.get(value, self._colors.get("text", "")))
        return color if color.isValid() else QColor(self._colors.get("text", "black"))

    def _path_for(self, item) -> QPainterPath:
        path = QPainterPath()
        if isinstance(item, Stroke):
            if item.points:
                path = _smooth_path(item.points)
        elif isinstance(item, ShapeItem):
            start = QPointF(*item.p1)
            end = QPointF(*item.p2)
            rect = QRectF(start, end).normalized()
            if item.kind == "rect":
                path.addRect(rect)
            elif item.kind == "ellipse":
                path.addEllipse(rect)
            else:
                path.moveTo(start)
                path.lineTo(end)
                if item.kind == "arrow":
                    angle = math.atan2(end.y() - start.y(), end.x() - start.x())
                    head = max(item.width * 4.0, 8.0)
                    left = QPointF(end.x() - head * math.cos(angle - 0.5), end.y() - head * math.sin(angle - 0.5))
                    right = QPointF(end.x() - head * math.cos(angle + 0.5), end.y() - head * math.sin(angle + 0.5))
                    path.moveTo(left)
                    path.lineTo(end)
                    path.lineTo(right)
        return path

    def _make_graphic(self, item) -> QGraphicsItem:
        if isinstance(item, TextItem):
            graphic = QGraphicsTextItem(item.text)
            graphic.setPos(QPointF(*item.pos))
            font = graphic.font()
            font.setPixelSize(max(1, round(item.size)))
            graphic.setFont(font)
            graphic.setDefaultTextColor(self._resolve_color(item.color))
            return graphic
        graphic = QGraphicsPathItem(self._path_for(item))
        color = self._resolve_color(item.color)
        width = item.width
        if isinstance(item, Stroke) and item.highlighter:
            color.setAlphaF(0.4)
            width = max(width, 12.0)
        pen = QPen(color)
        pen.setWidthF(width)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        graphic.setPen(pen)
        if isinstance(item, ShapeItem) and item.fill:
            graphic.setBrush(self._resolve_color(item.fill))
        return graphic

    def _sync_scene(self) -> None:
        expected = {item.id for item in self._doc.items}
        for item_id in list(self._graphics):
            if item_id not in expected:
                self._scene.removeItem(self._graphics.pop(item_id))
                self._graphic_src.pop(item_id, None)
        for item in self._doc.items:
            old = self._graphics.get(item.id)
            if old is not None and self._graphic_src.get(item.id) is not item:
                # the item was swapped for a new version (tidy / restore): rebuild its graphic
                self._scene.removeItem(old)
                old = None
            if old is None:
                graphic = self._make_graphic(item)
                self._graphics[item.id] = graphic
                self._graphic_src[item.id] = item
                self._scene.addItem(graphic)
        self._set_z_order()
        self._fit_scene_rect()

    def _set_z_order(self) -> None:
        for index, item in enumerate(self._doc.items):
            graphic = self._graphics.get(item.id)
            if graphic is not None:
                graphic.setZValue(float(index))

    def _scene_point(self, event) -> QPointF:
        return self.mapToScene(event.position().toPoint())

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        point = self._scene_point(event)
        if self._preview_new:
            self.cancel_preview()  # drawing again means "not that preview"
        if self._tool in {"pen", "highlighter"}:
            self._refine_timer.stop()  # still writing: wait for the pause after this stroke
        editor = self._editable
        if editor is not None and editor.sceneBoundingRect().contains(point):
            # Clicking inside the text box being typed moves its caret; it must not
            # commit it and spawn a new empty box.
            super().mousePressEvent(event)
            return
        if self._tool in {"pen", "highlighter"}:
            self._points = [(point.x(), point.y())]
            self._begin_live(point)
        elif self._tool == "eraser":
            self._erase_ids = set()
            self._erase_last = None
            self._erase_at(point)
        elif self._tool in {"rect", "ellipse", "line", "arrow"}:
            self._shape_start = point
            self._update_shape_preview(point)
        elif self._tool == "text":
            self._start_text(point)
        elif self._tool == "stamp":
            self._place_stamp(point)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        point = self._scene_point(event)
        if self._points:
            self._points.append((point.x(), point.y()))
            if self._live is not None:
                self._live.add_point(point.x(), point.y())
        elif self._tool == "eraser" and event.buttons() & Qt.MouseButton.LeftButton:
            self._erase_at(point)
        elif self._shape_start is not None:
            self._update_shape_preview(point)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        point = self._scene_point(event)
        if self._points:
            self._points.append((point.x(), point.y()))
            stroke = Stroke(str(uuid.uuid4()), simplify_rdp(self._points, 0.6), self._pen_color, self._pen_width, self._tool == "highlighter")
            self._points = []
            if stroke.points:
                self._execute(AddItem(stroke))
                if self._refine_on and not stroke.highlighter:
                    self._refine_pending.add(stroke.id)
                    self._refine_timer.start()
            self._end_live()
        elif self._tool == "eraser":
            if self._erase_ids:
                self._execute(RemoveItems(sorted(self._erase_ids)))
            self._erase_ids.clear()
        elif self._shape_start is not None:
            self._commit_shape(point)
        event.accept()

    def _live_pen(self) -> QPen:
        color = self._resolve_color(self._pen_color)
        width = self._pen_width
        if self._tool == "highlighter":
            color.setAlphaF(0.4)
            width = max(width, 12.0)
        pen = QPen(color)
        pen.setWidthF(width)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        return pen

    def _begin_live(self, point: QPointF) -> None:
        self._end_live()
        self._live = _LiveStroke(self._live_pen(), self._scene.sceneRect())
        self._scene.addItem(self._live)
        self._live.add_point(point.x(), point.y())

    def _end_live(self) -> None:
        if self._live is not None:
            self._scene.removeItem(self._live)
            self._live = None

    def _erase_at(self, point: QPointF) -> None:
        radius = max(self._pen_width * 2.0, 8.0)
        # A fast swipe delivers widely spaced move events: sample the segment from the
        # previous point so strokes between two samples are not skipped.
        last = getattr(self, "_erase_last", None)
        samples = [point]
        if last is not None:
            dx, dy = point.x() - last.x(), point.y() - last.y()
            steps = int(math.hypot(dx, dy) / (radius * 0.5))
            samples = [QPointF(last.x() + dx * i / (steps + 1), last.y() + dy * i / (steps + 1)) for i in range(1, steps + 1)] + [point]
        for p in samples:
            self._erase_ids.update(items_at(self._doc, (p.x(), p.y()), radius))
        self._erase_last = point

    def _shape_path(self, start: QPointF, end: QPointF) -> QPainterPath:
        temporary = ShapeItem("preview", self._tool, (start.x(), start.y()), (end.x(), end.y()), self._pen_color, self._pen_width)
        return self._path_for(temporary)

    def _update_shape_preview(self, end: QPointF) -> None:
        if self._shape_start is None:
            return
        if self._preview is None:
            self._preview = QGraphicsPathItem()
            preview_color = self._resolve_color(self._pen_color)
            preview_pen = QPen(preview_color)
            preview_pen.setWidthF(self._pen_width)
            self._preview.setPen(preview_pen)
            self._scene.addItem(self._preview)
        self._preview.setPath(self._shape_path(self._shape_start, end))

    def _commit_shape(self, end: QPointF) -> None:
        start = self._shape_start
        self._shape_start = None
        if self._preview is not None:
            self._scene.removeItem(self._preview)
            self._preview = None
        if start is None:
            return
        shape = ShapeItem(str(uuid.uuid4()), self._tool, (start.x(), start.y()), (end.x(), end.y()), self._pen_color, self._pen_width)
        self._execute(AddItem(shape))

    def _start_text(self, point: QPointF) -> None:
        if self._editable is not None:
            self._finish_text(self._editable.toPlainText(), self._editable.pos())
        editor = _EditableText(self._finish_text)
        editor.setPos(point)
        font = editor.font()
        font.setPixelSize(18)
        editor.setFont(font)
        editor.setDefaultTextColor(self._resolve_color(self._pen_color))
        editor.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self._scene.addItem(editor)
        editor.setFocus()
        self._editable = editor

    def _finish_text(self, text: str, position: QPointF) -> None:
        editor = self._editable
        if editor is None:
            return
        self._editable = None
        self._scene.removeItem(editor)
        content = text.strip()
        if content:
            self._execute(AddItem(TextItem(str(uuid.uuid4()), content, (position.x(), position.y()), 18.0, self._pen_color)))

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.TabletPress, QEvent.Type.TabletMove, QEvent.Type.TabletRelease):
            tablet = event
            if event.type() == QEvent.Type.TabletPress and tablet.pointerType() == QPointingDevice.PointerType.Eraser:
                self._tablet_eraser_restore = self._tool
                self._tool = "eraser"
            if event.type() == QEvent.Type.TabletPress:
                self.mousePressEvent(tablet)
            elif event.type() == QEvent.Type.TabletMove:
                self.mouseMoveEvent(tablet)
            else:
                self.mouseReleaseEvent(tablet)
                if self._tablet_eraser_restore is not None:
                    self._tool = self._tablet_eraser_restore
                    self._tablet_eraser_restore = None
            event.accept()
            return True
        return super().event(event)
