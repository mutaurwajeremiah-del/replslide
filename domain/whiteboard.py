# NOTE: a ShapeItem's own kind is stored as "shape_kind" in JSON because "kind" already names the item type; text pos is its top-left corner.
from __future__ import annotations

import json
import logging
import math
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Protocol, Sequence, Set, Tuple, Union

from contracts.errors import FileCorruptionError, ValidationError
from core.atomicio import atomic_write_text, read_text_limited

_log = logging.getLogger(__name__)

Point = Tuple[float, float]

BOARD_SCHEMA_VERSION: int = 1
_MAX_BOARD_BYTES = 5 * 1024 * 1024
_SHAPE_KINDS = ("rect", "ellipse", "line", "arrow")
_ELLIPSE_SEGMENTS = 72


@dataclass
class Stroke:
    """A freehand pen or highlighter stroke."""

    id: str
    points: "list[Point]"
    color: str = "#000000"  # token key or hex (data only; the view resolves it)
    width: float = 3.0
    highlighter: bool = False
    # Ink refinement: the raw points the teacher drew, kept while ``points`` holds the tidied
    # version so "Restore original writing" can always undo it (None = never tidied).
    original: "Optional[list[Point]]" = None


@dataclass
class ShapeItem:
    """A rectangle, ellipse, line or arrow defined by two corner/end points."""

    id: str
    kind: str  # "rect" | "ellipse" | "line" | "arrow"
    p1: Point = (0.0, 0.0)
    p2: Point = (0.0, 0.0)
    color: str = "#000000"
    width: float = 3.0
    fill: Optional[str] = None


@dataclass
class TextItem:
    """A text label placed at its top-left corner."""

    id: str
    text: str
    pos: Point = (0.0, 0.0)
    size: float = 18.0
    color: str = "#000000"


Item = Union[Stroke, ShapeItem, TextItem]


class _BadItem(ValueError):
    """Internal: one board item could not be understood (it is skipped and counted)."""


def _corrupt(message: str, detail: Optional[str] = None) -> FileCorruptionError:
    return FileCorruptionError("BOARD_CORRUPT", message, "choose_another_file", detail)


