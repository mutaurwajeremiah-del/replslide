"""Collapsible Explorer tree & debounced Project Search sidebar for the Lab pane (Slice I, spec 2.13)."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QIcon, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import chrome
from ui.widgets.controls import SearchField
from ui.widgets.shared_chrome import token_qcolor
from ui.labels.workflow import (
    EXPLORER_FILTER_ACCESSIBLE_NAME,
    EXPLORER_FILTER_PLACEHOLDER,
    EXPLORER_RECENT_SECTION,
)


_ICONS: dict[str, tuple[str, str]] = {  # what a file is: its icon and colour
    **dict.fromkeys((".c", ".h", ".cpp", ".cc", ".cxx", ".hpp"), ("file-code", "file-c")),
    ".py": ("file-code", "file-python"),
    ".java": ("file-code", "file-java"),
    **dict.fromkeys((".js", ".mjs", ".cjs"), ("file-code", "file-js")),
    **dict.fromkeys((".pptx", ".ppt", ".pdf"), ("presentation", "file-slides")),
    **dict.fromkeys((".md", ".txt"), ("book-open", "file-notes")),
    **dict.fromkeys((".png", ".jpg", ".jpeg", ".svg", ".gif", ".webp"), ("image", "file-picture")),
}


def file_icon(path: str) -> QIcon:
    name, role = _ICONS.get(Path(path).suffix.lower(), ("file-code", "muted"))
    return chrome.icon(name, role=role, size=15)


class _FileTree(QTreeWidget):
    """The chosen row, and the one under the pointer, are one grey pill over the whole width."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("fileTree")
        self.setIndentation(14)
        self.setIconSize(QSize(15, 15))
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # names shorten instead

    def drawRow(self, painter, option, index) -> None:  # noqa: N802
        chosen = self.selectionModel().isSelected(index)
        under = self.viewport().mapFromGlobal(QCursor.pos())
        if chosen or (self.viewport().underMouse() and option.rect.contains(under)):
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(token_qcolor("surface-active" if chosen else "surface-hover", chrome.current_colors()))
            pill = QRectF(option.rect).adjusted(0, 1, 0, -1)
            painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
            painter.restore()
        super().drawRow(painter, option, index)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        super().mouseMoveEvent(event)
        self.viewport().update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.viewport().update()


