from __future__ import annotations

# NOTE: All editing rules operate purely on strings and LanguageProfile without Qt dependencies.
import re
from typing import Optional, Sequence

from domain.language_profile import LanguageProfile

_PYTHON_DEDENT_RE = re.compile(r"^(?:return|pass|break|continue|raise)\b")
_CLOSER_CHARS = frozenset({")", "]", "}", '"', "'"})


def leading_whitespace(line: str) -> str:
    """Return the leading spaces and tabs of line."""
    stripped_len = len(line.lstrip(" \t"))
    return line[: len(line) - stripped_len]


def _indent_unit(profile: LanguageProfile) -> str:
    """Return a single indentation level string for profile."""
    if not profile.indent_with_spaces:
        return "\t"
    return " " * max(1, profile.indent_width)


def _dedent_one_level(indent: str, profile: LanguageProfile) -> str:
    """Remove at most one indentation level from indent, never going below empty."""
    if not indent:
        return ""
    if not profile.indent_with_spaces:
        return indent[:-1] if indent.endswith("\t") else indent[1:]
    width = max(1, profile.indent_width)
    remove = min(len(indent), width)
    return indent[: len(indent) - remove]


def auto_indent(
    profile: LanguageProfile, line_before_cursor: str, line_after_cursor: str = ""
) -> str:
    """Compute indentation whitespace for a newly inserted line after pressing Enter."""
    _ = line_after_cursor
    base = leading_whitespace(line_before_cursor)
    unit = _indent_unit(profile)
    if profile.block_opener(line_before_cursor):
        return base + unit

    if profile.id == "python":
        code = line_before_cursor.strip()
        if _PYTHON_DEDENT_RE.match(code):
            return _dedent_one_level(base, profile)

    return base


def split_brace_indent(
    profile: LanguageProfile, line_before_cursor: str, line_after_cursor: str
) -> Optional[tuple[str, str]]:
    """Return (inner_indent, closing_indent) when splitting '{|}' on Enter, else None."""
    if "{" not in profile.bracket_pairs:
        return None
    if not line_before_cursor.rstrip(" \t").endswith("{"):
        return None
    if not line_after_cursor.lstrip(" \t").startswith("}"):
        return None
    closing_indent = leading_whitespace(line_before_cursor)
    inner_indent = closing_indent + _indent_unit(profile)
    return (inner_indent, closing_indent)


def indent_lines(
    lines: Sequence[str], profile: LanguageProfile, *, dedent: bool = False
) -> list[str]:
    """Indent or dedent a sequence of lines by one profile indentation level."""
    unit = _indent_unit(profile)
    width = max(1, profile.indent_width)
    result: list[str] = []
    for line in lines:
        if not dedent:
            if line == "" and len(lines) > 1:
                result.append("")
            else:
                result.append(unit + line)
        else:
            if line.startswith("\t"):
                result.append(line[1:])
            else:
                spaces = 0
                while spaces < width and spaces < len(line) and line[spaces] == " ":
                    spaces += 1
                result.append(line[spaces:])
    return result


def tab_insertion(profile: LanguageProfile, col: int) -> str:
    """Return spaces to the next tab stop (or a literal tab when spaces are disabled)."""
    if not profile.indent_with_spaces:
        return "\t"
    width = max(1, profile.indent_width)
    safe_col = max(0, col)
    spaces_needed = width - (safe_col % width)
    return " " * spaces_needed


def should_auto_close(
    profile: LanguageProfile, char: str, prev_char: str, next_char: str
) -> Optional[str]:
    """Return the closing character to auto-insert after typing char, or None."""
    if char not in profile.auto_close_pairs:
        return None
    closer = profile.auto_close_pairs[char]

    if char in profile.bracket_pairs:
        if next_char and (next_char.isalnum() or next_char == "_"):
            return None
        return closer

    if prev_char and (prev_char.isalnum() or prev_char in ("_", "\\", char)):
        return None
    allowed_next = set(profile.bracket_pairs.values()) | {",", ";", ":"}
    if next_char == "" or next_char.isspace() or next_char in allowed_next:
        return closer
    return None


def should_overtype(char: str, next_char: str) -> bool:
    """Return True when typing a closing bracket or quote that already follows the caret."""
    return bool(char) and char == next_char and char in _CLOSER_CHARS


