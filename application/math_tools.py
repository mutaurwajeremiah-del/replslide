"""Maths tool stack status (P3-31): cache, background refresh and readable summaries.

The probe itself lives in infrastructure/execution/math_toolchain.py. This module keeps the
last result in ``<config>/math_tools.json`` so the app shows it the moment it starts, then
refreshes it in the background.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Sequence

from contracts.view_states import MathToolItem, MathToolsViewState
from core.atomicio import atomic_write_text

_log = logging.getLogger(__name__)
CACHE_VERSION = 1


def to_json(state: MathToolsViewState) -> str:
    return json.dumps({
        "version": CACHE_VERSION,
        "checked_at": state.checked_at,
        "items": [{"key": i.key, "label": i.label, "found": i.found, "version": i.version,
                   "path": i.path, "note": i.note, "details": list(i.details)} for i in state.items],
    }, indent=1)


def from_json(text: str) -> MathToolsViewState:
    """Tolerant: anything unreadable gives an empty state (the next probe fills it)."""
    try:
        raw = json.loads(text)
        if not isinstance(raw, dict) or raw.get("version") != CACHE_VERSION:
            return MathToolsViewState()
        items = tuple(
            MathToolItem(str(d["key"]), str(d.get("label", "")), bool(d.get("found")), str(d.get("version", "")),
                         str(d.get("path", "")), str(d.get("note", "")), tuple(str(x) for x in d.get("details", ())))
            for d in raw.get("items", []) if isinstance(d, dict) and "key" in d
        )
        return MathToolsViewState(items=items, checked_at=str(raw.get("checked_at", "")))
    except (ValueError, TypeError, KeyError):
        return MathToolsViewState()


def summary_line(state: MathToolsViewState) -> str:
    """'R 4.6.2 · MiKTeX 25.4 · Anaconda: NumPy, SciPy, matplotlib, pandas, SymPy'."""
    parts = []
    r = state.get("r")
    if r and r.found:
        parts.append(f"R {r.version}")
    tex = state.get("latex")
    if tex and tex.found:
        parts.append(f"{tex.label} {tex.version}".strip())
    py = state.get("pystack")
    if py and py.found:
        libs = ", ".join(d.split()[0] for d in py.details)
        parts.append(f"{py.label}: {libs}")
    return " · ".join(parts)


def report_lines(state: MathToolsViewState) -> list[str]:
    """Plain-text block for the Environment Check dialog."""
    lines = ["=== Maths tools ===", ""]
    if not state.items:
        lines.append("Checking…" if state.probing else "Not checked yet. Click Re-probe Machine.")
        return lines
    names = {"r": "R (statistics)", "latex": "LaTeX", "pystack": "Python maths libs"}
    seen_stack = False
    for i in state.items:
        if i.key == "pystack":
            if seen_stack:
                lines.append(f"  Also checked       : {i.label} {i.version} at {i.path} ({i.note})")
                continue
            seen_stack = True
        title = names.get(i.key, i.key)
        if i.found:
            lines.append(f"{title:<21}: Found ({i.label} {i.version})".rstrip())
            if i.path:
                lines.append(f"  Executable         : {i.path}")
            if i.details:
                lines.append(f"  Packages           : {', '.join(i.details)}")
            if i.note:
                lines.append(f"  Note               : {i.note}")
        else:
            lines.append(f"{title:<21}: {i.note or 'Not found'}")
        lines.append("")
    if state.checked_at:
        lines.append(f"Last checked: {state.checked_at}{'  (checking again…)' if state.probing else ''}")
    return lines


def interpreter_hint(state: MathToolsViewState, run_interpreter: str) -> str:
    """A tip when the interpreter that runs code lacks the maths stack another one has."""
    py = state.get("pystack")
    if not py or not py.found or not run_interpreter:
        return ""
    same = lambda a, b: os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))  # noqa: E731
    if same(run_interpreter, py.path):
        return ""
    others = [i for i in state.items if i.key == "pystack" and same(i.path, run_interpreter)]
    if others and len(others[0].details) >= len(py.details):
        return ""
    return (f"Your code runs with {run_interpreter}, but the full maths stack is in {py.label} at {py.path}. "
            "Choose it in Run → Select Compiler/Interpreter… to use NumPy/SciPy in lectures.")


class MathToolsMonitor:
    """Loads the cache at once, then refreshes in a background thread."""

    def __init__(self, cache_path: Path, probe_factory: Callable[[], object],
                 publish: Callable[[MathToolsViewState], None], gui_dispatch: Callable[[Callable[[], None]], None]) -> None:
        self._cache = cache_path
        self._factory = probe_factory
        self._publish = publish
        self._dispatch = gui_dispatch
        self._thread: Optional[threading.Thread] = None
        try:
            self.state = from_json(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else MathToolsViewState()
        except OSError:
            self.state = MathToolsViewState()

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def refresh_async(self, interpreters: Sequence[str] = (), on_done: Callable[[], None] = lambda: None) -> bool:
        if self.running():
            return False
        self.state = MathToolsViewState(self.state.items, probing=True, checked_at=self.state.checked_at)
        self._publish(self.state)
        paths = list(interpreters)

        def work() -> None:
            try:
                items = tuple(self._factory().probe_all(paths))
                new = MathToolsViewState(items, False, datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M"))
            except Exception:
                _log.warning("maths tool probe failed", exc_info=True)
                new = MathToolsViewState(self.state.items, False, self.state.checked_at)
            try:
                self._cache.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_text(self._cache, to_json(new))
            except OSError:
                _log.info("could not write maths tool cache", exc_info=True)

            def done() -> None:
                self.state = new
                self._publish(new)
                on_done()

            self._dispatch(done)

        self._thread = threading.Thread(target=work, name="pw-math-tools", daemon=True)
        self._thread.start()
        return True

    def join(self, timeout: float = 30.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout)
