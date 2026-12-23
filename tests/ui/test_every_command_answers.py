"""v1.1.1 hardening: every command, pressed once the way a menu click presses it, must answer.

"Answer" means something the teacher can see: a dialog, a message, a file picker, a toast, a new
window or a visible change in the window. A press that changes nothing and says nothing is the
"click it three times" bug this test exists to catch. Disabled commands are skipped (a greyed-out
item with a reason in its tooltip is an answer). Modal dialogs are stubbed so nothing blocks, and
slides run outline-only so PowerPoint is never driven.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMenu,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QWidget,
)

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.commands import COMMAND_TABLE

# Commands whose effect is real but not visible in the window state at the moment of the press.
# Each has its own focused test elsewhere; the reason is kept here so the list stays honest.
INVISIBLE_BY_DESIGN = {
    "edit.pace_along": "types the next reference statement over the following seconds",
    "edit.suggest": "asks the suggestion engine; the ghost text arrives asynchronously",
    "present.timer_toggle": "pauses or resumes the clock; the label moves on the next second tick",
    "annot.tool_red": "the red pen is already chosen when annotation mode turns on",
    "focus.next_zone": "moves keyboard focus (offscreen windows do not take focus)",
    "focus.prev_zone": "moves keyboard focus (offscreen windows do not take focus)",
    "present.next": "steps the running show (covered by the presentation tests)",
    "present.prev": "steps the running show (covered by the presentation tests)",
    "present.first": "steps the running show (covered by the presentation tests)",
    "present.last": "steps the running show (covered by the presentation tests)",
    "tabs.next": "switches the editor tab (covered by the tab tests)",
    "tabs.prev": "switches the editor tab (covered by the tab tests)",
}

# The press itself must come back quickly; dialogs that build a lot get more room.
SLOW_OK_MS = {"file.settings": 2500, "view.keyboard_shortcuts": 2500, "tools.ai_studio": 3000, "tools.preflight": 2500,
              "tools.skill_studio": 2000, "tools.clip_studio": 2000}
DEFAULT_BUDGET_MS = 1500


@pytest.fixture()
def win(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    events: list[str] = []

    def note(kind, ret):
        def f(*a, **_k):
            strs = [x for x in a if isinstance(x, str)]
            events.append(f"{kind}:{strs[0] if strs else ''}")
            return ret
        return staticmethod(f)

    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: (events.append(f"dialog:{self.windowTitle()}"), 0)[1])
    monkeypatch.setattr(QMessageBox, "exec", lambda self, *a, **k: (events.append(f"msgbox:{self.text()}"), 0)[1])
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, note(name, QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(QMessageBox, "question", note("question", QMessageBox.StandardButton.Cancel))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", note("file", ("", "")))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", note("file", ([], "")))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", note("file", ("", "")))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", note("file", ""))
    for name in ("getText", "getInt", "getItem", "getDouble", "getMultiLineText"):
        monkeypatch.setattr(QInputDialog, name, note("input", ("", False)))
    monkeypatch.setattr(QMenu, "exec", lambda self, *a, **k: events.append("menu"))

    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text(
        json.dumps({"values": {"presentation.backend_order": "outline_only"}, "version": 1}), encoding="utf-8"
    )
    paths = WorkspacePaths(config_dir=cfg, data_dir=tmp_path / "data", cache_dir=tmp_path / "cache",
                           log_dir=tmp_path / "logs")
    boot = create_application([], paths=paths)
    w = boot.window
    assert w.controller.settings.get("presentation.backend_order") == "outline_only"
    toasts: list[str] = []
    real_toast = w.toast.show_toast
    monkeypatch.setattr(w.toast, "show_toast", lambda m, *a, **k: (toasts.append(str(m)), real_toast(m, *a, **k))[1])
    w.show()
    QApplication.processEvents()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    w._test_events, w._test_toasts = events, toasts
    try:
        yield w
    finally:
        w.controller.presentation.end_show()
        w.close()
        boot.uninstall_crash_hook()


def _fingerprint(w) -> set:
    parts: set = set()
    app = QApplication.instance()
    fw = app.focusWidget()
    parts.add(("focus", id(fw)))
    parts.add(("title", w.windowTitle()))
    for x in w.findChildren(QWidget):
        try:
            vis = x.isVisible()
        except RuntimeError:
            continue
        parts.add(("vis", id(x), vis))
        if isinstance(x, (QStackedWidget, QTabWidget)):
            parts.add(("idx", id(x), x.currentIndex()))
        elif isinstance(x, QSplitter):
            parts.add(("split", id(x), tuple(x.sizes())))
        elif isinstance(x, QAbstractButton) and x.isCheckable():
            parts.add(("chk", id(x), x.isChecked()))
        if vis and type(x).__name__ in ("QLabel", "QPushButton", "QToolButton"):
            parts.add(("label", id(x), x.text()))
        if vis and hasattr(x, "toPlainText"):
            parts.add(("text", id(x), hash(x.toPlainText())))
    for a in w.findChildren(QAction):
        if a.isCheckable():
            parts.add(("act", id(a), a.isChecked()))
    parts.add(("tops", tuple(sorted(type(t).__name__ for t in QApplication.topLevelWidgets() if t.isVisible()))))
    parts.add(("pres", repr(w.controller.presentation.view_state())[:300]))
    # Annotation and spotlight are painted on the panes: read what the overlays will paint.
    for ov in w._all_overlays():
        parts.add(("overlay", id(ov), ov._armed, ov._tool, ov.brush, repr(ov.spotlight_view_state())))
    parts.add(("breakpoints", tuple(sorted(w.lens_glue.gutter._breakpoints))))  # a painted dot, not a widget
    return parts


def _pump(seconds: float) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QApplication.processEvents()


class _Crashes(logging.Handler):
    """Errors inside a Qt slot go to the app's crash hook, not to the test: collect them here."""

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.seen: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.seen.append(f"{record.name}: {record.getMessage()} {record.exc_info[1] if record.exc_info else ''}")