def _num(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _BadItem(f"{what} is not a finite number")
    return float(value)


def _text(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise _BadItem(f"{what} is not text")
    return value


def _point(value: object, what: str) -> Point:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise _BadItem(f"{what} is not a point")
    return (_num(value[0], what), _num(value[1], what))


def _points(value: object, what: str) -> "list[Point]":
    if not isinstance(value, (list, tuple)):
        raise _BadItem(f"{what} is not a list")
    return [_point(v, what) for v in value]


def _points_or_none(value: object, what: str) -> "Optional[list[Point]]":
    return None if value is None else _points(value, what)


def _bool(value: object, what: str) -> bool:
    if not isinstance(value, bool):
        raise _BadItem(f"{what} is not true/false")
    return value


def _text_or_none(value: object, what: str) -> Optional[str]:
    return None if value is None else _text(value, what)


def _required(raw: Mapping[str, Any], key: str, conv: Callable[[object, str], Any]) -> Any:
    if key not in raw:
        raise _BadItem(f"{key} is missing")
    return conv(raw[key], key)


def _optional(raw: Mapping[str, Any], key: str, default: Any, conv: Callable[[object, str], Any]) -> Any:
    return conv(raw[key], key) if key in raw else default


def _item_from_dict(raw: object) -> Item:
    """Parse one serialised item or raise _BadItem."""
    if not isinstance(raw, Mapping):
        raise _BadItem("item is not an object")
    kind = raw.get("kind")
    item_id = _required(raw, "id", _text)
    if not item_id:
        raise _BadItem("id is empty")
    if kind == "stroke":
        return Stroke(
            id=item_id,
            points=_required(raw, "points", _points),
            color=_optional(raw, "color", "#000000", _text),
            width=_optional(raw, "width", 3.0, _num),
            highlighter=_optional(raw, "highlighter", False, _bool),
            original=_optional(raw, "original", None, _points_or_none),
        )
    if kind == "shape":
        shape_kind = _required(raw, "shape_kind", _text)
        if shape_kind not in _SHAPE_KINDS:
            raise _BadItem(f"shape kind {shape_kind!r} is unknown")
        return ShapeItem(
            id=item_id,
            kind=shape_kind,
            p1=_optional(raw, "p1", (0.0, 0.0), _point),
            p2=_optional(raw, "p2", (0.0, 0.0), _point),
            color=_optional(raw, "color", "#000000", _text),
            width=_optional(raw, "width", 3.0, _num),
            fill=_optional(raw, "fill", None, _text_or_none),
        )
    if kind == "text":
        return TextItem(
            id=item_id,
            text=_required(raw, "text", _text),
            pos=_optional(raw, "pos", (0.0, 0.0), _point),
            size=_optional(raw, "size", 18.0, _num),
            color=_optional(raw, "color", "#000000", _text),
        )
    raise _BadItem(f"item kind {kind!r} is unknown")


def _item_to_dict(item: Item) -> "dict[str, Any]":
    if isinstance(item, Stroke):
        out: "dict[str, Any]" = {
            "kind": "stroke",
            "id": item.id,
            "points": [[x, y] for x, y in item.points],
            "color": item.color,
            "width": item.width,
            "highlighter": item.highlighter,
        }
        if item.original is not None:  # additive key: older builds ignore it
            out["original"] = [[x, y] for x, y in item.original]
        return out
    if isinstance(item, ShapeItem):
        return {
            "kind": "shape",
            "id": item.id,
            "shape_kind": item.kind,
            "p1": [item.p1[0], item.p1[1]],
            "p2": [item.p2[0], item.p2[1]],
            "color": item.color,
            "width": item.width,
            "fill": item.fill,
        }
    return {
        "kind": "text",
        "id": item.id,
        "text": item.text,
        "pos": [item.pos[0], item.pos[1]],
        "size": item.size,
        "color": item.color,
    }


@dataclass(frozen=True)
class Underlay:
    """P3-26 "Trace over": an image (copied into ``.pw/``) drawn under the board at an opacity.

    ``file`` is a bare file name inside the project's ``.pw`` folder; ``rect`` is its placement
    in board coordinates (fixed, so drawings stay aligned with it)."""

    file: str
    opacity: float = 0.35
    rect: Tuple[float, float, float, float] = (0.0, 0.0, 640.0, 360.0)

    def to_dict(self) -> "dict[str, Any]":
        return {"file": self.file, "opacity": round(self.opacity, 3), "rect": [round(v, 2) for v in self.rect]}

    @staticmethod
    def from_dict(raw: Any) -> "Optional[Underlay]":
        """Tolerant: anything odd (paths, NaN, wrong types) means "no underlay"."""
        if not isinstance(raw, Mapping):
            return None
        name = raw.get("file")
        if not isinstance(name, str) or not _UNDERLAY_NAME.fullmatch(name):
            return None
        try:
            op = float(raw.get("opacity", 0.35))
            rect = tuple(float(v) for v in raw.get("rect", (0, 0, 640, 360)))
        except (TypeError, ValueError):
            return None
        if len(rect) != 4 or not all(math.isfinite(v) for v in rect + (op,)) or rect[2] <= 0 or rect[3] <= 0:
            return None
        return Underlay(name, clamp_opacity(op), rect)  # type: ignore[arg-type]


_UNDERLAY_NAME = re.compile(r"board_underlay\.(png|jpg|jpeg|bmp|gif|webp)", re.IGNORECASE)


def clamp_opacity(value: float) -> float:
    return max(0.05, min(1.0, float(value)))


def fit_rect(img_w: float, img_h: float, box_w: float, box_h: float, margin: float = 16.0) -> Tuple[float, float, float, float]:
    """Place an image inside a box, aspect kept, centred, never upscaled past 1:1."""
    if img_w <= 0 or img_h <= 0:
        return (margin, margin, max(1.0, box_w - 2 * margin), max(1.0, box_h - 2 * margin))
    avail_w, avail_h = max(1.0, box_w - 2 * margin), max(1.0, box_h - 2 * margin)
    k = min(avail_w / img_w, avail_h / img_h, 1.0)
    w, h = img_w * k, img_h * k
    return (margin + (avail_w - w) / 2, margin + (avail_h - h) / 2, w, h)


class WhiteboardDoc:
    """Ordered whiteboard items (oldest first = bottom of the z-order)."""

    skipped: int

    def __init__(self) -> None:
        self._items: "List[Item]" = []
        self._by_id: "Dict[str, Item]" = {}
        self.skipped = 0
        self.underlay: Optional[Underlay] = None  # P3-26 trace-over image (additive key)

    @property
    def items(self) -> "list[Item]":
        """A copy of the items in z-order, oldest first."""
        return list(self._items)

    def get(self, item_id: str) -> Optional[Item]:
        """Return the item with this id, or None."""
        return self._by_id.get(item_id)

    def to_dict(self) -> "dict[str, Any]":
        """Versioned, JSON-ready form of the board."""
        out: "dict[str, Any]" = {"version": BOARD_SCHEMA_VERSION, "items": [_item_to_dict(i) for i in self._items]}
        if self.underlay is not None:
            out["underlay"] = self.underlay.to_dict()  # optional; older builds ignore it
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "WhiteboardDoc":
        """Rebuild a board; bad or unknown items are skipped and counted in `skipped`."""
        if not isinstance(raw, Mapping):
            raise _corrupt("The whiteboard data could not be read.", "top level is not an object")
        version = raw.get("version")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise _corrupt("The whiteboard data could not be read.", "version is missing or not a number")
        entries = raw.get("items")
        if not isinstance(entries, list):
            raise _corrupt("The whiteboard data could not be read.", "items is not a list")
        doc = cls()
        # A NEWER version still loads best-effort: unknown kinds are skipped rather than rejected.
        for entry in entries:
            try:
                item = _item_from_dict(entry)
            except _BadItem as exc:
                doc.skipped += 1
                _log.debug("Skipped whiteboard item: %s", exc)
                continue
            if item.id in doc._by_id:
                doc.skipped += 1
                _log.debug("Skipped whiteboard item with repeated id %s", item.id)
                continue
            doc._insert(len(doc._items), item)
        doc.underlay = Underlay.from_dict(raw.get("underlay"))
        return doc

    # Mutators are module-private: only the commands below change a board, so undo stays exact.

    def _insert(self, index: int, item: Item) -> None:
        self._items.insert(index, item)
        self._by_id[item.id] = item

    def _remove_ids(self, ids: "Set[str]") -> None:
        self._items = [i for i in self._items if i.id not in ids]
        for item_id in ids:
            self._by_id.pop(item_id, None)

    def _swap(self, old: Item, new: Item) -> None:
        index = next(i for i, it in enumerate(self._items) if it is old)
        self._items[index] = new
        self._by_id[new.id] = new

    def _replace_all(self, items: "List[Item]") -> None:
        self._items = list(items)
        self._by_id = {i.id: i for i in self._items}


class Command(Protocol):
    """An undoable board change."""

    def apply(self, doc: WhiteboardDoc) -> None: ...

    def revert(self, doc: WhiteboardDoc) -> None: ...


class AddItem:
    """Append one item on top of the z-order."""

    def __init__(self, item: Item) -> None:
        self._item = item

    def apply(self, doc: WhiteboardDoc) -> None:
        """Append the item; its id must be new."""
        if doc.get(self._item.id) is not None:
            raise ValidationError("DUPLICATE_ITEM", f"The whiteboard already has an item named {self._item.id}.")
        doc._insert(len(doc._items), self._item)

    def revert(self, doc: WhiteboardDoc) -> None:
        """Remove the item again."""
        doc._remove_ids({self._item.id})


class RemoveItems:
    """Remove items by id, remembering their z-order positions for undo."""

    def __init__(self, item_ids: Sequence[str]) -> None:
        self._ids: "Set[str]" = set(item_ids)
        self._removed: "List[Tuple[int, Item]]" = []

    def apply(self, doc: WhiteboardDoc) -> None:
        """Remove every listed item that exists, recording where each one was."""
        self._removed = [(index, item) for index, item in enumerate(doc._items) if item.id in self._ids]
        doc._remove_ids({item.id for _, item in self._removed})

    def revert(self, doc: WhiteboardDoc) -> None:
        """Put the removed items back at their original positions."""
        # Ascending index order: each insert lands on its original slot because lower slots are already restored.
        for index, item in self._removed:
            doc._insert(min(index, len(doc._items)), item)


class ReplaceItems:
    """Swap items for new versions with the same ids, in place (ink refinement, restore).

    Items whose id is no longer on the board are ignored; undo puts the old objects back."""

    def __init__(self, new_items: Sequence[Item]) -> None:
        self._new: "List[Item]" = list(new_items)
        self._old: "List[Item]" = []

    def apply(self, doc: WhiteboardDoc) -> None:
        self._old = []
        for item in self._new:
            old = doc.get(item.id)
            if old is None:
                continue
            self._old.append(old)
            doc._swap(old, item)

    def revert(self, doc: WhiteboardDoc) -> None:
        for old in self._old:
            cur = doc.get(old.id)
            if cur is not None:
                doc._swap(cur, old)

    @property
    def count(self) -> int:
        return len(self._old)


class ClearBoard:
    """Remove everything; undo restores all items in order."""

    def __init__(self) -> None:
        self._saved: "List[Item]" = []

    def apply(self, doc: WhiteboardDoc) -> None:
        """Remember the items (references, not copies of a canvas) and empty the board."""
        self._saved = list(doc._items)
        doc._replace_all([])

    def revert(self, doc: WhiteboardDoc) -> None:
        """Restore the remembered items."""
        doc._replace_all(self._saved)


class CommandStack:
    """Bounded undo/redo history of commands; never stores canvas copies."""

    def __init__(self, doc: WhiteboardDoc, *, max_depth: int = 500) -> None:
        if max_depth < 1:
            raise ValidationError("BAD_UNDO_DEPTH", "The undo history must hold at least one step.")
        self._doc = doc
        # deque(maxlen) drops the OLDEST undo entry when full, which is the required cap behaviour.
        self._undo: "Deque[Command]" = deque(maxlen=max_depth)
        self._redo: "List[Command]" = []

    def execute(self, cmd: Command) -> None:
        """Apply a command, make it undoable and forget any redo history."""
        cmd.apply(self._doc)
        self._undo.append(cmd)
        self._redo.clear()

    def undo(self) -> bool:
        """Revert the latest command; False when there is nothing to undo."""
        if not self._undo:
            return False
        cmd = self._undo[-1]
        cmd.revert(self._doc)
        self._undo.pop()
        self._redo.append(cmd)
        return True

    def redo(self) -> bool:
        """Re-apply the most recently undone command; False when there is nothing to redo."""
        if not self._redo:
            return False
        cmd = self._redo[-1]
        cmd.apply(self._doc)
        self._redo.pop()
        self._undo.append(cmd)
        return True

    @property
    def can_undo(self) -> bool:
        """True when undo() would do something."""
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        """True when redo() would do something."""
        return bool(self._redo)


# --- hit testing ------------------------------------------------------------


def _segment_distance(p: Point, a: Point, b: Point) -> float:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    length_sq = dx * dx + dy * dy
    if length_sq == 0.0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length_sq))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _polyline_distance(p: Point, points: Sequence[Point]) -> float:
    if len(points) == 1:
        return math.hypot(p[0] - points[0][0], p[1] - points[0][1])
    return min(_segment_distance(p, points[i], points[i + 1]) for i in range(len(points) - 1))


