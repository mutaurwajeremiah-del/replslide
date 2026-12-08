"""Pace-Along rehearsal typing (P2-12). Qt-free.

Finds where the lecturer is in the attached Reference (the same reference files the
reference completion engine indexes) and returns the next statement, then turns it into
a human-paced typing plan that pauses at comments and block ends. Nothing is generated:
every character comes from a reference file the lecturer attached.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Optional, Sequence

COMMENT_STARTS = ("//", "#", "/*", "*")
BLOCK_END_CHARS = ("}", ":", ";")


def _norm(line: str) -> str:
    return " ".join(line.split())


def _significant(lines: Sequence[str]) -> list[tuple[int, str]]:
    return [(i, _norm(l)) for i, l in enumerate(lines) if _norm(l)]


@dataclass(frozen=True)
class NextStatement:
    text: str  # what to type from the caret
    reference: str  # reference display name
    ref_line: int  # 1-based line in the reference


def _continuation(lines: list[str], start: int) -> int:
    """Index of the last line of the statement that starts at ``start`` (brackets balanced,
    or a trailing backslash)."""
    depth = 0
    in_block = False  # inside /* ... */ across lines
    i = start
    while i < len(lines):
        s = lines[i]
        d, in_block = _bracket_delta(s, in_block)
        depth += d
        if depth <= 0 and not in_block and not s.rstrip().endswith(chr(92)):
            return i
        i += 1
    return len(lines) - 1


def _bracket_delta(line: str, in_block: bool) -> tuple[int, bool]:
    """Net ( [ minus ) ] in code only: string/char literals and comments don't count."""
    delta = 0
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if in_block:
            if line.startswith("*/", i):
                in_block = False
                i += 2
                continue
            i += 1
            continue
        if line.startswith("/*", i):
            in_block = True
            i += 2
            continue
        if line.startswith("//", i) or ch == "#":
            break  # rest of the line is a comment (or a preprocessor line)
        if ch in "\"'":
            quote = ch
            i += 1
            while i < n and line[i] != quote:
                i += 2 if line[i] == chr(92) else 1
            i += 1
            continue
        if ch in "([":
            delta += 1
        elif ch in ")]":
            delta -= 1
        i += 1
    return delta, in_block


def next_statement(
    buffer_text: str,
    caret: int,
    references: Sequence[tuple[str, str]],
) -> Optional[NextStatement]:
    """The rest of the reference statement the lecturer is about to type, or None.

    Alignment: the last up-to-3 non-empty lines before the caret line are matched (by
    whitespace-normalised text) against each reference; the caret line's typed prefix then
    picks the next reference line that starts with it.
    """
    before = buffer_text[:caret]
    line_start = before.rfind("\n") + 1
    typed = before[line_start:]
    prev_lines = before[:line_start].split("\n")
    prev_sig = [t for _i, t in _significant(prev_lines)]
    typed_norm = _norm(typed)
    best: Optional[NextStatement] = None
    for name, ref_text in references:
        ref_lines = ref_text.split("\n")
        sig = _significant(ref_lines)
        start_after = -1
        for k in (3, 2, 1):
            if len(prev_sig) < k:
                continue
            tail = prev_sig[-k:]
            for j in range(len(sig) - k, -1, -1):
                if [t for _i, t in sig[j:j + k]] == tail:
                    start_after = sig[j + k - 1][0]
                    break
            if start_after >= 0:
                break
        if start_after < 0 and prev_sig:
            continue  # this reference doesn't contain what has been typed so far
        for idx, norm in sig:
            if idx <= start_after:
                continue
            if typed_norm and not norm.startswith(typed_norm):
                continue
            if typed_norm and typed[-1:].isspace() and norm != typed_norm and not norm.startswith(typed_norm + " "):
                continue  # "int " ends a word: "integer" is not a match
            end = _continuation(ref_lines, idx)
            raw = "\n".join(ref_lines[idx:end + 1])
            first = ref_lines[idx]
            if typed_norm:
                # Continue exactly after what has been typed (whitespace-insensitive).
                consumed, pos = 0, 0
                stripped = first.lstrip()
                while pos < len(stripped) and consumed < len(typed_norm):
                    if stripped[pos].isspace() and (consumed == 0 or typed_norm[consumed] != " "):
                        pos += 1
                        continue
                    pos += 1
                    consumed += 1
                if typed[-1:].isspace():
                    # The lecturer already typed the space: don't type it again.
                    while pos < len(stripped) and stripped[pos].isspace():
                        pos += 1
                rest = stripped[pos:] + raw[len(first):]
            else:
                indent = typed  # the editor already indented this line
                rest = first[len(indent):] if first.startswith(indent) else first.lstrip()
                rest += raw[len(first):]
            if rest.strip():
                cand = NextStatement(rest, name, idx + 1)
                if best is None:
                    best = cand
            break
        if best is not None:
            break
    return best


@dataclass(frozen=True)
class Keystroke:
    text: str
    delay_ms: int  # wait before typing this


def typing_plan(text: str, *, base_ms: int = 45, seed: int = 7) -> list[Keystroke]:
    """Human pace: steady letters, slightly longer after spaces and punctuation, a pause
    before a comment starts and after a block end, a longer pause at newlines."""
    rng = random.Random(seed)
    plan: list[Keystroke] = []
    prev = ""
    i = 0
    while i < len(text):
        ch = text[i]
        delay = base_ms + rng.randint(-base_ms // 3, base_ms // 3)
        if prev in (" ", ",", "("):
            delay += base_ms // 2
        if prev == "\n":
            delay += base_ms * 4
        if any(text.startswith(c, i) for c in ("//", "#", "/*")) and prev in ("", " ", "\t", "\n"):
            delay += base_ms * 8  # think before explaining
        if prev in BLOCK_END_CHARS and ch in ("\n", " "):
            delay += base_ms * 6  # let the block end sink in
        plan.append(Keystroke(ch, max(10, delay)))
        prev = ch
        i += 1
    return plan
