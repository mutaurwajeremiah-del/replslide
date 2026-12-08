from __future__ import annotations

import pytest

from application.tab_controller import TabController
from contracts.errors import ValidationError


def opened(*names: str) -> TabController:
    tabs = TabController()
    for name in names:
        tabs.open(name)
    return tabs


def test_empty_controller() -> None:
    tabs = TabController()
    assert tabs.active is None
    assert tabs.order == []
    assert tabs.mru_next() is None and tabs.mru_prev() is None
    assert tabs.overflow(3) == []
    tabs.commit_mru()  # harmless
    assert tabs.active is None


def test_open_activates_and_tracks_mru() -> None:
    tabs = opened("a.c", "b.c", "c.c")
    assert tabs.active == "c.c"
    assert tabs.order == ["a.c", "b.c", "c.c"]
    tabs.activate("a.c")
    assert tabs.active == "a.c"
    assert tabs.order == ["a.c", "b.c", "c.c"]  # activation never reorders the visual tabs


def test_opening_an_existing_path_only_activates() -> None:
    tabs = opened("a.c", "b.c")
    tabs.open("a.c", read_only=True)
    assert tabs.order == ["a.c", "b.c"]
    assert tabs.active == "a.c"
    assert tabs.is_read_only("a.c") is False  # the existing tab keeps its original mode


def test_open_in_background_keeps_active() -> None:
    tabs = opened("a.c")
    tabs.open("b.c", activate=False)
    assert tabs.active == "a.c"
    assert tabs.order == ["a.c", "b.c"]
    only = TabController()
    only.open("x.c", activate=False)
    assert only.active == "x.c"  # a lone tab is always active


def test_close_returns_most_recently_used_remaining() -> None:
    tabs = opened("a.c", "b.c", "c.c")  # MRU: c, b, a
    tabs.activate("a.c")  # MRU: a, c, b
    assert tabs.close("a.c") == "c.c"
    assert tabs.order == ["b.c", "c.c"]
    assert tabs.close("c.c") == "b.c"
    assert tabs.close("b.c") is None
    assert tabs.active is None and tabs.order == []


def test_closing_a_background_tab_keeps_active() -> None:
    tabs = opened("a.c", "b.c", "c.c")
    assert tabs.close("a.c") == "c.c"
    assert tabs.active == "c.c"


def test_close_clears_flags_and_unknown_close_is_a_no_op() -> None:
    tabs = opened("a.c", "b.c")
    tabs.set_dirty("a.c", True)
    tabs.close("a.c")
    assert tabs.is_dirty("a.c") is False
    assert tabs.close("never-opened.c") == "b.c"
    tabs.open("a.c")  # reopened tab starts clean
    assert tabs.is_dirty("a.c") is False


def test_dirty_flag_and_save_prompt() -> None:
    tabs = TabController()
    tabs.open("main.c")
    tabs.open("sort_ref.c", read_only=True)
    assert tabs.needs_save_prompt("main.c") is False
    tabs.set_dirty("main.c", True)
    assert tabs.is_dirty("main.c") and tabs.needs_save_prompt("main.c")
    tabs.set_dirty("sort_ref.c", True)
    assert tabs.needs_save_prompt("sort_ref.c") is False  # read-only: nothing to save
    tabs.set_dirty("main.c", False)
    assert tabs.needs_save_prompt("main.c") is False
    assert tabs.needs_save_prompt("unknown.c") is False


def test_unknown_paths_raise_for_changes_and_answer_false_for_queries() -> None:
    tabs = opened("a.c")
    for action in (
        lambda: tabs.activate("zz.c"),
        lambda: tabs.set_dirty("zz.c", True),
        lambda: tabs.move("zz.c", 0),
    ):
        with pytest.raises(ValidationError) as exc:
            action()
        assert exc.value.info.code == "UNKNOWN_TAB"
        assert "zz.c" in exc.value.info.safe_message
    assert tabs.is_dirty("zz.c") is False
    assert tabs.is_read_only("zz.c") is False


def test_ctrl_tab_walk_and_commit() -> None:
    tabs = opened("a.c", "b.c", "c.c")  # MRU: c, b, a
    assert tabs.mru_next() == "b.c"
    assert tabs.active == "c.c"  # not committed yet
    assert tabs.mru_next() == "a.c"
    assert tabs.mru_next() == "c.c"  # wraps around
    assert tabs.mru_next() == "b.c"
    tabs.commit_mru()
    assert tabs.active == "b.c"
    assert tabs.order == ["a.c", "b.c", "c.c"]
    assert tabs.mru_next() == "c.c"  # MRU is now b, c, a