def test_every_enabled_command_answers_the_first_press(win) -> None:
    silent, slow, crashed, checked = [], [], [], 0
    hook = _Crashes()
    logging.getLogger().addHandler(hook)
    order = [c for c in COMMAND_TABLE if c.id != "file.quit"]
    for spec in order:
        if win.controller.projects.root is None or win.pages.currentIndex() != 1:
            win.home_view.btn_sample.click()
            QApplication.processEvents()
        act = win._actions.get(spec.id)
        assert act is not None, f"{spec.id} has no menu action"
        win._refresh_enablement()
        if not act.isEnabled():  # greyed out, with the reason in its tooltip
            continue
        win._test_events.clear()
        win._test_toasts.clear()
        before = _fingerprint(win)
        t0 = time.perf_counter()
        hook.seen.clear()
        try:
            act.trigger()
            QApplication.processEvents()
        except Exception as exc:  # noqa: BLE001 (every failure is collected and reported)
            crashed.append(f"{spec.id}: {type(exc).__name__}: {exc}")
            continue
        if hook.seen:
            crashed.append(f"{spec.id}: {hook.seen[0]}")
        ms = (time.perf_counter() - t0) * 1000
        _pump(0.15)
        checked += 1
        if ms > SLOW_OK_MS.get(spec.id, DEFAULT_BUDGET_MS):
            slow.append(f"{spec.id}: {ms:.0f} ms")
        answered = win._test_events or win._test_toasts or (_fingerprint(win) - before)
        if not answered and spec.id not in INVISIBLE_BY_DESIGN:
            silent.append(spec.id)
        for t in QApplication.topLevelWidgets():
            if t is not win and t.isVisible() and isinstance(t, QDialog):
                t.close()
    logging.getLogger().removeHandler(hook)
    assert checked > 80, f"only {checked} commands were enabled to check"
    assert not crashed, "commands raised:\n" + "\n".join(crashed)
    assert not silent, "commands that did nothing and said nothing:\n" + "\n".join(silent)
    assert not slow, "commands that kept the app busy too long:\n" + "\n".join(slow)


def test_projector_preset_switches_quickly_and_still_resizes(win) -> None:
    before = win.workbench.editor.font().pixelSize()
    # Best of three, so a busy machine (the full suite) can't fail it on one slow switch (HP-005).
    times = []
    for _ in range(3):
        t0 = time.perf_counter()
        win.execute_command("view.projector_preset")
        QApplication.processEvents()
        times.append((time.perf_counter() - t0) * 1000)
        assert win.workbench.editor.font().pixelSize() > before
        win.execute_command("view.projector_preset")
        QApplication.processEvents()
        assert win.workbench.editor.font().pixelSize() == before
    ms = min(times)
    assert ms < 1000, f"Projector Preset took {ms:.0f} ms (it re-styled every widget: 3.8 s before the fix)"


@pytest.mark.parametrize("cmd, words", [
    ("view.presenter_view", "Press F5"),
    ("cue.apply", "No cue is waiting"),
    ("cue.dismiss", "No cue is waiting"),
    ("cue.undo", "No cue to undo"),
])
def test_commands_with_nothing_to_act_on_say_so(win, cmd: str, words: str) -> None:
    win._test_toasts.clear()
    win.execute_command(cmd)
    _pump(0.05)
    assert any(words in t for t in win._test_toasts), win._test_toasts


def test_highlight_key_picks_the_yellow_highlighter_after_a_pen(win) -> None:
    """Live sweep 2026-12-10: key 3 (Highlight) after key 1 (Red Pen) still drew red."""
    win.execute_command("annot.toggle")
    ov = win._active_annotation_overlay()
    win.execute_command("annot.tool_red")
    assert ov.brush == "red"
    win.execute_command("annot.tool_highlight")
    assert ov.brush == "highlight"
    win.execute_command("annot.tool_green")
    assert ov.brush == "green"
