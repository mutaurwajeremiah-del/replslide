"""Notes ribbon Markdown operations (spec 2.5): plain Markdown that round-trips."""
from __future__ import annotations

from application import notes_markdown as md


def test_inline_markers_wrap_and_unwrap() -> None:
    for marker in ("**", "*", "~~", "`"):
        e = md.toggle_inline("a word b", 2, 6, marker)
        assert e.text == f"a {marker}word{marker} b"
        assert e.text[e.start : e.end] == "word"
        back = md.toggle_inline(e.text, e.start, e.end, marker)
        assert back.text == "a word b"
        # Selecting the markers too also unwraps.
        whole = md.toggle_inline(e.text, 2, 2 + len(marker) * 2 + 4, marker)
        assert whole.text == "a word b"


def test_inline_with_no_selection_inserts_a_placeholder_and_selects_it() -> None:
    e = md.toggle_inline("ab", 1, 1, "**")
    assert e.text == "a**text**b" and e.text[e.start : e.end] == "text"


def test_headings_set_change_and_clear() -> None:
    t = "Title\nbody"
    h2 = md.set_heading(t, 0, 0, 2)
    assert h2.text == "## Title\nbody"
    assert md.heading_level_at(h2.text, 3) == 2
    h1 = md.set_heading(h2.text, 3, 3, 1)
    assert h1.text == "# Title\nbody"
    assert md.set_heading(h1.text, 0, 0, 0).text == t
    assert md.heading_level_at(t, 7) == 0


def test_lists_toggle_and_switch_kind() -> None:
    t = "one\n\ntwo"
    b = md.bullet_list(t, 0, len(t))
    assert b.text == "- one\n\n- two"
    assert md.bullet_list(b.text, 0, len(b.text)).text == t
    n = md.numbered_list(b.text, 0, len(b.text))
    assert n.text == "1. one\n\n2. two"
    c = md.checklist(n.text, 0, len(n.text))
    assert c.text == "- [ ] one\n\n- [ ] two"
    assert md.checklist(c.text, 0, len(c.text)).text == t
    q = md.quote("x", 0, 1)
    assert q.text == "> x" and md.quote(q.text, 0, 3).text == "x"


def test_selection_ending_at_line_break_does_not_take_the_next_line() -> None:
    t = "a\nb"
    assert md.bullet_list(t, 0, 2).text == "- a\nb"


def test_code_block_link_and_table() -> None:
    e = md.code_block("x = 1", 0, 5)
    assert e.text == "```\nx = 1\n```" and e.text[e.start : e.end] == "x = 1"
    empty = md.code_block("ab", 2, 2)
    assert empty.text == "ab\n```\n\n```"
    link = md.insert_link("see docs", 4, 8)
    assert link.text == "see [docs](https://)" and link.text[link.start : link.end] == "https://"
    tab = md.insert_table("", 0, 0, cols=2, rows=1)
    lines = tab.text.strip().split("\n")
    assert lines[0] == "| Column 1 | Column 2 |" and lines[1] == "| --- | --- |" and len(lines) == 3
