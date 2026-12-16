"""Collapsible Explorer tree & debounced Project Search sidebar for the Lab pane (Slice I, spec 2.13)."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Callable, Optional, Sequence

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import chrome


class ExplorerSidebar(QFrame):
    """Collapsible VS Code-style Explorer + Search sidebar."""

    file_open_requested = Signal(str)
    file_location_requested = Signal(str, int)  # (rel_path, line)
    new_file_requested = Signal()
    rename_file_requested = Signal(str)
    delete_file_requested = Signal(str)

    def __init__(
        self,
        *,
        search_fn: Callable[[str], Sequence[object]] = lambda _q: (),
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("explorerSidebar")
        self.setAccessibleName("Project Explorer and Search sidebar")
        self.setMinimumWidth(190)
        self.setMaximumWidth(340)
        self._search_fn = search_fn
        self._active_path = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        # Header switcher: Explorer | Search + New File
        hdr = QHBoxLayout()
        hdr.setSpacing(4)
        self.btn_tab_explorer = QPushButton("Explorer", self)
        self.btn_tab_explorer.setCheckable(True)
        self.btn_tab_explorer.setChecked(True)
        self.btn_tab_explorer.clicked.connect(lambda: self.show_view("explorer"))
        self.btn_tab_search = QPushButton("Search", self)
        self.btn_tab_search.setCheckable(True)
        self.btn_tab_search.clicked.connect(lambda: self.show_view("search"))
        self.btn_new = chrome.tool_button(self, icon="plus", tip="New File", size=14)
        self.btn_new.clicked.connect(self.new_file_requested.emit)
        hdr.addWidget(self.btn_tab_explorer)
        hdr.addWidget(self.btn_tab_search)
        hdr.addStretch(1)
        hdr.addWidget(self.btn_new)
        lay.addLayout(hdr)

        self.stack = QStackedWidget(self)
        lay.addWidget(self.stack, 1)

        # Page 0: Explorer Tree
        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName("Project files")
        self.tree.itemActivated.connect(self._on_tree_item)
        self.tree.itemClicked.connect(self._on_tree_item)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_tree_menu)
        self.stack.addWidget(self.tree)

        # Page 1: Debounced Search
        search_page = QWidget(self)
        sl = QVBoxLayout(search_page)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        self.ed_search = QLineEdit(search_page)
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

    def set_files(self, paths: Sequence[str], active_path: str = "") -> None:
        self._active_path = active_path
        self.tree.clear()
        dirs: dict[str, QTreeWidgetItem] = {}
        for rel in sorted(paths, key=str.lower):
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
            leaf.setData(0, Qt.ItemDataRole.UserRole, rel)
            leaf.setToolTip(0, rel)
            if parent_item is None:
                self.tree.addTopLevelItem(leaf)
            else:
                parent_item.addChild(leaf)
            if rel == active_path:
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