def stroke_hit(stroke: Stroke, point: Point, radius: float) -> bool:
    """True when the point is within radius (plus half the pen width) of the stroke."""
    if not stroke.points:
        return False
    return _polyline_distance(point, stroke.points) <= radius + stroke.width / 2.0


def _normalised_box(p1: Point, p2: Point) -> Tuple[float, float, float, float]:
    return (min(p1[0], p2[0]), min(p1[1], p2[1]), max(p1[0], p2[0]), max(p1[1], p2[1]))


def _rect_hit(item: ShapeItem, point: Point, tol: float) -> bool:
    x0, y0, x1, y1 = _normalised_box(item.p1, item.p2)
    dx = max(x0 - point[0], 0.0, point[0] - x1)
    dy = max(y0 - point[1], 0.0, point[1] - y1)
    outside = math.hypot(dx, dy)
    if item.fill is not None:
        return outside <= tol
    if outside > 0.0:
        return outside <= tol
    # Unfilled: only the outline counts, so a click in the empty middle does not erase it.
    inner = min(point[0] - x0, x1 - point[0], point[1] - y0, y1 - point[1])
    return inner <= tol


def _ellipse_hit(item: ShapeItem, point: Point, tol: float) -> bool:
    x0, y0, x1, y1 = _normalised_box(item.p1, item.p2)
    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0
    a = (x1 - x0) / 2.0
    b = (y1 - y0) / 2.0
    if a <= 0.0 or b <= 0.0:
        return _segment_distance(point, (x0, y0), (x1, y1)) <= tol
    if item.fill is not None and ((point[0] - cx) / a) ** 2 + ((point[1] - cy) / b) ** 2 <= 1.0:
        return True
    # Polygon approximation of the outline: simple and accurate to a fraction of a pixel at board sizes.
    ring = [
        (
            cx + a * math.cos(2.0 * math.pi * i / _ELLIPSE_SEGMENTS),
            cy + b * math.sin(2.0 * math.pi * i / _ELLIPSE_SEGMENTS),
        )
        for i in range(_ELLIPSE_SEGMENTS + 1)
    ]
    return _polyline_distance(point, ring) <= tol


