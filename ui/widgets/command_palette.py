"""Unified VS Code-style Command Palette & Quick Open dialog (Slice I + v2.x B10).

Unified index of commands ('>'), project files, slides ('#'), and symbols ('@')
with recent-first ranking, fuzzy subsequence scoring, shortcut display, and
natural "go to slide <N>" navigation. Zero hex colour literals, zero infrastructure imports.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from contracts.commands import COMMAND_TABLE, FORMER_NAMES
from contracts.view_states import SlideSummary
from ui import chrome
from ui.labels import shell as shell_labels
from ui.widgets.dialog_shell import RoundWindow
from ui.widgets.palette_rows import HEADING_ROLE, HEADINGS, PaletteRows
from ui.widgets.shared_chrome import clamp_dialog_to_screen

_GOTO_SLIDE_RE = re.compile(r"^(?:go\s+to\s+)?slide\s+(\d{1,6})$", re.IGNORECASE)  # int() refuses 4,300+ digits
_LINE_NUMBER_RE = re.compile(r"^\s*([0-9]{1,7})\s*$")  # ASCII only: '²'.isdigit() is True, int('²') raises
_PY_SYM_RE = re.compile(r"^[ \t]*(?:async[ \t]+def|def|class)[ \t]+([A-Za-z_][A-Za-z0-9_]*)\b")
_C_TYPE_RE = re.compile(r"^[ \t]*(?:typedef[ \t]+)?(?:struct|class|enum)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_C_FUNC_RE = re.compile(
    r"^(?:[A-Za-z_][A-Za-z0-9_*\s:<>&]+?\s+)([A-Za-z_][A-Za-z0-9_]*)\s*\([^;]*\)\s*(?:\{|$)"
)
_C_KEYWORDS = frozenset({"if", "else", "for", "while", "switch", "return", "sizeof", "catch"})


def extract_symbols(path: str, text: str) -> list[tuple[str, int, str]]:
    """Extract function/class/type symbols from Python or C/C++ source text."""
    suffix = Path(path).suffix.lower()
    out: list[tuple[str, int, str]] = []
    lines = text.splitlines()
    if suffix in (".py", ".pyw"):
        for lineno, line in enumerate(lines, 1):
            m = _PY_SYM_RE.match(line)
            if m:
                stripped = line.lstrip()
                kind = "class" if stripped.startswith("class ") else "def"
                out.append((m.group(1), lineno, kind))
        return out
    if suffix in (".c", ".h", ".cpp", ".cc", ".cxx", ".hpp"):
        for lineno, line in enumerate(lines, 1):
            s = line.strip()
            if not s or s.startswith(("#", "//", "/*", "*")):
                continue
            tm = _C_TYPE_RE.match(line)
            if tm:
                out.append((tm.group(1), lineno, "type"))
                continue
            if line[:1].isspace():
                continue
            fm = _C_FUNC_RE.match(line)
            if fm and fm.group(1) not in _C_KEYWORDS:
                out.append((fm.group(1), lineno, "fn"))
    return out


@dataclass(frozen=True)
class PaletteEntry:
    kind: str  # "command" | "file" | "slide" | "symbol"
    label: str
    detail: str
    payload: object
    enabled: bool = True
    key: str = ""
    shortcut: str = ""


class CommandPaletteDialog(RoundWindow):
    """Unified floating palette: unified search + '>' commands, '#' slides, '@' symbols."""

    command_chosen = Signal(str)
    file_chosen = Signal(str, int)  # (path, 1-based line or 0)
    slide_chosen = Signal(int)  # 1-based slide index
    symbol_chosen = Signal(str, int)  # (path, 1-based line)

    def __init__(
        self,
        *,
        files_provider: Callable[[], Sequence[str]] = lambda: (),
        slides_provider: Callable[[], Sequence[SlideSummary]] = lambda: (),
        symbols_provider: Callable[[], Sequence[tuple[str, str, int, str]]] = lambda: (),
        enablement_provider: Callable[[str], tuple[bool, str]] = lambda _cid: (True, ""),
        shortcuts_provider: Callable[[], dict[str, str]] = lambda: {},
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Search everything")
        self.setObjectName("commandPalette")
        self.setProperty("instantOpen", True)
        self.setAccessibleName("Search everything")
        self._files_provider = files_provider
        self._slides_provider = slides_provider
        self._symbols_provider = symbols_provider
        self._enablement_provider = enablement_provider
        self._shortcuts_provider = shortcuts_provider
        self._recent_keys: list[str] = []
        self._cached_symbols: Optional[list[tuple[str, str, int, str]]] = None
        self._clamped_once = False

        self.setMinimumSize(580, 420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 6, 24, 14)
        lay.setSpacing(4)

        self._files_only = False
        top = QHBoxLayout()
        top.setContentsMargins(16, 10, 16, 10)
        top.setSpacing(8)
        glass = QToolButton(self)
        glass.setObjectName("paletteGlass")
        glass.setFixedSize(20, 20)
        glass.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        glass.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        chrome.bind_icon(glass, "search", size=18)
        top.addWidget(glass)
        self.ed_query = QLineEdit(self)
        self.ed_query.setObjectName("paletteQuery")
        top.addWidget(self.ed_query, 1)
        esc = QLabel("Esc", self)
        esc.setObjectName("kbdSmall")
        esc.setToolTip("Esc closes the search")
        top.addWidget(esc)
        lay.addLayout(top)
        line = QFrame(self)
        line.setObjectName("shellLine")
        line.setFixedHeight(1)
        lay.addWidget(line)

        self.ed_query.setPlaceholderText(shell_labels.SEARCH_PLACEHOLDER)
        self.ed_query.setAccessibleName("Command palette search")
        self.ed_query.textChanged.connect(self._refresh)
        self.ed_query.returnPressed.connect(self._activate_current)
        self.ed_query.installEventFilter(self)

        self.list_results = QListWidget(self)
        self.list_results.setObjectName("paletteResults")
        self.list_results.setItemDelegate(PaletteRows(self.list_results))
        self.list_results.setMouseTracking(True)
        self.list_results.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list_results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_results.setAccessibleName("Palette results")
        self.list_results.itemActivated.connect(lambda _it: self._activate_current())
        self.list_results.itemClicked.connect(lambda _it: self._activate_current())
        lay.addWidget(self.list_results, 1)
        self.lbl_hint = QLabel(shell_labels.SEARCH_HINT, self)
        self.lbl_hint.setObjectName("captionLabel")
        lay.addWidget(self.lbl_hint)

        clamp_dialog_to_screen(self)
        self.ensurePolished()
        self._clamped_once = True

    def record_recent(self, key: str) -> None:
        """Record a recently executed item key for top-of-list prioritization."""
        if not key:
            return
        if key in self._recent_keys:
            self._recent_keys.remove(key)
        self._recent_keys.insert(0, key)
        if len(self._recent_keys) > 30:
            self._recent_keys = self._recent_keys[:30]

    def open_files(self, recent: Sequence[str] = ()) -> None:
        """Ctrl+P: files only, the ones used last first. ``>`` still finds commands."""
        for path in reversed(recent):
            self.record_recent(f"file:{path}")
        self.open_mode("", files_only=True)

    def open_mode(self, initial_text: str = "", *, files_only: bool = False) -> None:
        self._files_only = files_only
        self.setWindowTitle("Open a file" if files_only else "Search everything")
        self.ed_query.setPlaceholderText(
            shell_labels.FILE_SEARCH_PLACEHOLDER if files_only else shell_labels.SEARCH_PLACEHOLDER)
        self.lbl_hint.setText(shell_labels.FILE_SEARCH_HINT if files_only else shell_labels.SEARCH_HINT)
        self._cached_symbols = None
        self.ed_query.blockSignals(True)
        self.ed_query.setText(initial_text)
        self.ed_query.blockSignals(False)
        self._refresh(initial_text)
        if not self._clamped_once:
            clamp_dialog_to_screen(self)
            self._clamped_once = True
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
        """Fuzzy match score with prefix, contiguous, and word-boundary bonuses (-1 no match)."""
        q = query.strip().lower()
        if not q:
            return 0
        t = text.lower()
        if t.startswith(q):
            return 220 - min(len(t), 40)
        if q in t:
            idx = t.index(q)
            boundary_bonus = 30 if idx == 0 or not t[idx - 1].isalnum() else 0
            return 160 + boundary_bonus - min(idx, 50)
        pos = 0
        prev_idx = -2
        consec = 0
        boundary = 0
        first_idx = -1
        for ch in q:
            idx = t.find(ch, pos)
            if idx < 0:
                return -1
            if first_idx < 0:
                first_idx = idx
            if idx == prev_idx + 1:
                consec += 1
            if idx == 0 or not t[idx - 1].isalnum():
                boundary += 1
            prev_idx = idx
            pos = idx + 1
        span = max(1, prev_idx - first_idx + 1)
        return max(10, 80 + consec * 14 + boundary * 10 - span)

    def _recent_boost(self, key: str) -> int:
        if not key or key not in self._recent_keys:
            return 0
        return 1000 - self._recent_keys.index(key)

    def _symbols(self) -> Sequence[tuple[str, str, int, str]]:
        if self._cached_symbols is None:
            self._cached_symbols = list(self._symbols_provider())
        return self._cached_symbols

    def _command_entries(self, needle: str) -> list[tuple[int, PaletteEntry]]:
        shortcuts = self._shortcuts_provider()
        out: list[tuple[int, PaletteEntry]] = []
        for spec in COMMAND_TABLE:
            enabled, reason = self._enablement_provider(spec.id)
            sc_str = shortcuts.get(spec.id, spec.shortcut or "")
            hay = f"{spec.label} {spec.id} {spec.scope} {FORMER_NAMES.get(spec.id, '')}"
            sc = self._fuzzy_score(needle, hay)
            if sc < 0:
                continue
            key = f"cmd:{spec.id}"
            label = f"{spec.label}    [{sc_str}]" if sc_str else spec.label
            score = sc + self._recent_boost(key) + (20 if enabled else -50)
            out.append(
                (
                    score,
                    PaletteEntry(
                        "command",
                        label,
                        "" if enabled else reason,
                        spec.id,
                        enabled=enabled,
                        key=key,
                        shortcut=sc_str,
                    ),
                )
            )
        return out

    def _file_entries(self, needle: str, target_line: int = 0) -> list[tuple[int, PaletteEntry]]:
        out: list[tuple[int, PaletteEntry]] = []
        for path in self._files_provider():
            sc = self._fuzzy_score(needle, path)
            if sc < 0:
                continue
            key = f"file:{path}"
            out.append(
                (
                    sc + self._recent_boost(key),
                    PaletteEntry(
                        "file",
                        path if not target_line else f"{path}:{target_line}",
                        f"Line {target_line}" if target_line else "File",
                        (path, target_line),
                        key=key,
                    ),
                )
            )
        return out

    def _slide_entries(self, needle: str) -> list[tuple[int, PaletteEntry]]:
        slides = list(self._slides_provider())
        m_go = _GOTO_SLIDE_RE.match(needle.strip())
        if m_go:
            target_num = max(1, int(m_go.group(1)))
            found = next((s for s in slides if s.index == target_num), None)
            title = found.title if found is not None and found.title else f"Slide {target_num}"
            key = f"slide:{target_num}"
            return [
                (
                    10_000 + self._recent_boost(key),
                    PaletteEntry(
                        "slide",
                        f"Go to slide {target_num}: {title}",
                        "Hidden" if (found and found.hidden) else "Slide",
                        target_num,
                        key=key,
                    ),
                )
            ]

        out: list[tuple[int, PaletteEntry]] = []
        for s in slides:
            text = f"#{s.index} {s.title or f'Slide {s.index}'}"
            sc = self._fuzzy_score(needle, text)
            if needle.isdigit() and str(s.index) == needle.strip():
                sc = max(sc, 300)
            if sc < 0:
                continue
            key = f"slide:{s.index}"
            out.append(
                (
                    sc + self._recent_boost(key),
                    PaletteEntry("slide", text, "Hidden" if s.hidden else "Slide", s.index, key=key),
                )
            )
        return out

    def _symbol_entries(self, needle: str) -> list[tuple[int, PaletteEntry]]:
        out: list[tuple[int, PaletteEntry]] = []
        for name, path, line, kind in self._symbols():
            hay = f"{name} {path}"
            sc = self._fuzzy_score(needle, name)
            if sc < 0:
                sc = self._fuzzy_score(needle, hay)
                if sc >= 0:
                    sc = max(1, sc // 2)
            if sc < 0:
                continue
            key = f"sym:{path}:{name}:{line}"
            out.append(
                (
                    sc + self._recent_boost(key),
                    PaletteEntry("symbol", f"@{name}", f"{kind} · {path}:{line}", (path, line), key=key),
                )
            )
        return out

    def _build_entries(self, raw: str) -> list[PaletteEntry]:
        q = raw.lstrip()
        if q.startswith("#"):
            entries = self._slide_entries(q[1:].strip())
            entries.sort(key=lambda pair: -pair[0])
            return [e for _, e in entries[:40]]

        if q.startswith(">"):
            entries = self._command_entries(q[1:].strip())
            entries.sort(key=lambda pair: -pair[0])
            return [e for _, e in entries[:40]]

        if q.startswith("@"):
            entries = self._symbol_entries(q[1:].strip())
            entries.sort(key=lambda pair: -pair[0])
            return [e for _, e in entries[:40]]

        if self._files_only:
            name, _, line_part = q.partition(":")
            line = _LINE_NUMBER_RE.match(line_part)
            name = name.strip()
            entries = self._file_entries(name, int(line.group(1)) if line else 0)

            def rank(pair) -> tuple:  # the name typed decides; the files used last come first among equals
                recent = self._recent_boost(pair[1].key)
                return recent - pair[0], -recent, pair[1].payload[0].endswith(".pw.json")  # ours, not the lesson's

            entries.sort(key=rank)
            return [e for _, e in entries[:60]]

        # Fast empty-query path: keep open_mode("") well under 100 ms even on large projects.
        if not q:
            fast: list[tuple[int, PaletteEntry]] = []
            seen_keys: set[str] = set()
            recent_cmd_ids = {k[4:] for k in self._recent_keys if k.startswith("cmd:")}
            shortcuts = self._shortcuts_provider()
            for spec in COMMAND_TABLE:
                if spec.id in recent_cmd_ids or len(fast) < 20:
                    key = f"cmd:{spec.id}"
                    seen_keys.add(key)
                    en, reason = self._enablement_provider(spec.id)
                    sc_str = shortcuts.get(spec.id, spec.shortcut or "")
                    label = f"{spec.label}    [{sc_str}]" if sc_str else spec.label
                    fast.append(
                        (
                            self._recent_boost(key) + (15 if en else -50),
                            PaletteEntry("command", label, "" if en else reason, spec.id, enabled=en, key=key, shortcut=sc_str),
                        )
                    )
            for path in tuple(self._files_provider())[:15]:
                key = f"file:{path}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    fast.append((self._recent_boost(key) + 10, PaletteEntry("file", path, "File", (path, 0), key=key)))
            for s in tuple(self._slides_provider())[:10]:
                key = f"slide:{s.index}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    fast.append(
                        (
                            self._recent_boost(key) + 5,
                            PaletteEntry("slide", f"#{s.index} {s.title or f'Slide {s.index}'}", "Hidden" if s.hidden else "Slide", s.index, key=key),
                        )
                    )
            for name, path, line, kind in tuple(self._symbols())[:10]:
                key = f"sym:{path}:{name}:{line}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    fast.append(
                        (
                            self._recent_boost(key) + 5,
                            PaletteEntry("symbol", f"@{name}", f"{kind} · {path}:{line}", (path, line), key=key),
                        )
                    )
            fast.sort(key=lambda pair: -pair[0])
            return [e for _, e in fast[:40]]

        # File:line quick-open jump when query explicitly contains ':' + digits
        if ":" in q:
            file_part, _, line_part = q.partition(":")
            m_line = _LINE_NUMBER_RE.match(line_part)
            if m_line:
                entries = self._file_entries(file_part.strip(), int(m_line.group(1)))
                entries.sort(key=lambda pair: -pair[0])
                return [e for _, e in entries[:40]]

        # Natural "go to slide <N>" jump
        if _GOTO_SLIDE_RE.match(q.strip()):
            entries = self._slide_entries(q.strip())
            entries.sort(key=lambda pair: -pair[0])
            return [e for _, e in entries[:20]]

        # Unified search across files, commands, slides, and symbols
        unified: list[tuple[int, PaletteEntry]] = []
        unified.extend(self._file_entries(q))
        unified.extend(self._command_entries(q))
        unified.extend(self._slide_entries(q))
        unified.extend(self._symbol_entries(q))
        unified.sort(key=lambda pair: -pair[0])
        return [e for _, e in unified[:40]]

    def _grouped(self, text: str, entries: Sequence[PaletteEntry]) -> list[tuple[str, PaletteEntry]]:
        """One block for each kind, the kind with the best result first. With nothing typed,
        what was used last comes before everything."""
        groups: dict[str, list[PaletteEntry]] = {}
        for entry in entries:
            recent = not text.strip() and not self._files_only and entry.key in self._recent_keys
            groups.setdefault("recent" if recent else entry.kind, []).append(entry)
        return [(name, entry) for name, block in groups.items() for entry in block]

    def heading_at(self, row: int) -> str:
        return self.list_results.item(row).data(HEADING_ROLE) or ""

    def _refresh(self, text: str) -> None:
        self.list_results.setUpdatesEnabled(False)
        try:
            self.list_results.clear()
            self.lbl_hint.setVisible(not text.strip())
            heading = ""
            for group, entry in self._grouped(text, self._build_entries(text)):
                lbl = entry.label if not entry.detail else f"{entry.label}  —  {entry.detail}"
                it = QListWidgetItem(lbl)
                it.setData(Qt.ItemDataRole.UserRole, entry)
                if group != heading:
                    it.setData(HEADING_ROLE, HEADINGS[group])
                    heading = group
                if not entry.enabled:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                self.list_results.addItem(it)
            if self.list_results.count():
                self.list_results.setCurrentRow(0)
        finally:
            self.list_results.setUpdatesEnabled(True)

    def _activate_current(self) -> None:
        it = self.list_results.currentItem()
        if it is None:
            return
        entry = it.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, PaletteEntry) or not entry.enabled:
            return
        self.record_recent(entry.key)
        self.accept()
        if entry.kind == "command":
            self.command_chosen.emit(str(entry.payload))
        elif entry.kind == "file":
            path, line = entry.payload
            self.file_chosen.emit(str(path), int(line))
        elif entry.kind == "slide":
            self.slide_chosen.emit(int(entry.payload))
        elif entry.kind == "symbol":
            path, line = entry.payload
            self.symbol_chosen.emit(str(path), int(line))
