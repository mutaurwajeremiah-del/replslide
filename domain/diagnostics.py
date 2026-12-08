from __future__ import annotations

# NOTE: Diagnostics preserve user dismiss/intentional marks across re-analysis using line-agnostic stable keys.
import ast
import re
from dataclasses import replace
from typing import Collection, Optional, Sequence

from contracts.enums import DiagnosticCategory, Severity
from contracts.view_states import ProblemItem, ProblemsViewState

_DIGITS_RE = re.compile(r"\d+")
_MARKER_COMMENT_RE = re.compile(r"(?:#|//|/\*).*?\b(" + "TO" + "DO|" + "FIX" + "ME" + r")\b", re.IGNORECASE)
_C_EMPTY_FN_RE = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\([^;{}]*\)\s*\{\s*\}"
)


def _stable_key(item: ProblemItem) -> tuple[str, str, str]:
    """Compute a line-number-independent key for persisting dismiss and intentional marks."""
    norm_msg = _DIGITS_RE.sub("#", item.message.strip())
    return (item.file, item.category.value, norm_msg)


class DiagnosticStore:
    """In-memory store managing multi-source ProblemItems and persistent user marks."""

    def __init__(self) -> None:
        """Initialise an empty diagnostic store."""
        self._sources: dict[str, list[ProblemItem]] = {}
        self._marks: dict[tuple[str, str, str], tuple[bool, bool]] = {}

    def set_source(self, source: str, items: Sequence[ProblemItem]) -> None:
        """Replace diagnostics for source and re-apply saved dismissed/intentional marks."""
        updated: list[ProblemItem] = []
        for item in items:
            key = _stable_key(item)
            if item.dismissed or item.intentional:
                self._marks[key] = (item.dismissed, item.intentional)
            if key in self._marks:
                dismissed, intentional = self._marks[key]
                if item.category not in (
                    DiagnosticCategory.DIFFERS_FROM_REFERENCE,
                    DiagnosticCategory.POSSIBLY_OMITTED,
                ):
                    intentional = False
                item = replace(item, dismissed=dismissed, intentional=intentional)
            updated.append(item)
        self._sources[source] = updated

    def clear_source(self, source: str) -> None:
        """Remove all diagnostics associated with source."""
        self._sources.pop(source, None)

    def _find_by_id(self, item_id: str) -> Optional[ProblemItem]:
        """Locate a ProblemItem by its ID across all registered sources."""
        for source_items in self._sources.values():
            for item in source_items:
                if item.id == item_id:
                    return item
        return None

    def _apply_mark_to_key(
        self, target_key: tuple[str, str, str], dismissed: bool, intentional: bool
    ) -> None:
        """Update all stored items matching target_key with new mark flags."""
        for source, source_items in list(self._sources.items()):
            self._sources[source] = [
                replace(it, dismissed=dismissed, intentional=intentional)
                if _stable_key(it) == target_key
                else it
                for it in source_items
            ]

    def dismiss(self, item_id: str) -> bool:
        """Mark item_id as dismissed; return True if found."""
        item = self._find_by_id(item_id)
        if item is None:
            return False
        key = _stable_key(item)
        prev_int = self._marks.get(key, (False, item.intentional))[1]
        self._marks[key] = (True, prev_int)
        self._apply_mark_to_key(key, True, prev_int)
        return True

    def mark_intentional(self, item_id: str) -> bool:
        """Mark a reference-comparison item as intentional; return False for other categories."""
        item = self._find_by_id(item_id)
        if item is None:
            return False
        if item.category not in (
            DiagnosticCategory.DIFFERS_FROM_REFERENCE,
            DiagnosticCategory.POSSIBLY_OMITTED,
        ):
            return False
        key = _stable_key(item)
        prev_dis = self._marks.get(key, (item.dismissed, False))[0]
        self._marks[key] = (prev_dis, True)
        self._apply_mark_to_key(key, prev_dis, True)
        return True

    def restore(self, item_id: str) -> bool:
        """Clear dismissed and intentional marks for item_id; return True if found."""
        item = self._find_by_id(item_id)
        if item is None:
            return False
        key = _stable_key(item)
        self._marks.pop(key, None)
        self._apply_mark_to_key(key, False, False)
        return True

    def items(
        self,
        *,
        categories: Optional[Collection[DiagnosticCategory]] = None,
        include_dismissed: bool = False,
    ) -> list[ProblemItem]:
        """Return diagnostics filtered by category and mark status, sorted by (file, line, col)."""
        cat_set = set(categories) if categories is not None else None
        result: list[ProblemItem] = []
        for source_items in self._sources.values():
            for item in source_items:
                if cat_set is not None and item.category not in cat_set:
                    continue
                if not include_dismissed and (item.dismissed or item.intentional):
                    continue
                result.append(item)
        result.sort(key=lambda it: (it.file, it.line, it.col, it.id))
        return result

    def counts(self) -> dict[DiagnosticCategory, int]:
        """Return counts of active (non-dismissed, non-intentional) items by category."""
        tallies: dict[DiagnosticCategory, int] = {
            cat: 0 for cat in DiagnosticCategory
        }
        for item in self.items(include_dismissed=False):
            tallies[item.category] = tallies.get(item.category, 0) + 1
        return tallies

    def view_state(self) -> ProblemsViewState:
        """Construct an immutable ProblemsViewState snapshot with active counts and marked items."""
        all_sorted = self.items(include_dismissed=True)
        return ProblemsViewState(
            items=tuple(all_sorted),
            counts_by_category=self.counts(),
        )

    def export_marks(self) -> list[dict[str, object]]:
        """Serialise dismissed and intentional marks to a list of plain dictionaries."""
        out: list[dict[str, object]] = []
        for (file, cat_val, msg_key), (dismissed, intentional) in sorted(
            self._marks.items()
        ):
            if dismissed or intentional:
                out.append(
                    {
                        "file": file,
                        "category": cat_val,
                        "message_key": msg_key,
                        "dismissed": dismissed,
                        "intentional": intentional,
                    }
                )
        return out

    def import_marks(self, marks: Sequence[dict[str, object]]) -> None:
        """Load serialised marks and apply them to any currently stored diagnostics."""
        for entry in marks:
            file = str(entry.get("file", ""))
            cat_val = str(entry.get("category", ""))
            msg_key = str(entry.get("message_key", ""))
            dismissed = bool(entry.get("dismissed", False))
            intentional = bool(entry.get("intentional", False))
            if cat_val not in (
                DiagnosticCategory.DIFFERS_FROM_REFERENCE.value,
                DiagnosticCategory.POSSIBLY_OMITTED.value,
            ):
                intentional = False
            key = (file, cat_val, msg_key)
            if dismissed or intentional:
                self._marks[key] = (dismissed, intentional)
                self._apply_mark_to_key(key, dismissed, intentional)


