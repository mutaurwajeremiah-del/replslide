from __future__ import annotations

import json
from pathlib import Path
from typing import List

import pytest

from contracts.errors import FileCorruptionError, ValidationError
from domain.whiteboard import (
    BOARD_SCHEMA_VERSION,
    AddItem,
    ClearBoard,
    CommandStack,
    RemoveItems,
    ShapeItem,
    Stroke,
    TextItem,
    WhiteboardDoc,
    items_at,
    load_board,
    save_board,
    stroke_hit,
)


def ids(doc: WhiteboardDoc) -> List[str]:
    return [i.id for i in doc.items]


def full_doc() -> WhiteboardDoc:
    doc = WhiteboardDoc()
    stack = CommandStack(doc)
    stack.execute(AddItem(Stroke("s1", [(0.0, 0.0), (10.0, 5.0), (20.0, 0.0)], "#ff0000", 4.0, True)))
    stack.execute(AddItem(ShapeItem("r1", "rect", (1.0, 2.0), (30.0, 40.0), "#00ff00", 2.0, "#112233")))
    stack.execute(AddItem(ShapeItem("e1", "ellipse", (5.0, 5.0), (25.0, 15.0))))
    stack.execute(AddItem(ShapeItem("l1", "line", (0.0, 0.0), (9.0, 9.0))))
    stack.execute(AddItem(ShapeItem("a1", "arrow", (0.0, 1.0), (9.0, 2.0), "#abcdef", 5.0)))
    stack.execute(AddItem(TextItem("t1", "Hello", (3.0, 4.0), 24.0, "#123456")))
    return doc


# --- model / serialisation ----------------------------------------------------


def test_schema_version_is_one() -> None:
    assert BOARD_SCHEMA_VERSION == 1
    assert WhiteboardDoc().to_dict() == {"version": 1, "items": []}


def test_round_trip_includes_every_item_type() -> None:
    doc = full_doc()
    raw = json.loads(json.dumps(doc.to_dict()))  # proves the dict is plain JSON
    back = WhiteboardDoc.from_dict(raw)
    assert back.skipped == 0
    assert back.items == doc.items
    assert ids(back) == ["s1", "r1", "e1", "l1", "a1", "t1"]
    assert back.get("t1") == TextItem("t1", "Hello", (3.0, 4.0), 24.0, "#123456")
    assert back.get("missing") is None


def test_defaults_fill_in_for_missing_optional_fields() -> None:
    raw = {
        "version": 1,
        "items": [
            {"kind": "stroke", "id": "s", "points": [[0, 0], [1, 1]]},
            {"kind": "shape", "id": "r", "shape_kind": "rect"},
            {"kind": "text", "id": "t", "text": "x"},
        ],
    }
    doc = WhiteboardDoc.from_dict(raw)
    assert doc.skipped == 0
    assert doc.get("s") == Stroke("s", [(0.0, 0.0), (1.0, 1.0)])
    assert doc.get("r") == ShapeItem("r", "rect")
    assert doc.get("t") == TextItem("t", "x")


def test_unknown_and_malformed_items_are_skipped_and_counted() -> None:
    raw = {
        "version": 1,
        "items": [
            {"kind": "stroke", "id": "ok", "points": [[0, 0], [1, 1]]},
            {"kind": "hologram", "id": "h"},  # unknown kind
            {"kind": "stroke", "id": "bad-points", "points": [[0, "x"]]},
            {"kind": "stroke", "points": [[0, 0]]},  # no id
            {"kind": "shape", "id": "star", "shape_kind": "star"},  # unknown shape kind
            {"kind": "text", "id": "t", "text": 5},
            "not an object",
            {"kind": "stroke", "id": "ok", "points": [[2, 2]]},  # repeated id
            {"kind": "text", "id": "fine", "text": "kept"},
        ],
    }
    doc = WhiteboardDoc.from_dict(raw)
    assert ids(doc) == ["ok", "fine"]
    assert doc.skipped == 7


def test_non_finite_numbers_are_malformed() -> None:
    raw = {"version": 1, "items": [{"kind": "text", "id": "t", "text": "x", "size": float("nan")}]}
    doc = WhiteboardDoc.from_dict(raw)
    assert ids(doc) == [] and doc.skipped == 1


def test_newer_version_loads_best_effort() -> None:
    raw = {
        "version": 7,
        "items": [
            {"kind": "text", "id": "t", "text": "kept"},
            {"kind": "sticky_note", "id": "n", "text": "future feature"},
        ],
    }
    doc = WhiteboardDoc.from_dict(raw)
    assert ids(doc) == ["t"]
    assert doc.skipped == 1


