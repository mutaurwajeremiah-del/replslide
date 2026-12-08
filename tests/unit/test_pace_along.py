"""P2-12: Pace-Along finds the next reference statement and plans human-paced typing."""
from __future__ import annotations

from application.pace_along import next_statement, typing_plan

REF_C = (
    "#include <stdio.h>\n\nint main(void) {\n    int a[] = {5, 2, 9};\n"
    "    // print every value\n    for (int i = 0; i < 3; i++) {\n"
    "        printf(\"%d\\n\",\n               a[i]);\n    }\n    return 0;\n}\n"
)
REF_PY = "def area(r):\n    return 3.14159 * r * r\n\nprint(area(2))\n"


def _at_end(text: str):
    return next_statement(text, len(text), [("ref.c", REF_C), ("ref.py", REF_PY)])


def test_start_of_file_and_after_lines() -> None:
    assert _at_end("").text == "#include <stdio.h>"
    nxt = _at_end("#include <stdio.h>\n\nint main(void) {\n    ")
    assert nxt.text == "int a[] = {5, 2, 9};" and nxt.reference == "ref.c" and nxt.ref_line == 4


def test_continues_a_partly_typed_line_whitespace_insensitive() -> None:
    nxt = _at_end("int main(void) {\n    int a[] = {5, 2, 9};\n    // print every value\n    for (int  i")
    assert nxt.text == " = 0; i < 3; i++) {"


def test_multiline_statement_with_open_bracket() -> None:
    nxt = _at_end("    for (int i = 0; i < 3; i++) {\n        ")
    assert nxt.text == 'printf("%d\\n",\n               a[i]);'


def test_python_reference_and_unknown_position() -> None:
    nxt = _at_end("def area(r):\n    ")
    assert nxt.reference == "ref.py" and nxt.text == "return 3.14159 * r * r"
    assert _at_end("totally different code\n") is None
    assert next_statement("x", 1, []) is None


def test_typing_plan_pauses_at_comments_and_block_ends() -> None:
    plan = typing_plan("x;\n// note", base_ms=40, seed=1)
    assert "".join(k.text for k in plan) == "x;\n// note"
    by_char = [k.delay_ms for k in plan]
    letters = by_char[0]
    assert by_char[2] > letters * 3  # newline right after ';' (block end)
    assert by_char[3] > letters * 6  # '//' comment start after a newline
    assert all(d >= 10 for d in by_char)
    assert typing_plan("abc", seed=3) == typing_plan("abc", seed=3)  # deterministic
