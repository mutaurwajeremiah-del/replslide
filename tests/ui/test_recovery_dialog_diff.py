"""A14 (Build File 3.2.6): the recovery offer shows a diff for the file the lecturer picks."""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui.dialogs.system_dialogs import RecoveryDialog


def _cand(rel: str) -> SimpleNamespace:
    return SimpleNamespace(rel_path=rel, reason="journal_newer_than_file", entry=None)


def test_picking_a_file_shows_what_restoring_changes() -> None:
    QApplication.instance() or QApplication([])
    asked: list[str] = []

    def diff_for(rel: str) -> str:
        asked.append(rel)
        return f"--- {rel} (on disk)\n+++ {rel} (recovered)\n+new line"

    dlg = RecoveryDialog([_cand("src/a.c"), _cand("notes.txt")], None, diff_for=diff_for)
    try:
        assert dlg.diff_view.isVisibleTo(dlg) and dlg.diff_view.isReadOnly()
        assert asked == ["src/a.c"], "the first file's changes show straight away"
        assert "+new line" in dlg.diff_view.toPlainText()
        dlg.path_list.setCurrentRow(1)
        assert asked[-1] == "notes.txt" and "notes.txt (recovered)" in dlg.diff_view.toPlainText()
    finally:
        dlg.deleteLater()


def test_without_a_diff_source_the_dialog_is_as_before() -> None:
    QApplication.instance() or QApplication([])
    dlg = RecoveryDialog([_cand("src/a.c")], None)
    try:
        assert not dlg.diff_view.isVisibleTo(dlg)
    finally:
        dlg.deleteLater()