def test_wrong_top_level_or_version_type_is_corrupt() -> None:
    for bad in ([], "text", 5, None):
        with pytest.raises(FileCorruptionError) as exc:
            WhiteboardDoc.from_dict(bad)  # type: ignore[arg-type]
        assert exc.value.info.code == "BOARD_CORRUPT"
    for bad_version in ("1", None, 1.5, True, 0, -2):
        with pytest.raises(FileCorruptionError) as exc:
            WhiteboardDoc.from_dict({"version": bad_version, "items": []})
        assert exc.value.info.code == "BOARD_CORRUPT"
    with pytest.raises(FileCorruptionError) as exc:
        WhiteboardDoc.from_dict({"version": 1, "items": "nope"})
    assert exc.value.info.code == "BOARD_CORRUPT"
    with pytest.raises(FileCorruptionError) as exc:
        WhiteboardDoc.from_dict({"version": 1})
    assert exc.value.info.code == "BOARD_CORRUPT"


# --- commands and stack -----------------------------------------------------------


def test_add_undo_redo_sequence() -> None:
    doc = WhiteboardDoc()
    stack = CommandStack(doc)
    assert not stack.can_undo and not stack.can_redo
    assert stack.undo() is False and stack.redo() is False
    stack.execute(AddItem(TextItem("a", "A")))
    stack.execute(AddItem(TextItem("b", "B")))
    assert ids(doc) == ["a", "b"] and stack.can_undo
    assert stack.undo() is True
    assert ids(doc) == ["a"] and stack.can_redo
    assert doc.get("b") is None
    assert stack.redo() is True
    assert ids(doc) == ["a", "b"]
    assert stack.redo() is False


def test_execute_clears_redo() -> None:
    doc = WhiteboardDoc()
    stack = CommandStack(doc)
    stack.execute(AddItem(TextItem("a", "A")))
    stack.undo()
    assert stack.can_redo
    stack.execute(AddItem(TextItem("b", "B")))
    assert not stack.can_redo
    assert ids(doc) == ["b"]


def test_adding_a_repeated_id_is_a_validation_error_and_not_recorded() -> None:
    doc = WhiteboardDoc()
    stack = CommandStack(doc)
    stack.execute(AddItem(TextItem("a", "A")))
    with pytest.raises(ValidationError) as exc:
        stack.execute(AddItem(TextItem("a", "again")))
    assert exc.value.info.code == "DUPLICATE_ITEM"
    assert ids(doc) == ["a"]
    stack.undo()
    assert ids(doc) == []
    assert stack.can_undo is False  # the failed add never reached the history


def test_remove_then_undo_restores_z_order() -> None:
    doc = WhiteboardDoc()
    stack = CommandStack(doc)
    for name in "abcde":
        stack.execute(AddItem(TextItem(name, name.upper())))
    stack.execute(RemoveItems(["b", "d"]))
    assert ids(doc) == ["a", "c", "e"]
    stack.undo()
    assert ids(doc) == ["a", "b", "c", "d", "e"]
    stack.redo()
    assert ids(doc) == ["a", "c", "e"]
    stack.undo()
    assert ids(doc) == ["a", "b", "c", "d", "e"]


def test_remove_ignores_unknown_ids_and_restores_edges() -> None:
    doc = WhiteboardDoc()
    stack = CommandStack(doc)
    for name in "abc":
        stack.execute(AddItem(TextItem(name, name)))
    stack.execute(RemoveItems(["a", "c", "zzz"]))
    assert ids(doc) == ["b"]
    stack.undo()
    assert ids(doc) == ["a", "b", "c"]


def test_clear_board_and_undo() -> None:
    doc = full_doc()
    before = ids(doc)
    stack = CommandStack(doc)
    stack.execute(ClearBoard())
    assert doc.items == [] and doc.get("s1") is None
    stack.undo()
    assert ids(doc) == before
    assert doc.get("t1") is not None
    stack.redo()
    assert doc.items == []


def test_depth_cap_drops_oldest_entries() -> None:
    doc = WhiteboardDoc()
    stack = CommandStack(doc, max_depth=3)
    for n in range(5):
        stack.execute(AddItem(TextItem(f"i{n}", str(n))))
    assert ids(doc) == ["i0", "i1", "i2", "i3", "i4"]
    assert [stack.undo() for _ in range(4)] == [True, True, True, False]
    assert ids(doc) == ["i0", "i1"]  # the two oldest adds fell off the history and cannot be undone


def test_bad_depth_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CommandStack(WhiteboardDoc(), max_depth=0)


def test_items_property_is_a_copy() -> None:
    doc = full_doc()
    doc.items.clear()
    assert len(doc.items) == 6


# --- hit testing ----------------------------------------------------------------------


def test_stroke_hit_near_and_far() -> None:
    s = Stroke("s", [(0.0, 0.0), (10.0, 0.0)], width=2.0)
    assert stroke_hit(s, (5.0, 1.5), 1.0) is True  # 1.5 <= 1 + 1
    assert stroke_hit(s, (5.0, 3.0), 1.0) is False
    assert stroke_hit(s, (-1.5, 0.0), 1.0) is True  # beyond the end, measured to the end point
    assert stroke_hit(s, (-3.0, 0.0), 1.0) is False