def _scan_lexical_balance(
    text: str, is_python: bool
) -> tuple[bool, Optional[tuple[int, str]]]:
    """Check for unterminated strings/comments or unbalanced brackets at EOF."""
    openers = {"(": ")", "[": "]", "{": "}"}
    closers = {")": "(", "]": "[", "}": "{"}
    stack: list[tuple[str, int]] = []
    in_string: Optional[str] = None
    in_block_comment = False
    in_line_comment = False
    line = 1
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]
        if ch == "\n":
            line += 1
            in_line_comment = False
            i += 1
            continue

        if in_line_comment:
            i += 1
            continue

        if in_block_comment:
            if text.startswith("*/", i):
                in_block_comment = False
                i += 2
            else:
                i += 1
            continue

        if in_string is not None:
            if ch == "\\":
                if i + 1 < n and text[i + 1] == "\n":
                    line += 1
                i += 2
                continue
            if text.startswith(in_string, i):
                i += len(in_string)
                in_string = None
            else:
                i += 1
            continue

        if is_python and ch == "#":
            in_line_comment = True
            i += 1
            continue

        if not is_python and text.startswith("//", i):
            in_line_comment = True
            i += 2
            continue

        if not is_python and text.startswith("/*", i):
            in_block_comment = True
            i += 2
            continue

        if is_python and (text.startswith('"""', i) or text.startswith("'''", i)):
            in_string = text[i : i + 3]
            i += 3
            continue

        if ch in ('"', "'"):
            in_string = ch
            i += 1
            continue

        if ch in openers:
            stack.append((ch, line))
        elif ch in closers:
            if not stack or stack[-1][0] != closers[ch]:
                return (False, (line, ch))
            stack.pop()
        i += 1

    if in_string is not None or in_block_comment:
        return (True, None)
    if stack:
        top_ch, top_line = stack[-1]
        return (False, (top_line, top_ch))
    return (False, None)


