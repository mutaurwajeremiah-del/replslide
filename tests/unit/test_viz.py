"""P2-11: @viz grammar and timeline."""
from __future__ import annotations

import pytest

from domain.viz import VizError, VizFrame, VizTimeline, apply_line, is_viz_line


def test_array_swap_cmp_mark_set_label() -> None:
    f = apply_line(VizFrame(), "@viz array [5,2,9,1] swap=0,1")
    assert f.array == (2, 5, 9, 1) and f.swap == (0, 1)
    f = apply_line(f, '@viz array cmp=2,3 label="9 vs 1"')
    assert f.array == (2, 5, 9, 1) and f.cmp == (2, 3) and f.swap == () and f.label == "9 vs 1"
    f = apply_line(f, "@viz array mark=0,1 set=3:4.5")
    assert f.array == (2, 5, 9, 4.5) and set(f.mark) == {0, 1, 3}


def test_pointers_persist_and_hide() -> None:
    f = apply_line(VizFrame(array=(1, 2, 3)), "@viz pointer i=0 j=2")
    assert dict(f.pointers) == {"i": 0, "j": 2}
    f = apply_line(f, "@viz array cmp=0,1")
    assert dict(f.pointers) == {"i": 0, "j": 2}
    f = apply_line(f, "@viz pointer j=-1")
    assert dict(f.pointers) == {"i": 0}


def test_stack_forms() -> None:
    f = apply_line(VizFrame(), "@viz stack [1,2]")
    f = apply_line(f, "@viz stack push 7")
    assert f.stack == (1, 2, 7)
    f = apply_line(f, "@viz stack pop")
    assert f.stack == (1, 2)


@pytest.mark.parametrize(
    "line",
    ["@viz array [1,x]", "@viz array swap=0,9", "@viz array swap=0", "@viz heap [1]", "@viz stack pop",
     "@viz pointer i", "@viz array [1,2] junk", "hello"],
)
def test_bad_lines_raise(line: str) -> None:
    with pytest.raises(VizError):
        apply_line(VizFrame(), line)


def test_timeline_skips_bad_lines_and_caps() -> None:
    t = VizTimeline(max_frames=3)
    assert t.feed("@viz array [3,1,2]") is not None
    assert t.feed("@viz array swap=0,7") is None
    assert len(t.errors) == 1 and "outside the array" in t.errors[0]
    for _ in range(5):
        t.feed("@viz array cmp=0,1")
    assert len(t.frames) == 3
    assert is_viz_line("  @viz stack [1]") and not is_viz_line("@vizzy") and not is_viz_line("x @viz")
