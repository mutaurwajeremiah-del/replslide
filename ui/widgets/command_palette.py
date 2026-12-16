"""VS Code-style Command Palette & Quick Open dialog (Slice I, spec 2.13)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from contracts.commands import COMMAND_TABLE
from contracts.view_states import SlideSummary
from ui.widgets.shared_chrome import clamp_dialog_to_screen


@dataclass(frozen=True)
class PaletteEntry:
    kind: str  # "command" | "file" | "slide"
    label: str
    detail: str
    payload: object
    enabled: bool = True


class CommandPaletteDialog(QDialog):
    """Unified floating palette: '>' commands, bare/<path>:N Quick Open files, '#' slides."""

    command_chosen = Signal(str)
    file_chosen = Signal(str, int)  # (path, 1-based line or 0)
    slide_chosen = Signal(int)  # 1-based slide index

    def __init__(
        self,
        *,
        files_provider: Callable[[], Sequence[str]] = lambda: (),
        slides_provider: Callable[[], Sequence[SlideSummary]] = lambda: (),
        enablement_provider: Callable[[str], tuple[bool, str]] = lambda _cid: (True, ""),
        shortcuts_provider: Callable[[], dict[str, str]] = lambda: {},
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Command Palette")
        self.setObjectName("commandPalette")
        self.setAccessibleName("Command Palette")
        self._files_provider = files_provider
        self._slides_provider = slides_provider
        self._enablement_provider = enablement_provider
        self._shortcuts_provider = shortcuts_provider

        self.setMinimumSize(560, 380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        hdr = QLabel("Type > for commands, a file path (with :line), or # for slides", self)
        hdr.setObjectName("captionLabel")
        lay.addWidget(hdr)

        self.ed_query = QLineEdit(self)
        self.ed_query.setPlaceholderText("> Type a command, file:line, or #slide…")
        self.ed_query.setAccessibleName("Command palette search")
        self.ed_query.textChanged.connect(self._refresh)
        self.ed_query.returnPressed.connect(self._activate_current)
        self.ed_query.installEventFilter(self)
        lay.addWidget(self.ed_query)

        self.list_results = QListWidget(self)
        self.list_results.setAccessibleName("Palette results")
        self.list_results.itemActivated.connect(lambda _it: self._activate_current())
        self.list_results.itemClicked.connect(lambda _it: self._activate_current())
        lay.addWidget(self.list_results, 1)

        clamp_dialog_to_screen(self)

    def open_mode(self, initial_text: str = ">") -> None:
        self.ed_query.setText(initial_text)
        self._refresh(initial_text)
        clamp_dialog_to_screen(self)
        self.show()
        self.raise_()
        self.activateWindow()
        self.ed_query.setFocus()
        self.ed_query.setCursorPosition(len(initial_text))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.ed_query and isinstance(event, QKeyEvent) and event.type() == QKeyEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Down:
                row = self.list_results.currentRow()
                if row + 1 < self.list_results.count():
                    self.list_results.setCurrentRow(row + 1)
                return True
            if event.key() == Qt.Key.Key_Up:
                row = self.list_results.currentRow()
                if row > 0:
                    self.list_results.setCurrentRow(row - 1)
                return True
            if event.key() == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)

    @staticmethod
    def _fuzzy_score(query: str, text: str) -> int:
        """Simple ordered-subsequence match score (higher is better; -1 no match)."""
        q = query.strip().lower()
        if not q:
            return 0
        t = text.lower()
        if q in t:
            return 100 + (0 if t.startswith(q) else -t.index(q))
        pos = 0
        for ch in q:
            idx = t.find(ch, pos)
            if idx < 0:
                return -1
            pos = idx + 1
        return 10

    def _build_entries(self, raw: str) -> list[PaletteEntry]:
        q = raw.lstrip()
        if q.startswith("#"):
            needle = q[1:].strip()
            entries: list[tuple[int, PaletteEntry]] = []
            for s in self._slides_provider():
                text = f"#{s.index} {s.title or f'Slide {s.index}'}"
                sc = self._fuzzy_score(needle, text)
                if sc >= 0:
                    entries.append((sc, PaletteEntry("slide", text, "Hidden" if s.hidden else "Slide", s.index)))
            entries.sort(key=lambda pair: -pair[0])
            return [e for _, e in entries[:40]]

        if q.startswith(">"):
            needle = q[1:].strip()
            shortcuts = self._shortcuts_provider()
            scored: list[tuple[int, PaletteEntry]] = []
            for spec in COMMAND_TABLE:
                enabled, reason = self._enablement_provider(spec.id)
                sc_str = shortcuts.get(spec.id, spec.shortcut or "")
                hay = f"{spec.label} {spec.id} {spec.scope}"
                sc = self._fuzzy_score(needle, hay)
                if sc >= 0:
                    label = f"{spec.label}    [{sc_str}]" if sc_str else spec.label
                    scored.append(
                        (
                            sc + (20 if enabled else 0),
                            PaletteEntry("command", label, "" if enabled else reason, spec.id, enabled=enabled),
                        )
                    )
            scored.sort(key=lambda pair: -pair[0])
            return [e for _, e in scored[:50]]

        # File Quick Open mode (supports path:line)
        file_part, _, line_part = q.partition(":")
        target_line = int(line_part) if line_part.strip().isdigit() else 0
        scored_files: list[tuple[int, PaletteEntry]] = []
        for path in self._files_provider():
            sc = self._fuzzy_score(file_part.strip(), path)
            if sc >= 0:
                scored_files.append(
                    (
                        sc,
                        PaletteEntry(
                            "file",
                            path if not target_line else f"{path}:{target_line}",
                            f"Line {target_line}" if target_line else "File",
                            (path, target_line),
                        ),
                    )
                )
        scored_files.sort(key=lambda pair: -pair[0])
        return [e for _, e in scored_files[:50]]

    def _refresh(self, text: str) -> None:
        self.list_results.clear()
        for entry in self._build_entries(text):
            lbl = entry.label if not entry.detail else f"{entry.label}  —  {entry.detail}"
            it = QListWidgetItem(lbl)
            it.setData(Qt.ItemDataRole.UserRole, entry)
            if not entry.enabled:
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.list_results.addItem(it)
        if self.list_results.count():
            self.list_results.setCurrentRow(0)

    def _activate_current(self) -> None:
        it = self.list_results.currentItem()
        if it is None:
            return
        entry = it.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, PaletteEntry) or not entry.enabled:
            return
        self.accept()
        if entry.kind == "command":
            self.command_chosen.emit(str(entry.payload))
        elif entry.kind == "file":
            path, line = entry.payload
            self.file_chosen.emit(str(path), int(line))
        elif entry.kind == "slide":
            self.slide_chosen.emit(int(entry.payload))
