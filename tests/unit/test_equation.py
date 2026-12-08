"""P2-21 structured equation editor model."""
from __future__ import annotations

import pytest

from domain.equation import GLYPHS, GREEK, OPERATORS, STRUCTURES, EquationEditor


def typed(seq: str, ed: EquationEditor | None = None) -> EquationEditor:
    ed = ed or EquationEditor()
    for ch in seq:
        ed.key("Space" if ch == " " else "", ch)
    return ed


def test_plain_characters():
    assert typed("x+1").latex() == "x+1"


def test_superscript_then_tab_out():
    ed = typed("x^2")
    ed.key("Tab")
    typed("+1", ed)
    assert ed.latex() == "x^{2}+1"


def test_slash_takes_previous_char_as_numerator():
    ed = typed("1/2")
    assert ed.latex() == "\\frac{1}{2}"


def test_fraction_from_empty_and_tab_between_slots():
    ed = EquationEditor()
    ed.key("", "/")
    typed("a", ed)
    ed.key("Tab")
    typed("b", ed)
    ed.key("Tab")
    typed("c", ed)
    assert ed.latex() == "\\frac{a}{b}c"


def test_sum_with_limits():
    ed = EquationEditor()
    ed.insert_structure("\\sum")
    typed("i=1", ed)
    ed.key("Tab")
    typed("n", ed)
    assert ed.latex() == "\\sum_{i=1}^{n}"


def test_command_needs_space_or_non_letter_to_finish():
    ed = typed("\\alpha x")
    assert ed.latex() == "\\alpha x"  # space ends the command, x follows
    ed2 = typed("\\alphax")
    assert ed2.pending_command == "alphax"  # TeX rule: letters continue the name
    ed3 = typed("\\pi+1")
    assert ed3.latex() == "\\pi+1"


def test_command_backspace_edits_name_then_cancels():
    ed = typed("\\ab")
    ed.key("Backspace")
    assert ed.pending_command == "a"
    ed.key("Backspace")
    ed.key("Backspace")
    assert ed.pending_command is None
    assert ed.latex() == ""


def test_sqrt_command_opens_structure():
    ed = typed("\\sqrt x")
    assert ed.latex() == "\\sqrt{x}"


def test_brackets_and_close_paren_exits():
    ed = typed("(a+b)^2")
    assert ed.latex() == "\\left(a+b\\right)^{2}"


def test_backspace_removes_empty_structure_in_one_press():
    ed = EquationEditor()
    ed.key("", "/")
    ed.key("Backspace")
    assert ed.latex() == ""


def test_cursor_and_placeholder_rendering():
    ed = EquationEditor()
    ed.insert_structure("frac")
    shown = ed.latex(show_cursor=True, placeholder="□")
    assert "▮" in shown and "□" in shown
    assert ed.latex() == "\\frac{}{}"


def test_home_end_and_left_right_navigation():
    ed = typed("ab")
    ed.key("Home")
    typed("c", ed)
    ed.key("End")
    typed("d", ed)
    ed.key("Left")
    typed("e", ed)
    assert ed.latex() == "cabed"


def test_unknown_key_without_text_is_not_consumed():
    assert EquationEditor().key("F5", "") is False


def test_clear_resets():
    ed = typed("x^2")
    ed.clear()
    assert ed.latex() == "" and ed.pending_command is None


@pytest.mark.parametrize("cmd", GREEK + OPERATORS)
def test_every_palette_symbol_has_a_glyph_and_round_trips(cmd):
    assert cmd in GLYPHS
    ed = EquationEditor()
    ed.insert_char(cmd)
    assert ed.latex() == cmd


@pytest.mark.parametrize("kind", STRUCTURES)
def test_every_structure_inserts(kind):
    ed = EquationEditor()
    ed.insert_structure(kind)
    assert ed.latex(placeholder="\\square")
