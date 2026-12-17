"""Regression tests for ReplSlide 2.0.4."""
from __future__ import annotations

import json
import os
import struct

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtWidgets import QApplication

from ui.main_window import window_geometry_without_full_screen

# The user's real saved placement from 2026-12-17 08:30: closed while 2.0.2 held the app in
# full-screen code, so every later start opened full screen with no title bar buttons.
USER_BLOB = "AdnQywADAAAAAAAJAAAAAAAABfYAAANWAAAAAgAAACQAAAT/AAAC2QAAAAAABAAABgAAAAAAAAAAAAAABf8AAANf"


def _flags(blob: bytes) -> tuple[int, int]:
    return blob[44], blob[45]  # maximised, full screen (Qt geometry format 3)


def _pump(n: int = 10) -> None:
    for _ in range(n):
        QApplication.processEvents()


def test_a_saved_full_screen_window_comes_back_as_a_normal_window() -> None:
    raw = bytes(QByteArray.fromBase64(USER_BLOB.encode()))
    assert _flags(raw)[1] & 4, "the user's blob really is full screen"
    fixed = window_geometry_without_full_screen(raw)
    assert _flags(fixed) == (0, 0)
    assert fixed[8:24] == raw[24:40], "placed at the size it had before going full screen"
    assert len(fixed) == len(raw)


def test_other_geometry_is_left_alone() -> None:
    raw = bytearray(QByteArray.fromBase64(USER_BLOB.encode()).data())
    raw[45] = 0
    raw[44] = 2  # maximised stays maximised
    assert window_geometry_without_full_screen(bytes(raw)) == bytes(raw)
    assert window_geometry_without_full_screen(b"junk") == b"junk"


def test_closing_in_full_screen_never_saves_full_screen(teacher_win) -> None:
    w = teacher_win
    w.controller.settings.set("display.restore_window_placement", True)
    w.showFullScreen()
    _pump()
    assert w.windowState() & Qt.WindowState.WindowFullScreen
    w._save_window_placement()
    blob = json.loads(w._placement_file().read_text(encoding="utf-8"))["geometry"]
    raw = bytes(QByteArray.fromBase64(blob.encode()))
    assert struct.unpack(">I", raw[:4])[0] == 0x01D9D0CB
    assert not _flags(raw)[1] & 4
    w.showNormal()
    _pump()


def test_a_full_screen_placement_file_opens_a_normal_window(teacher_win) -> None:
    w = teacher_win
    w.controller.settings.set("display.restore_window_placement", True)
    w._placement_file().write_text(json.dumps({"geometry": USER_BLOB}), encoding="utf-8")
    seen: list[bytes] = []
    real = type(w).restoreGeometry
    w.restoreGeometry = lambda g: (seen.append(bytes(g)), real(w, g))[1]
    w.restore_window_placement()
    assert seen and not _flags(seen[0])[1] & 4
    assert not w.windowState() & Qt.WindowState.WindowFullScreen
