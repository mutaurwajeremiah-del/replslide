"""Expected Big O of the code file in front, read from the code when it is saved.

A status-bar button shows "O(n²) time · O(1) extra space" for the active Python or C file;
its tooltip says why, and clicking it opens the Complexity Studio to measure the real
curve. Saving a file whose estimate changed also shows a short toast. Estimates are only
recomputed when the active file changes or is saved, never on each keystroke.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QStatusBar, QToolButton

from contracts.view_states import EditorViewState
from domain.complexity_estimate import Estimate, estimate_file
from ui import chrome

if TYPE_CHECKING:  # pragma: no cover
    from ui.main_window import MainWindow


class ComplexityHints:
    def __init__(self, window: "MainWindow", status_bar: QStatusBar, *, notify: Callable[[str], None]) -> None:
        self._w = window
        self._notify = notify
        self._cache: dict[str, Estimate] = {}
        self._key: Optional[tuple[str, bool, int]] = None
        self.button = QToolButton(status_bar)
        self.button.setObjectName("complexityHint")
        self.button.setAccessibleName("Expected complexity of this file")
        chrome.decorate(self.button, "trending-up", size=14)
        # decorate() sees no text yet, so it makes the button icon-only and renames it
        # "iconButton"; the "O(n²) time · O(1) space" text set later was never drawn.
        self.button.setObjectName("complexityHint")
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.clicked.connect(lambda: window.execute_command("tools.complexity_studio"))
        self.button.hide()

    # -- lookups ---------------------------------------------------------------

    def _source(self, path: str) -> Optional[str]:
        try:
            # buffer_text() returns "" for a file with no open buffer; estimating
            # that empty text labelled unopened .py files O(1). Fall back to disk.
            text = self._w.controller.buffer_text(path)
            if text:
                return text
        except Exception:
            pass
        root = self._w.controller.projects.root
        if root is None:
            return None
        try:
            return (Path(root) / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def estimate_for(self, path: str, *, refresh: bool = False) -> Optional[Estimate]:
        """Estimate for a project file (open or not); cached until the file is saved again."""
        if not refresh and path in self._cache:
            return self._cache[path]
        text = self._source(path)
        est = estimate_file(path, text) if text is not None else None
        if est is None:
            self._cache.pop(path, None)
        else:
            self._cache[path] = est
        return est

    def cached(self, path: Optional[str]) -> Optional[Estimate]:
        return self._cache.get(path) if path else None

    # -- editor events -----------------------------------------------------------

    def on_editor_state(self, state: EditorViewState) -> None:
        path = state.active_path
        if not path:
            self._key = None
            self.button.hide()
            return
        dirty = any(f.dirty for f in state.open_files if f.path == path)
        key = (path, dirty, state.buffer_epoch)
        if key == self._key:
            return
        saved_now = self._key is not None and self._key[0] == path and self._key[1] and not dirty
        self._key = key
        if dirty and path in self._cache:
            self._show(path, self._cache[path], stale=True)  # keep the last saved estimate up
            return
        before = self._cache.get(path)
        est = self.estimate_for(path, refresh=not dirty)
        if est is None:
            self.button.hide()
            return
        self._show(path, est, stale=dirty)
        if saved_now and (before is None or (before.time, before.space) != (est.time, est.space)):
            self._notify(f"{Path(path).name}: expected {est.summary}")

    def _show(self, path: str, est: Estimate, *, stale: bool) -> None:
        if est.unknown:
            self.button.setText("?" + (" *" if stale else ""))
        else:
            self.button.setText(f"{est.time.label} · {est.space.label} space" + (" *" if stale else ""))
        why = "\n".join(f"• {r}" for r in est.reasons)
        note = "\n(* from the last save; save to update)" if stale else ""
        self.button.setToolTip(
            f"Expected for {Path(path).name}, read from the code: {est.summary}\n{why}{note}\n"
            "Click to measure the real curve in the Complexity Studio."
        )
        self.button.setAccessibleDescription(f"{Path(path).name}: {est.summary}")
        self.button.show()
