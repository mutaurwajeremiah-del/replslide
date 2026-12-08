from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtGui import QColor, QTextCharFormat, QTextDocument

from domain.language_profile import C_PROFILE, PYTHON_PROFILE
from ui.widgets.highlighter import RuleHighlighter


COLORS = {
    "ed-comment": "#124578",
    "ed-keyword": "#224466",
    "ed-string": "#346789",
    "ed-number": "#456789",
    "ed-function": "#56789A",
    "ed-type": "#6789AB",
    "ed-preproc": "#789ABC",
    "text": "#112233",
}


def _format_at(document: QTextDocument, line: int, column: int):
    block = document.findBlockByNumber(line)
    for item in block.layout().formats():
        if item.start <= column < item.start + item.length:
            return QTextCharFormat(item.format)
    return None


def test_c_highlights_keywords_comments_multiline_and_escaped_strings(app) -> None:
    document = QTextDocument()
    highlighter = RuleHighlighter(document, C_PROFILE, COLORS)
    document.setPlainText('int main() {\n  /* comment\n     continued */\n  printf("a\\\"b");\n  return 42;\n}')
    highlighter.rehighlight()
    app.processEvents()
    # VS Code colours C's built-in types like keywords (blue).
    assert _format_at(document, 0, 0).foreground().color() == QColor(COLORS["ed-keyword"])
    assert _format_at(document, 1, 5).foreground().color() == QColor(COLORS["ed-comment"])
    assert _format_at(document, 2, 5).foreground().color() == QColor(COLORS["ed-comment"])  # block comment carries over
    string_line = document.findBlockByNumber(3).text()
    quote_pos = string_line.index('"')
    assert _format_at(document, 3, quote_pos).foreground().color() == QColor(COLORS["ed-string"])
    assert _format_at(document, 4, 2).foreground().color() == QColor(COLORS["ed-keyword"])


def test_python_triple_string_spans_blocks_and_reduced_mode(app) -> None:
    document = QTextDocument()
    highlighter = RuleHighlighter(document, PYTHON_PROFILE, COLORS)
    document.setPlainText('def run():\n    text = """first\nsecond\nthird"""\n    return 2')
    highlighter.rehighlight()
    app.processEvents()
    assert _format_at(document, 0, 0).foreground().color() == QColor(COLORS["ed-keyword"])
    assert _format_at(document, 1, 12).foreground().color() == QColor(COLORS["ed-string"])
    assert _format_at(document, 2, 0).foreground().color() == QColor(COLORS["ed-string"])
    highlighter.set_reduced(True)
    app.processEvents()
    assert _format_at(document, 0, 0) is None
    assert _format_at(document, 2, 0).foreground().color() == QColor(COLORS["ed-string"])


def test_preprocessor_and_colour_change_rehighlight_without_text_edit(app) -> None:
    document = QTextDocument()
    highlighter = RuleHighlighter(document, C_PROFILE, COLORS)
    document.setPlainText("#include <stdio.h>")
    text = document.toPlainText()
    highlighter.rehighlight()
    fmt = _format_at(document, 0, 0)
    assert fmt.foreground().color() == QColor(COLORS["ed-preproc"])
    highlighter.set_colors({**COLORS, "ed-preproc": "orange"})
    assert document.toPlainText() == text


def test_highlighter_source_has_no_hex_colour_literals() -> None:
    source = Path("ui/widgets/highlighter.py").read_text(encoding="utf-8")
    assert re.search(r"#[0-9a-fA-F]{6}", source) is None
