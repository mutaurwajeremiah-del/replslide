"""The files to compare, each with its tick: used by Benchmark and Complexity Studio (v2.9.1)."""
from __future__ import annotations

from pathlib import PurePosixPath
from typing import Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QPushButton, QWidget

from ui import chrome
from ui.widgets.card_rows import CardRow
from ui.widgets.scroll_card import ScrollCard


class VersionRow(CardRow):
    """The whole row is the tick. With ``baseline`` it also says which one the answers are checked against."""

    def __init__(self, path: str, title: str, line: str, parent: QWidget, *, baseline: bool) -> None:
        super().__init__("file-code", title, line, parent)
        self.path = path
        self.lbl_title.setToolTip(path)
        self.box = QCheckBox(self)
        self.box.setAccessibleName(path)
        self.box.setAccessibleDescription(line)
        self.box.setChecked(True)
        self.lead.addWidget(self.box)
        self.chip = chrome.chip(self, "Baseline", "chipAccent")
        self.chip.setToolTip("The other versions must give the same answer as this one")
        self.btn_baseline = QPushButton("Make baseline", self)
        self.btn_baseline.setObjectName("ghostButton")
        self.btn_baseline.setAccessibleName(f"Make {title} the baseline")
        self.btn_baseline.setToolTip("Check the other versions' answers against this one")
        for w in (self.chip, self.btn_baseline):
            w.setVisible(baseline)
            self.row.addWidget(w)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.box.toggle()


class VersionCard(ScrollCard):
    changed = Signal()

    def __init__(self, name: str, parent: Optional[QWidget] = None, *, with_baseline: bool = False) -> None:
        super().__init__(name, parent)
        self._with_baseline = with_baseline
        self._versions: dict[str, VersionRow] = {}
        self.baseline = ""

    def set_versions(self, versions: Sequence[tuple[str, str]], most: int = 4) -> None:
        """(path, line) pairs. A version that was there before keeps its tick."""
        ticked = {path: row.box.isChecked() for path, row in self._versions.items()}
        self.clear()
        self._versions = {}
        names = [PurePosixPath(p.replace("\\", "/")).name for p, _line in versions]
        for (path, line), name in zip(versions, names):
            row = VersionRow(path, name if names.count(name) == 1 else path, line, self.card, baseline=self._with_baseline)
            row.box.setChecked(ticked.get(path, True))
            row.box.toggled.connect(self._ticks_changed)
            row.btn_baseline.clicked.connect(lambda _c=False, p=path: self.set_baseline(p))
            self._versions[path] = row
            self.add_row(row)
        self.fit(most * 54 + 12)
        self._ticks_changed()

    def row(self, path: str) -> VersionRow:
        return self._versions[path]

    def box(self, path: str) -> QCheckBox:
        return self._versions[path].box

    def paths(self) -> list[str]:
        return list(self._versions)

    def checked(self) -> list[str]:
        return [path for path, row in self._versions.items() if row.box.isChecked()]

    def set_baseline(self, path: str) -> None:
        self.baseline = path
        for one, row in self._versions.items():
            row.chip.setVisible(self._with_baseline and one == path)
            row.btn_baseline.setVisible(self._with_baseline and one != path and row.box.isChecked())

    def _ticks_changed(self, *_a) -> None:
        ticked = self.checked()
        self.set_baseline(self.baseline if self.baseline in ticked else (ticked or [""])[0])
        self.changed.emit()