def _text_hit(item: TextItem, point: Point, radius: float) -> bool:
    width = len(item.text) * item.size * 0.6
    height = item.size
    x0, y0 = item.pos
    return (x0 - radius <= point[0] <= x0 + width + radius) and (y0 - radius <= point[1] <= y0 + height + radius)


def _item_hit(item: Item, point: Point, radius: float) -> bool:
    if isinstance(item, Stroke):
        return stroke_hit(item, point, radius)
    if isinstance(item, TextItem):
        return _text_hit(item, point, radius)
    tol = radius + item.width / 2.0
    if item.kind in ("line", "arrow"):
        return _segment_distance(point, item.p1, item.p2) <= tol
    if item.kind == "ellipse":
        return _ellipse_hit(item, point, tol)
    return _rect_hit(item, point, tol)


def items_at(doc: WhiteboardDoc, point: Point, radius: float) -> "list[str]":
    """Ids of items under the point, topmost first (the object eraser removes these)."""
    return [item.id for item in reversed(doc.items) if _item_hit(item, point, radius)]


# --- persistence --------------------------------------------------------------


def save_board(path: Path, doc: WhiteboardDoc) -> None:
    """Write the board atomically so a crash cannot leave half a file."""
    atomic_write_text(path, json.dumps(doc.to_dict()))


def load_board(path: Path) -> WhiteboardDoc:
    """Read a board file (5 MB limit); unreadable content raises FileCorruptionError BOARD_CORRUPT."""
    text = read_text_limited(path, max_bytes=_MAX_BOARD_BYTES)
    try:
        raw = json.loads(text)
    except (ValueError, RecursionError) as exc:  # RecursionError: absurdly nested JSON
        raise _corrupt(f"The whiteboard file {Path(path).name} could not be read.", str(exc)) from exc
    return WhiteboardDoc.from_dict(raw)
