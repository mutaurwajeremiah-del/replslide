from __future__ import annotations

import re
from typing import Mapping, Optional

from PySide6.QtGui import QColor, QFont, QPalette, QSyntaxHighlighter, QTextCharFormat, QTextDocument

from domain.language_profile import HighlightRules, LanguageProfile


# VS Code "Dark Modern"/"Light Modern" token split: control-flow keywords are purple,
# declaration/storage keywords blue, plain identifiers light blue.
_CONTROL_WORDS = frozenset(
    {
        "if", "else", "elif", "for", "while", "do", "switch", "case", "default", "break",
        "continue", "return", "goto", "try", "except", "finally", "catch", "throw", "raise",
        "with", "yield", "import", "from", "as", "pass", "await", "async", "co_return",
        "co_yield", "co_await", "match",
    }
)
_PY_CONSTANTS = frozenset({"None", "True", "False", "NULL", "nullptr", "true", "false", "self", "this"})
_ESCAPE = re.compile(r"\\(?:[abfnrtv\\'\"0?]|x[0-9A-Fa-f]{1,2}|[0-7]{1,3}|u[0-9A-Fa-f]{4})|%[-+ #0]*\d*(?:\.\d+)?[hlLzjt]*[diouxXeEfFgGcspn%]")
_BRACKET_OPEN = "([{"
_BRACKET_CLOSE = ")]}"
_MAX_HIGHLIGHT_LINE = 20_000  # characters; longer lines are shown uncoloured
_STATE_STRIDE = 4  # low bits: comment/string state (0..3); the rest: bracket depth


_STARTS_CACHE: dict[tuple, Optional["re.Pattern[str]"]] = {}


def _token_starts(rules: HighlightRules) -> Optional["re.Pattern[str]"]:
    """One regex matching every token that can open a comment or string for these rules."""
    key = (rules.line_comment, rules.block_comment, tuple(rules.string_quotes))
    if key not in _STARTS_CACHE:
        tokens = [t for t in (rules.line_comment, rules.block_comment[0] if rules.block_comment else "") if t]
        tokens += [q for q in rules.string_quotes if q]
        tokens.sort(key=len, reverse=True)
        _STARTS_CACHE[key] = re.compile("|".join(re.escape(t) for t in tokens)) if tokens else None
    return _STARTS_CACHE[key]


