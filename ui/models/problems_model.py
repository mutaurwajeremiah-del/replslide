from __future__ import annotations

import os
from types import MappingProxyType
from typing import Optional

from PySide6.QtCore import QAbstractItemModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel

from contracts.enums import DiagnosticCategory
from contracts.view_states import ProblemItem, ProblemsViewState
from ui.labels.workflow import (
    PROBLEM_FILE_COUNT_FORMAT,
    PROBLEM_LINE_FORMAT,
    PROBLEM_SECTION_ERRORS_WARNINGS,
    PROBLEM_SECTION_LABELS,
    PROBLEM_SECTION_REFERENCE_DIFFERENCES,
    PROBLEM_SECTION_RUN_RESULTS,
    PROBLEM_SECTION_COUNT_FORMAT,
)


STYLE_ROLE = int(Qt.ItemDataRole.UserRole) + 1
ITEM_ROLE = int(Qt.ItemDataRole.UserRole) + 2
_NODE_SHIFT = 32
_NODE_MASK = (1 << _NODE_SHIFT) - 1


class ProblemsModel(QAbstractItemModel):
    """Two-level file and problem tree with stable item-id updates."""

    def __init__(self, parent=None) -> None:
        """Start with an empty grouped problem list."""
        super().__init__(parent)
        self._files: list[str] = []
        self._items_by_file: dict[str, list[ProblemItem]] = {}
        self._items: tuple[ProblemItem, ...] = ()

    def update_state(self, state: ProblemsViewState) -> None:
        """Update rows, emitting data changes when ids and tree structure stay stable."""
        next_items = tuple(state.items)
        next_files: list[str] = []
        next_groups: dict[str, list[ProblemItem]] = {}
        for item in next_items:
            file_name = item.file or "(project)"
            if file_name not in next_groups:
                next_files.append(file_name)
                next_groups[file_name] = []
            next_groups[file_name].append(item)

        old_ids = tuple(item.id for item in self._items)
        new_ids = tuple(item.id for item in next_items)
        if old_ids == new_ids and self._files == next_files:
            self._items = next_items
            self._items_by_file = next_groups
            self._emit_all_data_changed()
            return

        self.beginResetModel()
        self._items = next_items
        self._files = next_files
        self._items_by_file = next_groups
        self.endResetModel()

    def item_at(self, index: QModelIndex) -> Optional[ProblemItem]:
        """Return a child item for an index, or None for file-group rows."""
        if not index.isValid():
            return None
        node_id = index.internalId()
        child_code = node_id & _NODE_MASK
        if child_code == 0:
            return None
        file_row = (node_id >> _NODE_SHIFT) - 1
        item_row = child_code - 1
        if file_row < 0 or file_row >= len(self._files):
            return None
        items = self._items_by_file.get(self._files[file_row], [])
        return items[item_row] if 0 <= item_row < len(items) else None

    def index(
        self,
        row: int,
        column: int,
        parent: QModelIndex = QModelIndex(),
    ) -> QModelIndex:
        """Create a file row or an item row beneath a file."""
        if row < 0 or column < 0 or column >= 3:
            return QModelIndex()
        if not parent.isValid():
            if row >= len(self._files):
                return QModelIndex()
            return self.createIndex(row, column, (row + 1) << _NODE_SHIFT)
        parent_id = parent.internalId()
        if parent_id & _NODE_MASK:
            return QModelIndex()
        file_row = (parent_id >> _NODE_SHIFT) - 1
        if file_row < 0 or file_row >= len(self._files):
            return QModelIndex()
        items = self._items_by_file.get(self._files[file_row], [])
        if row >= len(items):
            return QModelIndex()
        node_id = ((file_row + 1) << _NODE_SHIFT) | (row + 1)
        return self.createIndex(row, column, node_id)

    def parent(self, index: QModelIndex) -> QModelIndex:
        """Return a child item's file group, or invalid for top-level groups."""
        if not index.isValid():
            return QModelIndex()
        node_id = index.internalId()
        if (node_id & _NODE_MASK) == 0:
            return QModelIndex()
        row = (node_id >> _NODE_SHIFT) - 1
        if row < 0 or row >= len(self._files):
            return QModelIndex()
        return self.createIndex(row, 0, (row + 1) << _NODE_SHIFT)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        """Return file groups at the root and items below each group."""
        if not parent.isValid():
            return len(self._files)
        if parent.column() != 0:
            return 0
        node_id = parent.internalId()
        if node_id & _NODE_MASK:
            return 0
        file_row = (node_id >> _NODE_SHIFT) - 1
        if file_row < 0 or file_row >= len(self._files):
            return 0
        return len(self._items_by_file.get(self._files[file_row], []))

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        """Expose Category, Message, and Line columns."""
        return 3

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        """Return display, tooltip, style-kind, or source item data."""
        if not index.isValid():
            return None
        node_id = index.internalId()
        if (node_id & _NODE_MASK) == 0:
            file_row = (node_id >> _NODE_SHIFT) - 1
            if file_row < 0 or file_row >= len(self._files):
                return None
            file_name = self._files[file_row]
            if role == Qt.ItemDataRole.DisplayRole and index.column() == 0:
                return f"{os.path.basename(file_name)} ({len(self._items_by_file.get(file_name, []))})"
            if role == Qt.ItemDataRole.ToolTipRole:
                return file_name
            return None

        item = self.item_at(index)
        if item is None:
            return None
        if role == ITEM_ROLE:
            return item
        if role == STYLE_ROLE:
            if item.dismissed or item.intentional:
                return "muted"
            return _category_style(item.category)
        if role == Qt.ItemDataRole.ToolTipRole and index.column() == 1:
            return item.why or None
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if index.column() == 0:
            return _CATEGORY_LABELS.get(item.category, item.category.value)
        if index.column() == 1:
            return item.message
        return item.line

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        """Provide the three problem-column labels."""
        if role != Qt.ItemDataRole.DisplayRole or orientation != Qt.Orientation.Horizontal:
            return None
        return ("Category", "Message", "Line")[section] if 0 <= section < 3 else None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        """Make valid rows selectable and read-only."""
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def _emit_all_data_changed(self) -> None:
        roles = [
            int(Qt.ItemDataRole.DisplayRole),
            int(Qt.ItemDataRole.ToolTipRole),
            STYLE_ROLE,
            ITEM_ROLE,
        ]
        for file_row, file_name in enumerate(self._files):
            file_index = self.index(file_row, 0)
            self.dataChanged.emit(file_index, self.index(file_row, 2), roles)
            for item_row in range(len(self._items_by_file[file_name])):
                top_left = self.index(item_row, 0, file_index)
                bottom_right = self.index(item_row, 2, file_index)
                self.dataChanged.emit(top_left, bottom_right, roles)


