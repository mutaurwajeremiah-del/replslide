"""Markdown editing operations for the Notes ribbon group (spec 2.5).

Qt-free and pure: each function takes the document text and a selection (start, end offsets)
and returns ``Edit(text, start, end)``. Every operation writes plain Markdown that survives a
save and reopen unchanged, so the preview always matches the file. Nothing here can represent
font family, colour or real font size, because Markdown can't.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

HEADING_LEVELS = (0, 1, 2, 3)  # 0 = Normal text
_HEADING_RE = re.compile(r"^(#{1,6})\s+")
_LIST_RE = re.compile(r"^(\s*)(?:[-*+]\s+\[[ xX]\]\s+|[-*+]\s+|\d+[.)]\s+|>\s?)")


@dataclass(frozen=True)
class Edit:
    text: str
    start: int
    end: int


def _line_span(text: str, start: int, end: int) -> tuple[int, int]:
    """Offsets of the first character of the first selected line and the end of the last one."""
    ls = text.rfind("\n", 0, start) + 1
    if end > start and end > 0 and text[end - 1 : end] == "\n":
        end -= 1  # a selection that ends at a line break doesn't include the next line
    le = text.find("\n", end)
    return ls, (len(text) if le < 0 else le)


def _replace_lines(text: str, start: int, end: int, fn) -> Edit:
    ls, le = _line_span(text, start, end)
    lines = text[ls:le].split("\n")
    new_lines = fn(lines)
    block = "\n".join(new_lines)
    return Edit(text[:ls] + block + text[le:], ls, ls + len(block))


def set_heading(text: str, start: int, end: int, level: int) -> Edit:
    """Make the selected lines Normal (0) or an H1-H3 heading."""
    level = max(0, min(3, int(level)))

    def fn(lines: list[str]) -> list[str]:
        out = []
        for line in lines:
            body = _HEADING_RE.sub("", line)
            out.append(("#" * level + " " + body) if level else body)
        return out

    return _replace_lines(text, start, end, fn)


def heading_level_at(text: str, pos: int) -> int:
    ls, le = _line_span(text, pos, pos)
    m = _HEADING_RE.match(text[ls:le])
    return min(3, len(m.group(1))) if m else 0


def toggle_inline(text: str, start: int, end: int, marker: str, placeholder: str = "text") -> Edit:
    """Wrap or unwrap the selection with ``marker`` (** bold, * italic, ~~ strike, ` code)."""
    n = len(marker)
    sel = text[start:end]
    if sel.startswith(marker) and sel.endswith(marker) and len(sel) >= 2 * n:
        inner = sel[n:-n]
        return Edit(text[:start] + inner + text[end:], start, start + len(inner))
    if text[max(0, start - n) : start] == marker and text[end : end + n] == marker:
        return Edit(text[: start - n] + sel + text[end + n :], start - n, end - n)
    if not sel:
        sel = placeholder
    new = marker + sel + marker
    return Edit(text[:start] + new + text[end:], start + n, start + n + len(sel))


def _strip_list(line: str) -> tuple[str, str]:
    m = _LIST_RE.match(line)
    if not m:
        indent = re.match(r"^\s*", line).group(0)
        return indent, line[len(indent) :]
    return m.group(1), line[m.end() :]


_KIND_RE = {
    "bullet": re.compile(r"^\s*[-*+]\s+(?!\[[ xX]\])"),
    "number": re.compile(r"^\s*\d+[.)]\s+"),
    "check": re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s+"),
    "quote": re.compile(r"^\s*>\s?"),
}


def _prefix_lines(text: str, start: int, end: int, kind: str) -> Edit:
    """Apply a list/quote prefix to every non-blank selected line, or remove it if all have it."""

    def make(i: int) -> str:
        return {"bullet": "- ", "number": f"{i + 1}. ", "check": "- [ ] ", "quote": "> "}[kind]

    def fn(lines: list[str]) -> list[str]:
        filled = [ln for ln in lines if ln.strip()]
        already = bool(filled) and all(_KIND_RE[kind].match(ln) for ln in filled)
        out = []
        n = 0
        for ln in lines:
            if not ln.strip():
                out.append(ln)
                continue
            indent, body = _strip_list(ln)
            out.append(indent + body if already else indent + make(n) + body)
            n += 1
        return out

    return _replace_lines(text, start, end, fn)


def bullet_list(text: str, start: int, end: int) -> Edit:
    return _prefix_lines(text, start, end, "bullet")


def numbered_list(text: str, start: int, end: int) -> Edit:
    return _prefix_lines(text, start, end, "number")


def checklist(text: str, start: int, end: int) -> Edit:
    return _prefix_lines(text, start, end, "check")


def quote(text: str, start: int, end: int) -> Edit:
    return _prefix_lines(text, start, end, "quote")


def code_block(text: str, start: int, end: int, language: str = "") -> Edit:
    """Fence the selected lines (or insert an empty fence at the caret)."""
    ls, le = _line_span(text, start, end)
    body = text[ls:le] if end > start else ""
    before = "" if start == 0 or text[start - 1] == "\n" else "\n"
    after = "" if text[start : start + 1] in ("", "\n") else "\n"
    fence = f"```{language}\n{body}\n```"
    if end > start:
        new = text[:ls] + fence + text[le:]
        return Edit(new, ls + len(f"```{language}\n"), ls + len(f"```{language}\n") + len(body))
    new = text[:start] + before + fence + after + text[start:]
    caret = start + len(before) + len(f"```{language}\n")
    return Edit(new, caret, caret)


def insert_link(text: str, start: int, end: int, url: str = "https://") -> Edit:
    label = text[start:end] or "link text"
    new = f"[{label}]({url})"
    url_at = start + len(label) + 3
    return Edit(text[:start] + new + text[end:], url_at, url_at + len(url))


def insert_table(text: str, start: int, end: int, cols: int = 3, rows: int = 2) -> Edit:
    cols = max(1, int(cols))
    header = "| " + " | ".join(f"Column {i + 1}" for i in range(cols)) + " |"
    rule = "| " + " | ".join("---" for _ in range(cols)) + " |"
    body = "\n".join("| " + " | ".join(" " for _ in range(cols)) + " |" for _ in range(max(1, rows)))
    table = f"{header}\n{rule}\n{body}"
    before = "" if start == 0 or text[start - 1] == "\n" else "\n"
    after = "" if text[end : end + 1] in ("", "\n") else "\n"
    new = text[:start] + before + table + "\n" + after + text[end:]
    sel = start + len(before) + 2
    return Edit(new, sel, sel + len("Column 1"))