class RuleHighlighter(QSyntaxHighlighter):
    """Apply a LanguageProfile's lexical rules using theme colour keys."""

    def __init__(
        self,
        document: QTextDocument,
        profile: LanguageProfile,
        colors: Mapping[str, str],
    ) -> None:
        """Bind to a document and compile the profile's lexical patterns once."""
        super().__init__(document)
        self._profile = profile
        self._colors = dict(colors)
        self._reduced = False
        self._patterns: dict[str, re.Pattern[str]] = {}
        self._formats: dict[str, QTextCharFormat] = {}
        self._compile_profile()
        self._build_formats()

    def _compile_profile(self) -> None:
        rules = self._profile.highlight
        self._patterns = {
            "word": re.compile(r"\b[A-Za-z_]\w*\b"),
            "number": re.compile(rules.number_pattern),
        }
        self._patterns["preprocessor"] = (
            re.compile(r"^\s*" + re.escape(rules.preproc_prefix))
            if rules.preproc_prefix
            else re.compile(r"(?!)")
        )

    def _color(self, key: str) -> QColor:
        value = self._colors.get(key, self._colors.get("text"))
        if value:
            color = QColor(value)
            if color.isValid():
                return color
        return QPalette().color(QPalette.ColorRole.Text)

    def _build_formats(self) -> None:
        keys = {
            "comment": "ed-comment",
            "string": "ed-string",
            "number": "ed-number",
            "keyword": "ed-keyword",
            "control": ("ed-control", "ed-keyword"),
            "type": "ed-type",
            "builtin": "ed-function",
            "function": "ed-function",
            "variable": ("ed-variable", "text"),
            "constant": ("ed-keyword",),
            "escape": ("ed-escape", "ed-number"),
            "preprocessor": ("ed-control", "ed-preproc"),
            "bracket0": ("ed-bracket-1", "text"),
            "bracket1": ("ed-bracket-2", "text"),
            "bracket2": ("ed-bracket-3", "text"),
        }
        self._formats = {}
        for name, key in keys.items():
            candidates = key if isinstance(key, tuple) else (key,)
            chosen = next((k for k in candidates if self._colors.get(k)), candidates[-1])
            text_format = QTextCharFormat()
            text_format.setForeground(self._color(chosen))
            self._formats[name] = text_format

    def set_colors(self, colors: Mapping[str, str]) -> None:
        """Replace theme colours and re-highlight without changing document text."""
        self._colors = dict(colors)
        self._build_formats()
        self.rehighlight()

    def set_profile(self, profile: LanguageProfile) -> None:
        """Switch lexical rules and re-highlight the current document."""
        self._profile = profile
        self._compile_profile()
        self.rehighlight()

    def set_reduced(self, reduced: bool) -> None:
        """Limit large-file highlighting to comments and strings."""
        if self._reduced != bool(reduced):
            self._reduced = bool(reduced)
            self.rehighlight()

    @staticmethod
    def _closing_quote(text: str, start: int, delimiter: str) -> Optional[int]:
        position = start + len(delimiter)
        while True:
            found = text.find(delimiter, position)
            if found < 0:
                return None
            slashes = 0
            before = found - 1
            while before >= start and text[before] == "\\":
                slashes += 1
                before -= 1
            if slashes % 2 == 0:
                return found
            position = found + len(delimiter)

    def _special_spans(self, text: str) -> tuple[list[tuple[int, int, str]], int]:
        rules = self._profile.highlight
        spans: list[tuple[int, int, str]] = []
        state = self.previousBlockState()
        position = 0

        if state == 1 and rules.block_comment is not None:
            close = text.find(rules.block_comment[1])
            if close < 0:
                return [(0, len(text), "comment")], 1
            end = close + len(rules.block_comment[1])
            spans.append((0, end, "comment"))
            position = end
        elif state in {2, 3} and rules.triple_quote_strings:
            delimiter = '"""' if state == 2 else "'''"
            close = self._closing_quote(text, 0, delimiter)
            if close is None:
                return [(0, len(text), "string")], state
            end = close + len(delimiter)
            spans.append((0, end, "string"))
            position = end

        next_state = 0
        starts = _token_starts(rules)
        while position < len(text):
            # Jump to the next place a comment or string could begin instead of testing every
            # character: the per-character loop took ~8 s to colour a 4 MB file.
            hit = starts.search(text, position) if starts is not None else None
            if hit is None:
                break
            position = hit.start()
            if rules.line_comment and text.startswith(rules.line_comment, position):
                spans.append((position, len(text), "comment"))
                break

            if rules.block_comment is not None and text.startswith(rules.block_comment[0], position):
                close = text.find(rules.block_comment[1], position + len(rules.block_comment[0]))
                if close < 0:
                    spans.append((position, len(text), "comment"))
                    next_state = 1
                    break
                end = close + len(rules.block_comment[1])
                spans.append((position, end, "comment"))
                position = end
                continue

            quote = next((item for item in rules.string_quotes if text.startswith(item, position)), None)
            if quote is None:
                position += 1
                continue
            if rules.triple_quote_strings and len(quote) == 1 and text.startswith(quote * 3, position):
                delimiter = quote * 3
                close = self._closing_quote(text, position, delimiter)
                if close is None:
                    spans.append((position, len(text), "string"))
                    next_state = 2 if quote == '"' else 3
                    break
                end = close + len(delimiter)
                spans.append((position, end, "string"))
                position = end
                continue

            close = self._closing_quote(text, position, quote)
            end = len(text) if close is None else close + len(quote)
            spans.append((position, end, "string"))
            position = end

        return spans, next_state

    def previousBlockState(self) -> int:  # type: ignore[override]
        """Lexical state only (comment/triple-string), as _special_spans expects."""
        raw = super().previousBlockState()
        return raw if raw < 0 else raw % _STATE_STRIDE

    def highlightBlock(self, text: str) -> None:
        """Highlight one block (VS Code token colours) carrying comment state and bracket depth."""
        length = len(text)
        raw_prev = super().previousBlockState()
        if length > _MAX_HIGHLIGHT_LINE:
            # A minified or generated line (tens of KB on one line): colouring it token by
            # token froze the window for seconds (HPB-017). Leave it plain, like VS Code does,
            # and carry the previous line's state so the lines after it are coloured right.
            self.setCurrentBlockState(raw_prev)
            return
        occupied = [False] * length
        depth = 0 if raw_prev < 0 else raw_prev // _STATE_STRIDE

        prefix_match = self._patterns["preprocessor"].search(text)
        if prefix_match is not None:
            # "#include <stdio.h>": directive purple, header/operand like a string.
            start = prefix_match.start()
            directive = re.match(r"\s*#\s*\w+", text)
            d_end = directive.end() if directive else start + 1
            self.setFormat(start, d_end - start, self._formats["preprocessor"])
            rest = text[d_end:]
            header = re.search(r"<[^>]*>", rest)
            if header is not None:
                self.setFormat(d_end + header.start(), header.end() - header.start(), self._formats["string"])
            for index in range(start, d_end):
                occupied[index] = True
            if header is not None:
                for index in range(d_end + header.start(), d_end + header.end()):
                    occupied[index] = True

        spans, next_state = self._special_spans(text)
        for start, end, kind in spans:
            start = max(0, min(start, length))
            end = max(start, min(end, length))
            if end > start:
                self.setFormat(start, end - start, self._formats[kind])
                for index in range(start, end):
                    occupied[index] = True
                if kind == "string" and not self._reduced:
                    for esc in _ESCAPE.finditer(text, start, end):
                        self.setFormat(esc.start(), esc.end() - esc.start(), self._formats["escape"])

        if self._reduced:
            self.setCurrentBlockState(next_state)
            return

        # Bracket-pair colourisation (gold / orchid / blue, like VS Code).
        for index, ch in enumerate(text):
            if occupied[index]:
                continue
            if ch in _BRACKET_OPEN:
                self.setFormat(index, 1, self._formats[f"bracket{depth % 3}"])
                depth += 1
                occupied[index] = True
            elif ch in _BRACKET_CLOSE:
                depth = max(0, depth - 1)
                self.setFormat(index, 1, self._formats[f"bracket{depth % 3}"])
                occupied[index] = True
        self.setCurrentBlockState(next_state + _STATE_STRIDE * min(depth, 4096))

        rules: HighlightRules = self._profile.highlight
        for match in self._patterns["number"].finditer(text):
            start, end = match.span()
            if not any(occupied[start:end]):
                self.setFormat(start, end - start, self._formats["number"])
                for index in range(start, end):
                    occupied[index] = True

        previous_word = ""
        for match in self._patterns["word"].finditer(text):
            start, end = match.span()
            if any(occupied[start:end]):
                continue
            word = match.group(0)
            remainder = text[end:]
            if word in _CONTROL_WORDS and word in rules.keywords:
                kind = "control"
            elif word in _PY_CONSTANTS and (word in rules.keywords or word in {"self", "this", "NULL", "nullptr"}):
                kind = "keyword" if word not in {"self"} else "variable"
            elif word in rules.keywords:
                kind = "keyword"
            elif word in rules.types:
                kind = "keyword" if rules.preproc_prefix else "type"
            elif previous_word in {"class", "struct", "enum", "union", "typedef"}:
                kind = "type"
            elif re.match(r"\s*\(", remainder):
                kind = "function"
            elif word in rules.builtins:
                kind = "function"
            elif word[:1].isupper() and not word.isupper():
                kind = "type"
            elif word.isupper() and len(word) > 1:
                kind = "constant"
            else:
                kind = "variable"
            previous_word = word
            self.setFormat(start, end - start, self._formats[kind])