class ExplorerSidebar(QFrame):
    """Collapsible VS Code-style Explorer + Search sidebar."""

    file_open_requested = Signal(str)
    file_location_requested = Signal(str, int)  # (rel_path, line)
    new_file_requested = Signal()
    rename_file_requested = Signal(str)
    delete_file_requested = Signal(str)
    default_open_requested = Signal()  # a lesson with several source files was opened

    def __init__(
        self,
        *,
        search_fn: Callable[[str], Sequence[object]] = lambda _q: (),
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("explorerSidebar")
        self.setAccessibleName("Project Explorer and Search sidebar")
        self._search_fn = search_fn
        self._active_path = ""
        self._file_paths: tuple[str, ...] = ()
        self._recent_paths: list[str] = []
        self._project_key: Optional[str] = None
        self._default_explorer_opened = False
        self._icon_colors: dict[str, str] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        # Header switcher: Explorer | Search + New File
        hdr = QHBoxLayout()
        hdr.setSpacing(4)
        self.btn_tab_explorer = QPushButton("Files", self)
        self.btn_tab_explorer.setObjectName("panelTab")
        self.btn_tab_explorer.setCheckable(True)
        self.btn_tab_explorer.setChecked(True)
        self.btn_tab_explorer.clicked.connect(lambda: self.show_view("explorer"))
        self.btn_tab_search = QPushButton("Search", self)
        self.btn_tab_search.setObjectName("panelTab")
        self.btn_tab_search.setCheckable(True)
        self.btn_tab_search.clicked.connect(lambda: self.show_view("search"))
        self.btn_new = chrome.tool_button(self, icon="plus", tip="New File", size=14)
        self.btn_new.clicked.connect(self.new_file_requested.emit)
        hdr.addWidget(self.btn_tab_explorer)
        hdr.addWidget(self.btn_tab_search)
        hdr.addStretch(1)
        hdr.addWidget(self.btn_new)
        lay.addLayout(hdr)
        self._header = hdr

        self.stack = QStackedWidget(self)
        lay.addWidget(self.stack, 1)

        # Page 0: Filterable Explorer Tree
        explorer_page = QWidget(self)
        explorer_layout = QVBoxLayout(explorer_page)
        explorer_layout.setContentsMargins(0, 0, 0, 0)
        explorer_layout.setSpacing(6)
        self.ed_filter = SearchField(explorer_page)
        self.ed_filter.setPlaceholderText(EXPLORER_FILTER_PLACEHOLDER)
        self.ed_filter.setAccessibleName(EXPLORER_FILTER_ACCESSIBLE_NAME)
        self.ed_filter.textChanged.connect(self._rebuild_tree)
        explorer_layout.addWidget(self.ed_filter)

        self.tree = _FileTree(explorer_page)
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName("Project files")
        self.tree.itemActivated.connect(self._on_tree_item)
        self.tree.itemClicked.connect(self._on_tree_item)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_tree_menu)
        explorer_layout.addWidget(self.tree, 1)
        self.stack.addWidget(explorer_page)

        # Page 1: Debounced Search
        search_page = QWidget(self)
        sl = QVBoxLayout(search_page)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        self.ed_search = SearchField(search_page)
        self.ed_search.setPlaceholderText("Search across files…")
        self.ed_search.setAccessibleName("Search across project files")
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(180)
        self._debounce.timeout.connect(self.run_search)
        self.ed_search.textChanged.connect(lambda _t: self._debounce.start())
        self.ed_search.returnPressed.connect(self.run_search)
        sl.addWidget(self.ed_search)

        self.lbl_search_summary = QLabel("", search_page)
        self.lbl_search_summary.setObjectName("captionLabel")
        sl.addWidget(self.lbl_search_summary)

        self.search_tree = QTreeWidget(search_page)
        self.search_tree.setHeaderHidden(True)
        self.search_tree.setAccessibleName("Search results")
        self.search_tree.itemActivated.connect(self._on_search_item)
        self.search_tree.itemClicked.connect(self._on_search_item)
        sl.addWidget(self.search_tree, 1)
        self.stack.addWidget(search_page)

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.Polish, QEvent.Type.StyleChange, QEvent.Type.FontChange):
            QTimer.singleShot(0, self, self._fit_header)
            QTimer.singleShot(0, self, self._retint)
        return super().event(event)

    def _fit_header(self) -> None:
        """Never narrower than its own buttons, whatever the font."""
        for b in (self.btn_tab_explorer, self.btn_tab_search):
            b.setMinimumWidth(b.sizeHint().width())
        self.setMinimumWidth(max(180, self._header.minimumSize().width() + 16))

    def _retint(self) -> None:
        """The file colours of the theme that is on now."""
        colors = chrome.current_colors()
        if colors != self._icon_colors:
            self._icon_colors = colors
            self._rebuild_tree()

    def show_view(self, which: str) -> None:
        is_search = which == "search"
        self.btn_tab_explorer.setChecked(not is_search)
        self.btn_tab_search.setChecked(is_search)
        self.stack.setCurrentIndex(1 if is_search else 0)
        if is_search:
            self.ed_search.setFocus()
            self.ed_search.selectAll()

    def set_search_fn(self, fn: Callable[[str], Sequence[object]]) -> None:
        self._search_fn = fn

    def set_files(
        self,
        paths: Sequence[str],
        active_path: str = "",
        *,
        project_key: Optional[str] = None,
        source_file_count: Optional[int] = None,
    ) -> None:
        if project_key is not None and project_key != self._project_key:
            self._project_key = project_key
            self._recent_paths.clear()
            self._active_path = ""
            self._default_explorer_opened = False

        self._file_paths = tuple(self._normalise_path(path) for path in paths)
        valid_paths = set(self._file_paths)
        self._recent_paths = [path for path in self._recent_paths if path in valid_paths][:5]
        active_path = self._normalise_path(active_path)
        if active_path and active_path != self._active_path and active_path in valid_paths:
            self._remember_recent(active_path)
        self._active_path = active_path
        self._rebuild_tree()

        if (
            source_file_count is not None
            and source_file_count > 1
            and not self._default_explorer_opened
        ):
            self._default_explorer_opened = True
            self.default_open_requested.emit()

    @staticmethod
    def _normalise_path(path: str) -> str:
        return str(path).replace("\\", "/")

    def _remember_recent(self, rel_path: str) -> None:
        self._recent_paths = [path for path in self._recent_paths if path != rel_path]
        self._recent_paths.insert(0, rel_path)
        del self._recent_paths[5:]

    @property
    def recent_files(self) -> tuple[str, ...]:
        return tuple(self._recent_paths)

    def record_recent(self, rel_path: str) -> None:
        """Remember a file opened through Quick Open, search, or a location jump."""
        path = self._normalise_path(rel_path)
        if path not in self._file_paths or (self._recent_paths and self._recent_paths[0] == path):
            return
        self._remember_recent(path)
        self._rebuild_tree()

    def _rebuild_tree(self, _text: str = "") -> None:
        self.tree.clear()
        needle = self.ed_filter.text().strip().casefold()
        visible_paths = [
            path for path in self._file_paths if needle in Path(path).name.casefold()
        ]

        recent_paths = [path for path in self._recent_paths if path in visible_paths]
        if recent_paths:
            recent_root = QTreeWidgetItem([EXPLORER_RECENT_SECTION])
            recent_root.setData(0, Qt.ItemDataRole.UserRole, None)
            self.tree.addTopLevelItem(recent_root)
            for rel in recent_paths:
                leaf = QTreeWidgetItem([Path(rel).name])
                leaf.setIcon(0, file_icon(rel))
                leaf.setData(0, Qt.ItemDataRole.UserRole, rel)
                leaf.setToolTip(0, rel)
                recent_root.addChild(leaf)
                if rel == self._active_path:
                    self.tree.setCurrentItem(leaf)

        dirs: dict[str, QTreeWidgetItem] = {}
        for rel in sorted(visible_paths, key=str.lower):
            parts = Path(rel).parts
            parent_item: Optional[QTreeWidgetItem] = None
            acc = []
            for d in parts[:-1]:
                acc.append(d)
                key = "/".join(acc)
                if key not in dirs:
                    node = QTreeWidgetItem([d])
                    node.setData(0, Qt.ItemDataRole.UserRole, None)
                    if parent_item is None:
                        self.tree.addTopLevelItem(node)
                    else:
                        parent_item.addChild(node)
                    dirs[key] = node
                parent_item = dirs[key]
            leaf = QTreeWidgetItem([parts[-1] if parts else rel])
            leaf.setIcon(0, file_icon(rel))
            leaf.setData(0, Qt.ItemDataRole.UserRole, rel)
            leaf.setToolTip(0, rel)
            if parent_item is None:
                self.tree.addTopLevelItem(leaf)
            else:
                parent_item.addChild(leaf)
            if rel == self._active_path:
                self.tree.setCurrentItem(leaf)
        self.tree.expandAll()

    def run_search(self) -> None:
        self._debounce.stop()
        q = self.ed_search.text().strip()
        self.search_tree.clear()
        if not q:
            self.lbl_search_summary.setText("")
            return
        hits = list(self._search_fn(q) or ())
        grouped: dict[str, list[object]] = defaultdict(list)
        for h in hits:
            grouped[str(getattr(h, "file", ""))].append(h)
        for fpath, items in grouped.items():
            grp = QTreeWidgetItem([f"{Path(fpath).name} ({len(items)})"])
            grp.setToolTip(0, fpath)
            self.search_tree.addTopLevelItem(grp)
            for h in items[:50]:
                ln = int(getattr(h, "line", 1))
                txt = str(getattr(h, "text", "") or "").strip()[:80]
                child = QTreeWidgetItem([f"L{ln}: {txt}"])
                child.setData(0, Qt.ItemDataRole.UserRole, (fpath, ln))
                grp.addChild(child)
        self.search_tree.expandAll()
        self.lbl_search_summary.setText(f"{len(hits)} match(es) across {len(grouped)} file(s)")

    def _on_tree_item(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        rel = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(rel, str) and rel:
            self.file_open_requested.emit(rel)

    def _on_search_item(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(data, tuple) and len(data) == 2:
            self.file_location_requested.emit(str(data[0]), int(data[1]))

    def _show_tree_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        menu = QMenu(self.tree)
        act_new = menu.addAction("New File…")
        act_new.triggered.connect(self.new_file_requested.emit)
        if item is not None:
            rel = item.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(rel, str) and rel:
                menu.addSeparator()
                act_open = menu.addAction("Open")
                act_open.triggered.connect(lambda: self.file_open_requested.emit(rel))
                act_ren = menu.addAction("Rename…")
                act_ren.triggered.connect(lambda: self.rename_file_requested.emit(rel))
                act_del = menu.addAction("Delete")
                act_del.triggered.connect(lambda: self.delete_file_requested.emit(rel))
        menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()
