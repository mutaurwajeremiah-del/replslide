"""Ink Refinement Engine: tidies handwriting (smooth, level, size, align, space) and keeps it handwriting."""
from __future__ import annotations

import json
import math
import random

import pytest

from contracts.errors import ValidationError
from domain.ink_refinement import (
    DRAWING_HEIGHT,
    SIZES,
    RefineSettings,
    group_lines,
    refine_strokes,
    resample,
    restored_strokes,
    smooth_points,
    tidied_strokes,
    untidied,
    _box,
)
from domain.whiteboard import CommandStack, ReplaceItems, Stroke, WhiteboardDoc, AddItem


def _letter(x: float, base: float, h: float, *, tilt: float = 0.0, jitter: float = 2.0, rnd=None) -> list:
    """A jittery 'n'-like arch of height h whose bottom sits on ``base`` (+ tilt)."""
    rnd = rnd or random.Random(0)
    pts = []
    for i in range(30):
        t = i / 29
        px = x + t * h * 0.8
        py = base - h * math.sin(t * math.pi) + (px - 50) * tilt + rnd.uniform(-jitter, jitter)
        pts.append((px, py))
    return pts


def _sloped_line(tilt: float = 0.15, h: float = 60.0, words: int = 3, letters: int = 4):
    rnd = random.Random(1)
    strokes, x = [], 50.0
    for w in range(words):
        for l in range(letters):
            strokes.append(Stroke(f"s{w}{l}", _letter(x, 200 + rnd.uniform(-6, 6), h + rnd.uniform(-8, 8), tilt=tilt, rnd=rnd)))
            x += h * 0.9
        x += h * 1.2
    return strokes


def _heights(points_by_id, ids):
    return [max(p[1] for p in points_by_id[i]) - min(p[1] for p in points_by_id[i]) for i in ids]


def _bottoms(points_by_id, ids):
    return [max(p[1] for p in points_by_id[i]) for i in ids]


def test_settings_validate_and_coerce() -> None:
    assert RefineSettings().size_px == 24 and RefineSettings().strength == "balanced"
    with pytest.raises(ValidationError):
        RefineSettings(size_px=17)
    with pytest.raises(ValidationError):
        RefineSettings(strength="wild")
    assert RefineSettings.coerce("32", "enhanced") == RefineSettings(32, "enhanced")
    assert RefineSettings.coerce(None, 5) == RefineSettings()


def test_resample_keeps_ends_and_spacing() -> None:
    pts = resample([(0, 0), (10, 0), (10, 10)], 2.0)
    assert pts[0] == (0, 0) and pts[-1] == (10, 10)
    gaps = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 2)]
    assert all(abs(g - 2.0) < 1e-6 for g in gaps)


def test_smoothing_removes_jitter_but_pins_ends_and_corners() -> None:
    rnd = random.Random(3)
    jittery = [(x, 100 + rnd.uniform(-3, 3)) for x in range(0, 200, 2)]
    out = smooth_points(jittery, 2.0)
    assert out[0] == jittery[0] and out[-1] == jittery[-1]
    def rough(pts):
        return sum(abs(pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1)) / max(1, len(pts) - 1)
    assert rough(resample(out, 2.0)) < rough(jittery) * 0.5
    v = [(float(i), float(i)) for i in range(50)] + [(50.0 + i, 49.0 - i) for i in range(1, 50)]  # a 'v'
    sv = smooth_points(v, 3.0)
    tip = min(sv, key=lambda p: math.dist(p, (49.0, 49.0)))
    assert math.dist(tip, (49.0, 49.0)) < 1.0  # the corner of the v is kept sharp


