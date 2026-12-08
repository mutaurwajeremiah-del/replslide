"""@viz Visualizer grammar and timeline (P2-11). Pure.

Programs print lines that start with ``@viz``; each becomes one animation frame.

Grammar (one statement per line, case-sensitive keywords)::

    viz-line  := "@viz" SP statement
    statement := array | pointer | stack
    array     := "array" SP list [SP option]*          # replace the array
               | "array" SP option+                    # highlight on the current array
    option    := "swap=" INT "," INT                   # swap two cells (applied to the values)
               | "cmp=" INT "," INT                    # compare two cells (highlight only)
               | "mark=" INT ("," INT)*                # mark cells, e.g. sorted
               | "set=" INT ":" NUMBER                 # assign one cell
               | 'label="' TEXT '"'                    # caption for this frame
    pointer   := "pointer" (SP NAME "=" INT)+          # named indices into the array (NAME=-1 hides)
    stack     := "stack" SP list                       # replace the stack (bottom first)
               | "stack push" SP NUMBER | "stack pop"
    list      := "[" [NUMBER ("," NUMBER)*] "]"

Examples::

    @viz array [5,2,9,1]
    @viz array cmp=0,1
    @viz array swap=0,1 label="5 > 2, swap"
    @viz pointer i=0 j=3
    @viz stack push 7

A malformed line is reported (``VizError``) and skipped; it never stops the program.
"""
from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass, field, replace
from typing import Optional, Sequence, Union

PREFIX = "@viz"
Number = Union[int, float]

_LIST_RE = re.compile(r"^\[\s*([^\]]*)\]")
_OPT_RE = re.compile(r'(swap|cmp|mark|set)=([^\s]+)|label="([^"]*)"')
_PTR_RE = re.compile(r"([A-Za-z_]\w*)=(-?\d+)")


class VizError(ValueError):
    pass


def _num(tok: str) -> Number:
    tok = tok.strip()
    try:
        value: Number = int(tok)
    except ValueError:
        try:
            value = float(tok)
        except ValueError as exc:
            raise VizError(f"'{tok[:40]}' is not a number") from exc
    # The strip draws with floats: nan/inf and ints beyond float range would crash or garble it.
    if isinstance(value, float) and not math.isfinite(value):
        raise VizError(f"'{tok[:40]}' is not a finite number")
    if isinstance(value, int) and abs(value) > sys.float_info.max:
        raise VizError(f"'{tok[:40]}…' is too large to draw")
    return value


def _list(text: str) -> tuple[list[Number], str]:
    m = _LIST_RE.match(text.strip())
    if not m:
        raise VizError("expected a list like [5,2,9]")
    body = m.group(1).strip()
    values = [_num(t) for t in body.split(",")] if body else []
    return values, text.strip()[m.end():]


@dataclass(frozen=True)
class VizFrame:
    array: tuple[Number, ...] = ()
    swap: tuple[int, ...] = ()
    cmp: tuple[int, ...] = ()
    mark: tuple[int, ...] = ()
    pointers: tuple[tuple[str, int], ...] = ()
    stack: tuple[Number, ...] = ()
    label: str = ""
    source: str = ""


def is_viz_line(line: str) -> bool:
    s = line.lstrip()
    return s == PREFIX or s.startswith(PREFIX + " ")


def apply_line(prev: VizFrame, line: str) -> VizFrame:
    """Return the next frame after ``line`` (raises VizError on bad syntax)."""
    s = line.strip()
    if not is_viz_line(s):
        raise VizError("not an @viz line")
    rest = s[len(PREFIX):].strip()
    kind, _, args = rest.partition(" ")
    base = replace(prev, swap=(), cmp=(), mark=(), label="", source=s)
    if kind == "array":
        arr = list(prev.array)
        args = args.strip()
        if not args:
            raise VizError("array needs a list like [5,2,9] or an option like cmp=0,1")
        if args.startswith("["):
            arr, args = _list(args)
        consumed = _OPT_RE.sub("", args).strip()
        if consumed:
            raise VizError(f"unexpected '{consumed}'")
        swap: tuple[int, ...] = ()
        cmp: tuple[int, ...] = ()
        mark: tuple[int, ...] = ()
        label = ""
        for m in _OPT_RE.finditer(args):
            if m.group(3) is not None:
                label = m.group(3)
                continue
            key, val = m.group(1), m.group(2)
            if key == "set":
                idx, _, v = val.partition(":")
                i = _index(idx, arr)
                arr[i] = _num(v)
                mark = mark + (i,)
                continue
            idxs = tuple(_index(t, arr) for t in val.split(","))
            if key == "swap":
                if len(idxs) != 2:
                    raise VizError("swap needs two indices: swap=i,j")
                a, b = idxs
                arr[a], arr[b] = arr[b], arr[a]
                swap = idxs
            elif key == "cmp":
                cmp = idxs
            else:
                mark = mark + idxs
        return replace(base, array=tuple(arr), swap=swap, cmp=cmp, mark=mark, label=label)
    if kind == "pointer":
        pairs = _PTR_RE.findall(args)
        if not pairs or _PTR_RE.sub("", args).strip():
            raise VizError("pointer needs NAME=INDEX pairs, e.g. pointer i=0 j=3")
        ptrs = dict(prev.pointers)
        for name, idx in pairs:
            if int(idx) < 0:
                ptrs.pop(name, None)
            else:
                ptrs[name] = int(idx)
        return replace(base, pointers=tuple(sorted(ptrs.items())))
    if kind == "stack":
        args = args.strip()
        if args.startswith("["):
            values, extra = _list(args)
            if extra.strip():
                raise VizError(f"unexpected '{extra.strip()}'")
            return replace(base, stack=tuple(values))
        op, _, val = args.partition(" ")
        if op == "push" and val.strip():
            return replace(base, stack=prev.stack + (_num(val),))
        if op == "pop" and not val.strip():
            if not prev.stack:
                raise VizError("pop from an empty stack")
            return replace(base, stack=prev.stack[:-1])
        raise VizError("stack needs [..], 'push N' or 'pop'")
    raise VizError(f"unknown @viz statement '{kind}' (use array, pointer or stack)")


def _index(tok: str, arr: Sequence[Number]) -> int:
    try:
        i = int(tok)
    except ValueError as exc:
        raise VizError(f"'{tok}' is not an index") from exc
    if not 0 <= i < len(arr):
        raise VizError(f"index {i} is outside the array (size {len(arr)})")
    return i


@dataclass
class VizTimeline:
    """Frames built from @viz lines as they stream in."""

    frames: list[VizFrame] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    max_frames: int = 5000

    def feed(self, line: str) -> Optional[VizFrame]:
        prev = self.frames[-1] if self.frames else VizFrame()
        try:
            frame = apply_line(prev, line)
        except VizError as exc:
            if len(self.errors) < 100:
                self.errors.append(f"{line.strip()}: {exc}")
            return None
        if len(self.frames) >= self.max_frames:
            return None
        self.frames.append(frame)
        return frame

    def clear(self) -> None:
        self.frames.clear()
        self.errors.clear()