def test_single_point_stroke_uses_point_distance() -> None:
    s = Stroke("dot", [(5.0, 5.0)], width=1.0)
    assert stroke_hit(s, (5.0, 5.4), 0.0) is True
    assert stroke_hit(s, (5.0, 6.0), 0.0) is False
    assert stroke_hit(Stroke("empty", []), (0.0, 0.0), 100.0) is False


def test_items_at_returns_topmost_first() -> None:
    doc = WhiteboardDoc()
    stack = CommandStack(doc)
    stack.execute(AddItem(Stroke("bottom", [(0.0, 0.0), (10.0, 0.0)])))
    stack.execute(AddItem(Stroke("middle", [(0.0, 0.0), (10.0, 0.0)])))
    stack.execute(AddItem(Stroke("top", [(0.0, 0.0), (10.0, 0.0)])))
    stack.execute(AddItem(Stroke("away", [(0.0, 50.0), (10.0, 50.0)])))
    assert items_at(doc, (5.0, 0.0), 2.0) == ["top", "middle", "bottom"]
    assert items_at(doc, (500.0, 500.0), 2.0) == []


def test_rect_outline_versus_fill() -> None:
    doc = WhiteboardDoc()
    doc._insert(0, ShapeItem("hollow", "rect", (0.0, 0.0), (100.0, 100.0), width=2.0))
    doc._insert(1, ShapeItem("solid", "rect", (200.0, 0.0), (300.0, 100.0), width=2.0, fill="#fff"))
    assert items_at(doc, (0.0, 50.0), 2.0) == ["hollow"]  # on the outline
    assert items_at(doc, (50.0, 50.0), 2.0) == []  # empty middle of an unfilled rect
    assert items_at(doc, (250.0, 50.0), 2.0) == ["solid"]  # inside a filled rect
    assert items_at(doc, (103.0, 50.0), 2.0) == ["hollow"]  # just outside, within tolerance
    assert items_at(doc, (120.0, 50.0), 2.0) == []


def test_ellipse_outline_and_fill() -> None:
    doc = WhiteboardDoc()
    doc._insert(0, ShapeItem("ring", "ellipse", (0.0, 0.0), (100.0, 60.0), width=2.0))
    doc._insert(1, ShapeItem("disc", "ellipse", (200.0, 0.0), (300.0, 60.0), width=2.0, fill="#000"))
    assert items_at(doc, (100.0, 30.0), 2.0) == ["ring"]  # right-most point of the outline
    assert items_at(doc, (50.0, 30.0), 2.0) == []  # centre of the hollow ellipse
    assert items_at(doc, (250.0, 30.0), 2.0) == ["disc"]
    assert items_at(doc, (150.0, 30.0), 2.0) == []


def test_line_arrow_and_text_hits() -> None:
    doc = WhiteboardDoc()
    doc._insert(0, ShapeItem("ln", "line", (0.0, 0.0), (100.0, 0.0), width=2.0))
    doc._insert(1, ShapeItem("ar", "arrow", (0.0, 50.0), (100.0, 50.0), width=2.0))
    doc._insert(2, TextItem("tx", "hello", (0.0, 100.0), 20.0))  # box about 60 x 20
    assert items_at(doc, (50.0, 2.0), 1.0) == ["ln"]
    assert items_at(doc, (50.0, 30.0), 1.0) == []
    assert items_at(doc, (50.0, 51.0), 1.0) == ["ar"]
    assert items_at(doc, (30.0, 110.0), 1.0) == ["tx"]
    assert items_at(doc, (90.0, 110.0), 1.0) == []


# --- persistence -------------------------------------------------------------------------


def test_save_and_load_via_tmp_path(tmp_path: Path) -> None:
    doc = full_doc()
    target = tmp_path / "board.json"
    save_board(target, doc)
    assert json.loads(target.read_text(encoding="utf-8"))["version"] == 1
    back = load_board(target)
    assert back.items == doc.items
    assert back.skipped == 0


def test_load_corrupt_files(tmp_path: Path) -> None:
    cases = {
        "garbage.json": "{not json",
        "list.json": "[1, 2, 3]",
        "nover.json": json.dumps({"items": []}),
        "strver.json": json.dumps({"version": "1", "items": []}),
        "empty.json": "",
    }
    for name, content in cases.items():
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        with pytest.raises(FileCorruptionError) as exc:
            load_board(path)
        assert exc.value.info.code == "BOARD_CORRUPT", name


def test_corrupt_message_names_the_file(tmp_path: Path) -> None:
    path = tmp_path / "lesson1.board"
    path.write_text("{oops", encoding="utf-8")
    with pytest.raises(FileCorruptionError) as exc:
        load_board(path)
    assert "lesson1.board" in exc.value.info.safe_message


def test_load_skips_bad_items_but_still_loads(tmp_path: Path) -> None:
    path = tmp_path / "partial.json"
    path.write_text(
        json.dumps({"version": 1, "items": [{"kind": "alien", "id": "x"}, {"kind": "text", "id": "t", "text": "hi"}]}),
        encoding="utf-8",
    )
    doc = load_board(path)
    assert ids(doc) == ["t"] and doc.skipped == 1