_CATEGORY_LABELS = MappingProxyType(
    {
        DiagnosticCategory.COMPILER_ERROR: "Error",
        DiagnosticCategory.WARNING: "Warning",
        DiagnosticCategory.INCOMPLETE: "Incomplete",
        DiagnosticCategory.DIFFERS_FROM_REFERENCE: "Differs from reference",
        DiagnosticCategory.POSSIBLY_OMITTED: "Possibly omitted",
    }
)


def _category_style(category: DiagnosticCategory) -> str:
    if category == DiagnosticCategory.COMPILER_ERROR:
        return "error"
    if category in {DiagnosticCategory.WARNING, DiagnosticCategory.INCOMPLETE}:
        return "warning"
    return "neutral"


def problem_place(file: str, line: int) -> str:
    """Where to look: "main.c, line 9"."""
    name = os.path.basename(file or "")
    parts = [name] if name else []
    if line > 0:
        parts.append(PROBLEM_LINE_FORMAT.format(line=line))
    return ", ".join(parts)


SECTION_ROLE = int(Qt.ItemDataRole.UserRole) + 3


class ProblemsSectionModel(QStandardItemModel):
    """Three counted diagnostic sections, grouped by file and then problem."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._section_counts = {label: 0 for label in PROBLEM_SECTION_LABELS}
        self.setColumnCount(3)
        self.setHorizontalHeaderLabels(("Category", "Message", "Line"))

    def update_state(self, state: ProblemsViewState) -> None:
        self.removeRows(0, self.rowCount())  # not clear(): that forgets the view's column widths too

        grouped: dict[str, list[ProblemItem]] = {label: [] for label in PROBLEM_SECTION_LABELS}
        counts = {label: 0 for label in PROBLEM_SECTION_LABELS}
        for problem in state.items:
            label = self._section_for_item(problem)
            grouped[label].append(problem)
            if not problem.dismissed and not problem.intentional:
                counts[label] += 1

        for label in PROBLEM_SECTION_LABELS:
            section = QStandardItem(
                PROBLEM_SECTION_COUNT_FORMAT.format(label=label, count=counts[label])
            )
            section.setData(label, SECTION_ROLE)
            section.setEditable(False)
            section.setEnabled(False)
            self.appendRow([section, QStandardItem(), QStandardItem()])

            files: dict[str, list[ProblemItem]] = {}
            for problem in grouped[label]:
                files.setdefault(problem.file or "(project)", []).append(problem)
            for file_name, items in files.items():
                file_item = QStandardItem(
                    PROBLEM_FILE_COUNT_FORMAT.format(
                        name=os.path.basename(file_name), count=len(items)
                    )
                )
                file_item.setToolTip(file_name)
                file_item.setEditable(False)
                file_item.setEnabled(False)  # the arrow keys go from problem to problem
                section.appendRow([file_item, QStandardItem(), QStandardItem()])
                for problem in items:
                    category_item = QStandardItem(
                        _CATEGORY_LABELS.get(problem.category, problem.category.value)
                    )
                    category_item.setData(problem, ITEM_ROLE)
                    category_item.setData(
                        "muted"
                        if problem.dismissed or problem.intentional
                        else _category_style(problem.category),
                        STYLE_ROLE,
                    )
                    message_item = QStandardItem(problem.message)
                    message_item.setToolTip("\n\n".join(t for t in (problem.message, problem.why) if t))
                    line_item = QStandardItem(problem_place(problem.file, problem.line))
                    category_item.setToolTip(category_item.text())
                    for item in (category_item, message_item, line_item):
                        item.setEditable(False)
                    file_item.appendRow([category_item, message_item, line_item])

        self._section_counts = counts

    @staticmethod
    def _section_for_item(problem: ProblemItem) -> str:
        if problem.id.startswith("run:"):
            return PROBLEM_SECTION_RUN_RESULTS
        if problem.category in {
            DiagnosticCategory.DIFFERS_FROM_REFERENCE,
            DiagnosticCategory.POSSIBLY_OMITTED,
        }:
            return PROBLEM_SECTION_REFERENCE_DIFFERENCES
        return PROBLEM_SECTION_ERRORS_WARNINGS

    def item_at(self, index: QModelIndex) -> Optional[ProblemItem]:
        """Return a problem for any of its three column indexes."""
        if not index.isValid():
            return None
        first_column = index.sibling(index.row(), 0)
        item = self.data(first_column, ITEM_ROLE)
        return item if isinstance(item, ProblemItem) else None

    def section_key(self, index: QModelIndex) -> Optional[str]:
        """Return the section containing a section, file, or problem row."""
        current = index
        while current.isValid():
            first_column = current.sibling(current.row(), 0)
            label = self.data(first_column, SECTION_ROLE)
            if label is not None:
                return str(label)
            current = current.parent()
        return None

    def is_section(self, index: QModelIndex) -> bool:
        return (
            index.isValid()
            and not index.parent().isValid()
            and self.section_key(index) is not None
        )

    def section_counts(self) -> dict[str, int]:
        return dict(self._section_counts)


class ProblemsFilterProxy(QSortFilterProxyModel):
    """Filter grouped problem rows by category and dismissed state."""

    def __init__(self, parent=None) -> None:
        """Create a dynamic filter with all categories visible by default."""
        super().__init__(parent)
        self._categories: set[DiagnosticCategory] = set()
        self._sections: Optional[set[str]] = None
        self._show_dismissed = False
        self.setDynamicSortFilter(True)

    def set_categories(self, categories: set[DiagnosticCategory]) -> None:
        """Set category filters; an empty selection means every category."""
        self._categories = set(categories)
        self.invalidateFilter()

    def set_sections(self, sections: set[str]) -> None:
        """Show exactly the selected section names in a sectioned Problems model."""
        self._sections = set(sections)
        self.invalidateFilter()

    def set_show_dismissed(self, show: bool) -> None:
        """Choose whether dismissed and intentional items remain visible."""
        self._show_dismissed = bool(show)
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        """Keep a file group only while it has a visible child problem."""
        source = self.sourceModel()
        if source is None:
            return False
        if isinstance(source, ProblemsSectionModel):
            source_index = source.index(source_row, 0, source_parent)
            if not source_parent.isValid():
                section = source.section_key(source_index)
                if self._sections is not None and section not in self._sections:
                    return False
            return self._sectioned_node_is_visible(source, source_index)
        if not source_parent.isValid():
            file_index = source.index(source_row, 0, source_parent)
            return any(
                self._accept_item(source.index(child_row, 0, file_index))
                for child_row in range(source.rowCount(file_index))
            )
        return self._accept_item(source.index(source_row, 0, source_parent))

    def _sectioned_node_is_visible(
        self, source: ProblemsSectionModel, source_index: QModelIndex
    ) -> bool:
        if source.item_at(source_index) is not None:
            return self._accept_item(source_index)
        return any(
            self._sectioned_node_is_visible(source, source.index(row, 0, source_index))
            for row in range(source.rowCount(source_index))
        )

    def _accept_item(self, source_index: QModelIndex) -> bool:
        source = self.sourceModel()
        if source is None or not isinstance(source, (ProblemsModel, ProblemsSectionModel)):
            return True
        item = source.item_at(source_index)
        if item is None:
            return False
        if not self._show_dismissed and (item.dismissed or item.intentional):
            return False
        return not self._categories or item.category in self._categories