def test_sloped_line_is_one_line_levelled_and_sized() -> None:
    strokes = _sloped_line()
    ids = [s.id for s in strokes]
    raw = {s.id: s.points for s in strokes}
    assert max(_bottoms(raw, ids)) - min(_bottoms(raw, ids)) > 90  # it really slopes
    res = refine_strokes(strokes, RefineSettings(24, "balanced"))
    assert res.lines == 1 and res.changed == len(strokes)
    b = _bottoms(res.points, ids)
    assert max(b) - min(b) < 8  # level
    assert sorted(_heights(res.points, ids))[len(ids) // 2] == pytest.approx(24, abs=3)  # sized


def test_writing_size_choice_is_followed() -> None:
    strokes = _sloped_line(tilt=0.0)
    ids = [s.id for s in strokes]
    for px in SIZES:
        res = refine_strokes(strokes, RefineSettings(px, "balanced"))
        med = sorted(_heights(res.points, ids))[len(ids) // 2]
        assert med == pytest.approx(px, rel=0.15), px


def test_strengths_differ_light_keeps_more_of_the_original() -> None:
    strokes = _sloped_line()
    ids = [s.id for s in strokes]
    light = refine_strokes(strokes, RefineSettings(24, "conservative"))
    strong = refine_strokes(strokes, RefineSettings(24, "enhanced"))
    light_h = sorted(_heights(light.points, ids))[6]
    assert 30 < light_h < 50  # half-way from ~60 px to 24 px
    spread = lambda r: max(_bottoms(r.points, ids)) - min(_bottoms(r.points, ids))
    assert spread(strong) < spread(light)


def test_strong_evens_out_word_gaps() -> None:
    rnd = random.Random(5)
    strokes, x = [], 50.0
    for w, gap in enumerate((40, 90, 70)):  # 90 px: a wide word gap, still the same line
        for l in range(3):
            strokes.append(Stroke(f"w{w}{l}", _letter(x, 200, 30, rnd=rnd, jitter=0.5)))
            x += 26
        x += gap
    res = refine_strokes(strokes, RefineSettings(24, "enhanced"))
    words = [[f"w{w}{l}" for l in range(3)] for w in range(3)]
    left = [min(p[0] for i in wd for p in res.points[i]) for wd in words]
    right = [max(p[0] for i in wd for p in res.points[i]) for wd in words]
    gaps = [left[i + 1] - right[i] for i in range(2)]
    assert abs(gaps[0] - gaps[1]) < 3.0


def test_drawings_and_highlighter_are_not_shrunk() -> None:
    circle = Stroke("c", [(300 + 140 * math.cos(a / 20), 300 + 140 * math.sin(a / 20)) for a in range(126)])
    hl = Stroke("h", [(0, 0), (50, 1), (100, 0)], highlighter=True)
    res = refine_strokes([circle, hl], RefineSettings(16, "enhanced"))
    assert "h" not in res.points
    ys = [p[1] for p in res.points["c"]]
    assert max(ys) - min(ys) > DRAWING_HEIGHT and res.drawings == 1


def test_i_dot_follows_its_line() -> None:
    strokes = _sloped_line(tilt=0.0, words=1)
    dot = Stroke("dot", [(80.0, 120.0), (81.0, 121.0)])
    lines = group_lines([_box(s.id, s.points) for s in strokes + [dot]])
    assert len(lines) == 1 and any(b.sid == "dot" for b in lines[0])


def test_two_lines_stay_two_lines() -> None:
    a = _sloped_line(tilt=0.0, words=1)
    b = [Stroke("b" + s.id, [(x, y + 150) for x, y in s.points]) for s in a]
    assert refine_strokes(a + b, RefineSettings()).lines == 2


def test_tidy_keeps_original_and_restore_and_undo_are_exact(tmp_path) -> None:
    strokes = _sloped_line()
    doc = WhiteboardDoc()
    stack = CommandStack(doc)
    for s in strokes:
        stack.execute(AddItem(s))
    new = tidied_strokes(untidied(doc.items), RefineSettings(32, "balanced"))
    stack.execute(ReplaceItems(new))
    t = doc.get("s00")
    assert t.original == strokes[0].points and t.points != strokes[0].points
    assert untidied(doc.items) == []  # nothing left to tidy
    # saved and loaded: the original survives
    from domain.whiteboard import load_board, save_board
    save_board(tmp_path / "b.json", doc)
    loaded = load_board(tmp_path / "b.json")
    assert loaded.get("s00").original == [tuple(p) for p in strokes[0].points]
    assert json.loads((tmp_path / "b.json").read_text())["items"][0]["original"]
    # restore puts the raw writing back
    stack.execute(ReplaceItems(restored_strokes(doc.items)))
    assert doc.get("s00").points == strokes[0].points and doc.get("s00").original is None
    stack.undo()  # undo the restore
    assert doc.get("s00").original is not None
    stack.undo()  # undo the tidy
    assert doc.get("s00") is strokes[0]
    assert [i.id for i in doc.items] == [s.id for s in strokes]  # z-order unchanged


def test_old_board_files_without_original_still_load() -> None:
    doc = WhiteboardDoc.from_dict({"version": 1, "items": [{"kind": "stroke", "id": "a", "points": [[0, 0], [1, 1]]}]})
    assert doc.get("a").original is None and doc.skipped == 0
    bad = WhiteboardDoc.from_dict({"version": 1, "items": [{"kind": "stroke", "id": "a", "points": [[0, 0]], "original": "x"}]})
    assert bad.skipped == 1


def test_refine_output_is_finite_and_robust_to_degenerate_input() -> None:
    weird = [
        Stroke("one", [(5.0, 5.0)]),
        Stroke("flat", [(0.0, 10.0), (100.0, 10.0)]),
        Stroke("same", [(3.0, 3.0)] * 10),
        Stroke("empty", []),
    ]
    res = refine_strokes(weird, RefineSettings())
    for pts in res.points.values():
        assert pts and all(math.isfinite(x) and math.isfinite(y) for x, y in pts)


def test_long_slanted_line_and_mid_size_shape_are_drawings() -> None:
    """Live run C6: one long freehand stroke (a drawn line) was shrunk to letter size."""
    rnd = random.Random(3)
    line = Stroke("ln", [(100 + i * 5.5, 400 - i * 1.8 + rnd.uniform(-1, 1)) for i in range(101)])  # 550 x 180
    box = Stroke("bx", [(500, 300), (700, 300), (700, 480), (500, 480), (500, 300)])  # 200 x 180
    res = refine_strokes([line, box], RefineSettings(24, "balanced"))
    assert res.drawings == 2
    for sid, (w, h) in (("ln", (550, 180)), ("bx", (200, 180))):
        xs = [p[0] for p in res.points[sid]]
        ys = [p[1] for p in res.points[sid]]
        assert max(xs) - min(xs) > 0.9 * w and max(ys) - min(ys) > 0.9 * h


def test_flat_underline_still_moves_with_its_writing() -> None:
    strokes = _sloped_line(tilt=0.0, words=2)
    under = Stroke("u", [(40.0 + i * 4.0, 206.0) for i in range(60)])  # 236 px long, flat
    res = refine_strokes(strokes + [under], RefineSettings(24, "balanced"))
    assert res.drawings == 0 and "u" in res.points


# The word "HIT" exactly as drawn on the board in a live run (pen strokes, board pixels).
_HIT = {
    "H1": [(98.0, 154.0), (98.0, 167.0), (97.0, 170.0), (97.0, 178.0), (96.0, 181.0), (94.0, 205.0)],
    "H2": [(128.0, 150.0), (129.0, 164.0), (130.0, 167.0), (130.0, 185.0), (131.0, 188.0), (132.0, 202.0)],
    "Hbar": [(96.0, 181.0), (107.0, 178.0), (112.0, 178.0), (125.0, 174.0), (130.0, 174.0)],
    "I": [(150.0, 148.0), (150.0, 166.0), (151.0, 169.0), (151.0, 180.0), (152.0, 183.0), (152.0, 194.0), (153.0, 201.0)],
    "Tbar": [(169.0, 148.0), (177.0, 146.0), (185.0, 146.0), (204.0, 142.0), (210.0, 142.0)],
    "Tstem": [(190.0, 146.0), (190.0, 160.0), (191.0, 163.0), (194.0, 198.0)],
}


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("strength", ["conservative", "balanced", "enhanced"])
def test_crossbars_stay_with_their_letters(size: int, strength: str) -> None:
    """Live run C4: the T's crossbar sat just above the letters, became a "line" of its own and
    was blown up to writing height (5x longer), while the rest of the word shrank."""
    strokes = [Stroke(k, list(v)) for k, v in _HIT.items()]
    res = refine_strokes(strokes, RefineSettings(size, strength))
    assert res.lines == 1
    pts = res.points

    def box(k):
        xs = [p[0] for p in pts[k]]
        ys = [p[1] for p in pts[k]]
        return min(xs), min(ys), max(xs), max(ys)

    stem, bar = box("Tstem"), box("Tbar")
    stem_h = stem[3] - stem[1]
    # the bar keeps its proportion to the stem (drawn 41 wide over a 52 tall stem)
    assert 0.5 < (bar[2] - bar[0]) / stem_h < 1.1
    # and still crosses the top of the stem
    assert bar[0] - 2 <= (stem[0] + stem[2]) / 2 <= bar[2] + 2
    assert abs(bar[3] - stem[1]) < 0.35 * stem_h
    hbar, h1, h2 = box("Hbar"), box("H1"), box("H2")
    assert h1[1] < (hbar[1] + hbar[3]) / 2 < h1[3] and hbar[0] < h2[2]


def test_a_lone_dash_is_not_blown_up_to_writing_size() -> None:
    dash = Stroke("d", [(300.0 + i * 2.0, 300.0 + (i % 2)) for i in range(20)])  # 38 x 1
    res = refine_strokes([dash], RefineSettings(40, "enhanced"))
    xs = [p[0] for p in res.points.get("d", dash.points)]
    assert max(xs) - min(xs) < 45
