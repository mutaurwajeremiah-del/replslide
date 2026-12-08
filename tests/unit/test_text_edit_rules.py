from __future__ import annotations

from dataclasses import replace

from domain.language_profile import C_PROFILE, PYTHON_PROFILE
from domain.text_edit_rules import (
    auto_indent,
    find_matching_bracket,
    indent_lines,
    leading_whitespace,
    should_auto_close,
    should_overtype,
    split_brace_indent,
    tab_insertion,
    toggle_comment,
)


def test_auto_indent_python_and_c() -> None:
    """auto_indent increases indent after block openers and dedents Python control exits."""
    assert leading_whitespace("    int x = 1;") == "    "
    assert auto_indent(C_PROFILE, "    if (x > 0) {") == "        "
    assert auto_indent(C_PROFILE, "    int x = 1;") == "    "

    assert auto_indent(PYTHON_PROFILE, "    def helper(x):") == "        "
    assert auto_indent(PYTHON_PROFILE, "        x += 1") == "        "
    assert auto_indent(PYTHON_PROFILE, "        return x") == "    "
    assert auto_indent(PYTHON_PROFILE, "    pass") == ""
    assert auto_indent(PYTHON_PROFILE, "break") == ""


def test_split_brace_indent() -> None:
    """split_brace_indent detects C {| } split and returns inner and closing indents."""
    assert split_brace_indent(C_PROFILE, "    if (ok) {", "}") == ("        ", "    ")
    assert split_brace_indent(C_PROFILE, "    if (ok) {  ", "  } ") == (
        "        ",
        "    ",
    )
    assert split_brace_indent(C_PROFILE, "    if (ok)", "}") is None
    assert split_brace_indent(C_PROFILE, "    if (ok) {", "return 0;") is None


def test_auto_close_and_overtype_matrix() -> None:
    """should_auto_close and should_overtype respect context characters."""
    assert should_auto_close(C_PROFILE, "(", "f", "") == ")"
    assert should_auto_close(C_PROFILE, "(", "f", ")") == ")"
    assert should_auto_close(C_PROFILE, "(", "f", "x") is None
    assert should_auto_close(C_PROFILE, "[", "a", ";") == "]"

    assert should_auto_close(C_PROFILE, '"', "(", ")") == '"'
    assert should_auto_close(C_PROFILE, '"', " ", "") == '"'
    assert should_auto_close(C_PROFILE, '"', "a", "") is None
    assert should_auto_close(C_PROFILE, '"', "\\", "") is None
    assert should_auto_close(C_PROFILE, '"', " ", "x") is None
    assert should_auto_close(C_PROFILE, "x", " ", "") is None

    assert should_overtype(")", ")") is True
    assert should_overtype('"', '"') is True
    assert should_overtype(")", "]") is False
    assert should_overtype("a", "a") is False


def test_find_matching_bracket_skips_strings_comments_and_rejects_mismatch() -> None:
    """Bracket matcher ignores brackets in strings/comments, handles nesting, and returns None on mismatch."""
    c_code = 'int f(int a) { char *s = "}"; /* } */ // }\n return (a + (1)); }'
    open_brace = c_code.index("{")
    close_brace = c_code.rindex("}")
    assert find_matching_bracket(c_code, open_brace, C_PROFILE) == close_brace
    assert find_matching_bracket(c_code, close_brace, C_PROFILE) == open_brace
    assert find_matching_bracket(c_code, close_brace + 1, C_PROFILE) == open_brace

    py_code = 'def f():\n    """triple ) quote"""\n    return [1, (2, 3)] # ]\n'
    open_sq = py_code.index("[")
    close_sq = py_code.index("]")
    assert find_matching_bracket(py_code, open_sq, PYTHON_PROFILE) == close_sq
    assert find_matching_bracket(py_code, close_sq, PYTHON_PROFILE) == open_sq

    mismatched = "int a = (1 + [2, 3)];"
    assert find_matching_bracket(mismatched, mismatched.index("("), C_PROFILE) is None
    assert find_matching_bracket(mismatched, mismatched.index(")"), C_PROFILE) is None
    assert find_matching_bracket(c_code, open_brace, C_PROFILE, max_scan=5) is None


def test_toggle_comment_both_directions_mixed_indent_and_blank_lines() -> None:
    """toggle_comment comments at minimum indent, leaves blank lines untouched, and round-trips."""
    original = [
        "    if (x > 0) {",
        "",
        "        printf(\"hi\");",
        "    }",
    ]
    commented = toggle_comment(original, C_PROFILE)
    assert commented == [
        "    // if (x > 0) {",
        "",
        "    //     printf(\"hi\");",
        "    // }",
    ]
    uncommented = toggle_comment(commented, C_PROFILE)
    assert uncommented == original

    partially_commented = [
        "    # first",
        "    second",
    ]
    assert toggle_comment(partially_commented, PYTHON_PROFILE) == [
        "    # # first",
        "    # second",
    ]


def test_tab_stops_and_indent_lines() -> None:
    """tab_insertion advances to the next multiple of indent_width; indent_lines shifts indentation."""
    assert tab_insertion(PYTHON_PROFILE, 0) == "    "
    assert tab_insertion(PYTHON_PROFILE, 1) == "   "
    assert tab_insertion(PYTHON_PROFILE, 2) == "  "
    assert tab_insertion(PYTHON_PROFILE, 3) == " "
    assert tab_insertion(PYTHON_PROFILE, 4) == "    "

    tab_profile = replace(C_PROFILE, indent_with_spaces=False)
    assert tab_insertion(tab_profile, 2) == "\t"

    lines = ["    a = 1", "", "        b = 2"]
    indented = indent_lines(lines, PYTHON_PROFILE)
    assert indented == ["        a = 1", "", "            b = 2"]
    assert indent_lines(indented, PYTHON_PROFILE, dedent=True) == lines