def _collect_code_brackets(
    text: str, start: int, end: int, profile: LanguageProfile
) -> list[tuple[int, str]]:
    """Lex text[start:end] skipping comments and strings to extract bracket positions."""
    rules = profile.highlight
    openers = set(profile.bracket_pairs.keys())
    closers = set(profile.bracket_pairs.values())
    all_brackets = openers | closers

    brackets: list[tuple[int, str]] = []
    i = start
    in_string: Optional[str] = None
    in_block_comment = False
    in_line_comment = False

    while i < end:
        ch = text[i]

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue

        if in_block_comment:
            assert rules.block_comment is not None
            close_tok = rules.block_comment[1]
            if text.startswith(close_tok, i):
                in_block_comment = False
                i += len(close_tok)
            else:
                i += 1
            continue

        if in_string is not None:
            if ch == "\\":
                i += 2
                continue
            if text.startswith(in_string, i):
                i += len(in_string)
                in_string = None
            else:
                i += 1
            continue

        if rules.line_comment and text.startswith(rules.line_comment, i):
            in_line_comment = True
            i += len(rules.line_comment)
            continue

        if rules.block_comment is not None:
            open_tok = rules.block_comment[0]
            if text.startswith(open_tok, i):
                in_block_comment = True
                i += len(open_tok)
                continue

        if rules.triple_quote_strings:
            if text.startswith('"""', i):
                in_string = '"""'
                i += 3
                continue
            if text.startswith("'''", i):
                in_string = "'''"
                i += 3
                continue

        if ch in rules.string_quotes:
            in_string = ch
            i += 1
            continue

        if ch in all_brackets:
            brackets.append((i, ch))
        i += 1

    return brackets


def find_matching_bracket(
    text: str, index: int, profile: LanguageProfile, *, max_scan: int = 50_000
) -> Optional[int]:
    """Return the index of the matching bracket for the bracket at index (or index-1)."""
    if not text or max_scan <= 0:
        return None

    open_to_close = dict(profile.bracket_pairs)
    close_to_open = {v: k for k, v in open_to_close.items()}
    all_brackets = set(open_to_close) | set(close_to_open)

    candidate_indices: list[int] = []
    if 0 <= index < len(text) and text[index] in all_brackets:
        candidate_indices.append(index)
    if 0 <= index - 1 < len(text) and text[index - 1] in all_brackets:
        candidate_indices.append(index - 1)
    if not candidate_indices:
        return None

    scan_end = min(len(text), max(candidate_indices) + max_scan + 1)
    code_brackets = _collect_code_brackets(text, 0, scan_end, profile)
    pos_to_list_idx = {pos: idx for idx, (pos, _) in enumerate(code_brackets)}

    target_list_idx: Optional[int] = None
    for cand in candidate_indices:
        if cand in pos_to_list_idx:
            target_list_idx = pos_to_list_idx[cand]
            break

    if target_list_idx is None:
        return None

    target_pos, target_ch = code_brackets[target_list_idx]

    if target_ch in open_to_close:
        stack = [target_ch]
        for pos, ch in code_brackets[target_list_idx + 1 :]:
            if pos - target_pos > max_scan:
                return None
            if ch in open_to_close:
                stack.append(ch)
            elif ch in close_to_open:
                if stack[-1] != close_to_open[ch]:
                    return None
                stack.pop()
                if not stack:
                    return pos
        return None

    stack = [target_ch]
    for pos, ch in reversed(code_brackets[:target_list_idx]):
        if target_pos - pos > max_scan:
            return None
        if ch in close_to_open:
            stack.append(ch)
        elif ch in open_to_close:
            if open_to_close[ch] != stack[-1]:
                return None
            stack.pop()
            if not stack:
                return pos
    return None


def toggle_comment(lines: Sequence[str], profile: LanguageProfile) -> list[str]:
    """Toggle line comments across lines, preserving blank lines and relative indentation."""
    non_blank = [line for line in lines if line.strip() != ""]
    if not non_blank:
        return list(lines)

    token = profile.comment_token
    all_commented = all(
        line[len(leading_whitespace(line)) :].startswith(token) for line in non_blank
    )

    result: list[str] = []
    if all_commented:
        for line in lines:
            if line.strip() == "":
                result.append(line)
                continue
            ws = leading_whitespace(line)
            rest = line[len(ws) + len(token) :]
            if rest.startswith(" "):
                rest = rest[1:]
            result.append(ws + rest)
        return result

    min_indent = min(len(leading_whitespace(line)) for line in non_blank)
    for line in lines:
        if line.strip() == "":
            result.append(line)
        else:
            result.append(f"{line[:min_indent]}{token} {line[min_indent:]}")
    return result