def test_ctrl_tab_commit_on_last_step_reorders_mru() -> None:
    tabs = opened("a.c", "b.c", "c.c")  # MRU: c, b, a
    tabs.mru_next()
    tabs.mru_next()  # landed on a.c
    tabs.commit_mru()
    assert tabs.active == "a.c"
    assert tabs.mru_next() == "c.c"  # MRU: a, c, b


def test_mru_prev_walks_the_other_way() -> None:
    tabs = opened("a.c", "b.c", "c.c")  # MRU: c, b, a
    assert tabs.mru_prev() == "a.c"
    assert tabs.mru_prev() == "b.c"
    tabs.commit_mru()
    assert tabs.active == "b.c"


def test_activate_resets_a_walk() -> None:
    tabs = opened("a.c", "b.c", "c.c")
    tabs.mru_next()
    tabs.mru_next()
    tabs.activate("c.c")
    tabs.commit_mru()  # nothing pending, must not jump anywhere
    assert tabs.active == "c.c"
    assert tabs.mru_next() == "b.c"  # a fresh walk starts again from the active tab


def test_walk_with_one_tab_returns_it() -> None:
    tabs = opened("only.c")
    assert tabs.mru_next() == "only.c"
    assert tabs.mru_prev() == "only.c"
    tabs.commit_mru()
    assert tabs.active == "only.c"


def test_closing_during_a_walk_cancels_it() -> None:
    tabs = opened("a.c", "b.c", "c.c")
    tabs.mru_next()
    tabs.close("b.c")
    tabs.commit_mru()
    assert tabs.active == "c.c"


def test_move_reorders_visual_order_only() -> None:
    tabs = opened("a.c", "b.c", "c.c", "d.c")  # MRU: d, c, b, a
    tabs.move("d.c", 0)
    assert tabs.order == ["d.c", "a.c", "b.c", "c.c"]
    tabs.move("d.c", 99)  # clamped
    assert tabs.order == ["a.c", "b.c", "c.c", "d.c"]
    tabs.move("a.c", -5)  # clamped
    assert tabs.order == ["a.c", "b.c", "c.c", "d.c"]
    tabs.move("b.c", 2)
    assert tabs.order == ["a.c", "c.c", "b.c", "d.c"]
    assert tabs.active == "d.c"
    assert tabs.mru_next() == "c.c"  # MRU untouched by moves


def test_overflow_lists_tabs_that_do_not_fit() -> None:
    tabs = opened("a", "b", "c", "d", "e")
    tabs.activate("a")
    assert tabs.overflow(5) == []
    assert tabs.overflow(9) == []
    assert tabs.overflow(3) == ["d", "e"]
    assert tabs.overflow(1) == ["b", "c", "d", "e"]


def test_overflow_keeps_the_active_tab_visible() -> None:
    tabs = opened("a", "b", "c", "d", "e")  # active: e
    hidden = tabs.overflow(3)  # e swaps into the last visible slot, displacing c
    assert "e" not in hidden
    assert hidden == ["d", "c"]
    assert tabs.order == ["a", "b", "c", "d", "e"]  # the real order is untouched
    tabs.activate("d")
    assert tabs.overflow(3) == ["c", "e"]


def test_overflow_with_no_visible_slots_lists_everything() -> None:
    tabs = opened("a", "b")
    assert tabs.overflow(0) == ["a", "b"]
    assert tabs.overflow(-4) == ["a", "b"]


def test_accessible_names() -> None:
    tabs = TabController()
    tabs.open("/proj/src/main.c")
    tabs.open("C:\\proj\\refs\\sort_ref.c", read_only=True)
    tabs.open("notes.md")
    assert tabs.accessible_name("notes.md") == "notes.md"
    tabs.set_dirty("/proj/src/main.c", True)
    assert tabs.accessible_name("/proj/src/main.c") == "main.c, unsaved changes"
    assert tabs.accessible_name("C:\\proj\\refs\\sort_ref.c") == "sort_ref.c, read-only reference"
    tabs.set_dirty("C:\\proj\\refs\\sort_ref.c", True)
    assert tabs.accessible_name("C:\\proj\\refs\\sort_ref.c") == "sort_ref.c, read-only reference, unsaved changes"
