from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from contracts.enums import Correctness
from contracts.view_states import BenchmarkViewState
from core.units import format_bytes


SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 1


def format_ns(ns: int | None) -> str:
    """Format nanoseconds with readable units and a dash for missing timing."""
    if ns is None:
        return "—"
    if ns < 1_000:
        return f"{ns} ns"
    if ns < 1_000_000:
        return f"{ns / 1_000:.1f} µs"
    if ns < 1_000_000_000:
        return f"{ns / 1_000_000:.2f} ms"
    return f"{ns / 1_000_000_000:.3f} s"


class BenchmarkTableModel(QAbstractTableModel):
    """Read-only ten-column benchmark result table."""

    _HEADERS = (
        "Implementation",
        "Language",
        "Median",
        "Min",
        "Max",
        "IQR",
        "Peak memory",
        "Runs",
        "Correct",
        "Notes",
    )

    def __init__(self, parent=None) -> None:
        """Create an empty table with no caption."""
        super().__init__(parent)
        self._state = BenchmarkViewState()

    def update_state(self, state: BenchmarkViewState) -> None:
        """Replace the table rows from a new immutable benchmark view state."""
        self.beginResetModel()
        self._state = state
        self.endResetModel()

    @property
    def caption(self) -> str:
        """Return the current result caption."""
        return self._state.caption

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        """Return the number of result rows."""
        return 0 if parent.isValid() else len(self._state.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        """Return the fixed number of benchmark columns."""
        return 0 if parent.isValid() else len(self._HEADERS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        """Expose column labels for horizontal headers."""
        if role != Qt.ItemDataRole.DisplayRole or orientation != Qt.Orientation.Horizontal:
            return None
        return self._HEADERS[section] if 0 <= section < len(self._HEADERS) else None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        """Return formatted cell text or raw nanoseconds for numeric sorting."""
        if not index.isValid() or not (0 <= index.row() < len(self._state.rows)):
            return None
        row = self._state.rows[index.row()]
        if role == SORT_ROLE:
            raw_values = {
                2: row.median_ns,
                3: row.min_ns,
                4: row.max_ns,
                5: row.iqr_ns,
                6: row.peak_memory_bytes,
            }
            return raw_values.get(index.column())
        if role == Qt.ItemDataRole.TextAlignmentRole:
            # v2.0 (spec 2.7): numbers right-aligned so digits line up.
            if index.column() in {2, 3, 4, 5, 6, 7}:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole and index.column() == 9 and row.notes:
            return row.notes
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if index.column() == 0:
            return row.implementation_id
        if index.column() == 1:
            return row.language
        if index.column() in {2, 3, 4, 5}:
            if row.median_ns is None:
                return format_ns(None)
            return format_ns(
                {
                    2: row.median_ns,
                    3: row.min_ns,
                    4: row.max_ns,
                    5: row.iqr_ns,
                }[index.column()]
            )
        if index.column() == 6:
            return format_bytes(row.peak_memory_bytes)
        if index.column() == 7:
            return row.repetitions
        if index.column() == 8:
            return {
                Correctness.PASSED: "Passed",
                Correctness.FAILED: "FAILED",
                Correctness.NOT_CHECKED: "Not checked",
            }[row.correctness]
        if index.column() == 9:
            return row.notes
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        """Mark valid cells as enabled and selectable, never editable."""
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