def find_incomplete(
    text: str, language: str, *, file: str = ""
) -> list[ProblemItem]:
    """Identify incomplete-code heuristics with cautious INCOMPLETE / WARNING items."""
    lang = language.strip().lower()
    is_python = lang == "python"
    lines = text.splitlines()
    eof_line = max(1, len(lines))
    items: list[ProblemItem] = []
    seq = 0

    def next_id() -> str:
        nonlocal seq
        seq += 1
        return f"inc:{file}:{seq}"

    for idx, line_text in enumerate(lines, start=1):
        m = _MARKER_COMMENT_RE.search(line_text)
        if m:
            items.append(
                ProblemItem(
                    id=next_id(),
                    category=DiagnosticCategory.INCOMPLETE,
                    message=f"Possibly incomplete: {m.group(1).upper()} note left in comment.",
                    why="A work-in-progress marker comment indicates unfinished logic.",
                    file=file,
                    line=idx,
                    col=m.start() + 1,
                    severity=Severity.WARNING,
                )
            )

    unterminated, unbalanced = _scan_lexical_balance(text, is_python=is_python)
    if unterminated:
        items.append(
            ProblemItem(
                id=next_id(),
                category=DiagnosticCategory.INCOMPLETE,
                message="Possibly incomplete: unterminated string or comment at end of file.",
                why="A string literal or block comment was opened but not closed before EOF.",
                file=file,
                line=eof_line,
                col=1,
                severity=Severity.WARNING,
            )
        )
    if unbalanced is not None:
        ub_line, ub_ch = unbalanced
        items.append(
            ProblemItem(
                id=next_id(),
                category=DiagnosticCategory.INCOMPLETE,
                message=f"Possibly incomplete: unbalanced bracket '{ub_ch}' at end of file.",
                why="An opening or closing bracket does not have a matching partner.",
                file=file,
                line=ub_line,
                col=1,
                severity=Severity.WARNING,
            )
        )

    if is_python:
        try:
            tree = ast.parse(text, filename=file or "<string>")
        except SyntaxError:
            tree = None

        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    body = list(node.body)
                    if (
                        len(body) == 1
                        and isinstance(body[0], ast.Pass)
                    ) or (
                        len(body) == 1
                        and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and body[0].value.value is Ellipsis
                    ):
                        items.append(
                            ProblemItem(
                                id=next_id(),
                                category=DiagnosticCategory.INCOMPLETE,
                                message=f"Possibly incomplete: '{node.name}' contains only a placeholder body.",
                                why="The definition body contains only a placeholder statement.",
                                file=file,
                                line=node.lineno,
                                col=node.col_offset + 1,
                                severity=Severity.WARNING,
                            )
                        )
    else:
        for m in _C_EMPTY_FN_RE.finditer(text):
            fn_name = m.group(1)
            if fn_name in ("if", "for", "while", "switch"):
                continue
            line_no = text.count("\n", 0, m.start()) + 1
            items.append(
                ProblemItem(
                    id=next_id(),
                    category=DiagnosticCategory.INCOMPLETE,
                    message=f"Possibly incomplete: function '{fn_name}' has an empty body.",
                    why="The function braces contain no statements.",
                    file=file,
                    line=line_no,
                    col=1,
                    severity=Severity.WARNING,
                )
            )

    return items


def python_syntax_errors(text: str, file: str = "") -> list[ProblemItem]:
    """Parse Python source with ast.parse and return a COMPILER_ERROR item on SyntaxError."""
    try:
        ast.parse(text, filename=file or "<string>")
        return []
    except SyntaxError as exc:
        line = exc.lineno or 1
        col = exc.offset or 1
        details = exc.msg or "invalid syntax"
        return [
            ProblemItem(
                id=f"py_syntax:{file}:{line}:{col}",
                category=DiagnosticCategory.COMPILER_ERROR,
                message=f"Python could not parse this file: {details}",
                why="Python's parser encountered a syntax error at this location.",
                file=file,
                line=line,
                col=col,
                severity=Severity.ERROR,
            )
        ]
