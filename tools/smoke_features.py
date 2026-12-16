#!/usr/bin/env python3
"""Headless feature smoke test: drives every menu command and the main lecture flows.

Opens the sample project in a real MainWindow, auto-answers every dialog, and
reports commands that raise, log errors, or visibly do nothing.  Use it after
UI changes:  python tools/smoke_features.py
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMenu,
    QMessageBox,
)

from application.workspace_controller import WorkspacePaths  # noqa: E402
from bootstrap import create_application  # noqa: E402
from contracts.commands import COMMAND_TABLE  # noqa: E402
from contracts.enums import RunState, WorkbenchMode  # noqa: E402

FAILURES: list[str] = []
NOTES: list[str] = []
DIALOGS: list[str] = []


class _ErrorCollector(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno >= logging.ERROR:
            FAILURES.append(f"log error: {record.getMessage()[:200]}")


def _pump(ms: int = 30) -> None:
    end = time.monotonic() + ms / 1000.0
    while True:
        QApplication.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.005)


def _patch_dialogs() -> None:
    def fake_exec(self, *a, **k):
        DIALOGS.append(type(self).__name__)
        QApplication.processEvents()
        self.reject() if hasattr(self, "reject") else None
        return 0

    QDialog.exec = fake_exec  # type: ignore[assignment]
    for name in ("information", "warning", "critical", "question"):
        setattr(QMessageBox, name, staticmethod(lambda *a, _n=name, **k: (DIALOGS.append(f"QMessageBox.{_n}"), QMessageBox.StandardButton.No)[1]))
    QMessageBox.exec = fake_exec  # type: ignore[assignment]
    QMenu.exec = lambda self, *a, **k: None  # type: ignore[assignment]
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))  # type: ignore[assignment]
    QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([], ""))  # type: ignore[assignment]
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))  # type: ignore[assignment]
    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")  # type: ignore[assignment]
    QInputDialog.getInt = staticmethod(lambda *a, **k: (2, True))  # type: ignore[assignment]
    QInputDialog.getDouble = staticmethod(lambda *a, **k: (1.0, False))  # type: ignore[assignment]
    QInputDialog.getText = staticmethod(lambda *a, **k: ("smoke checkpoint", True))  # type: ignore[assignment]
    QInputDialog.getMultiLineText = staticmethod(lambda *a, **k: ("", False))  # type: ignore[assignment]
    QInputDialog.getItem = staticmethod(lambda *a, **k: ("", False))  # type: ignore[assignment]


def check(cond: bool, what: str) -> None:
    if not cond:
        FAILURES.append(what)
    else:
        NOTES.append(f"ok: {what}")


def main() -> int:
    _patch_dialogs()
    logging.getLogger().addHandler(_ErrorCollector())

    def hook(exc_type, exc, tb):
        FAILURES.append("uncaught: " + "".join(traceback.format_exception(exc_type, exc, tb))[-600:])

    sys.excepthook = hook

    tmp = Path(tempfile.mkdtemp(prefix="pw_smoke_"))
    boot = create_application([], paths=WorkspacePaths(tmp / "c", tmp / "d", tmp / "ca", tmp / "l"), run_com_probe=False)
    win = boot.window
    win.resize(1366, 768)
    win.show()
    _pump(200)

    # 1. Sample project opens
    win.home_view.btn_sample.click()
    _pump(300)
    check(win.pages.currentIndex() == 1, "sample project opens the workspace")
    ed = win.workbench.editor
    check(len(ed.toPlainText()) > 20, "editor shows the active file")

    # 2. Typing edits the buffer and marks dirty
    ed.setFocus()
    cur = ed.textCursor()
    cur.movePosition(cur.MoveOperation.End)
    ed.setTextCursor(cur)
    QTest.keyClick(ed, Qt.Key.Key_Return)
    QTest.keyClicks(ed, "// smoke edit")
    _pump(150)
    check("// smoke edit" in ed.toPlainText(), "typing reaches the editor")
    check("Unsaved" in win.lbl_save_pill.text() or "Autosaved" in win.lbl_save_pill.text() or "Saved" in win.lbl_save_pill.text(), f"save pill updates ({win.lbl_save_pill.text()})")
    win.execute_command("file.save")
    _pump(150)
    check("Saved" in win.lbl_save_pill.text(), f"save marks file saved ({win.lbl_save_pill.text()})")

    # 3. Undo restores
    win.execute_command("edit.undo")
    _pump(50)

    # 4. Slide navigation
    for _ in range(30):
        if win.controller.presentation.view_state().slide_count > 0:
            break
        _pump(100)
    pv = win.controller.presentation.view_state()
    start = pv.slide_index
    win.execute_command("present.next")
    _pump(150)
    pv2 = win.controller.presentation.view_state()
    check(pv2.slide_index != start or pv2.step_index != pv.step_index, f"Next moves slide/step ({start}->{pv2.slide_index})")
    win.stage.btn_next.click()
    _pump(100)
    win.stage.btn_prev.click()
    _pump(100)
    win.execute_command("present.last")
    _pump(100)
    check(win.controller.presentation.view_state().slide_index == pv.slide_count, "Last slide")
    win.execute_command("present.first")
    _pump(100)
    check(win.controller.presentation.view_state().slide_index == 1, "First slide")
    win.stage.filmstrip.slide_clicked.emit(3)
    _pump(100)
    check(win.controller.presentation.view_state().slide_index == 3, "Filmstrip jumps to slide 3")

    # 5. Present button in command bar
    win.btn_present.click()
    _pump(200)
    NOTES.append(f"after Present: session={win.controller.presentation.view_state().session_state}")

    # 6. Workbench modes
    for mode, btn in (
        (WorkbenchMode.NOTES, win.workbench.btn_mode_notes),
        (WorkbenchMode.BOARD, win.workbench.btn_mode_board),
        (WorkbenchMode.IMAGE, win.workbench.btn_mode_image),
        (WorkbenchMode.CODE, win.workbench.btn_mode_code),
    ):
        btn.click()
        _pump(50)
        check(win.workbench.mode is mode, f"mode button {mode.value}")

    # 7. Whiteboard draws
    win.workbench.set_mode(WorkbenchMode.BOARD)
    _pump(80)
    wb = win.workbench.whiteboard
    before = len(wb._doc.items)
    vp = wb.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(60, 60))
    for i in range(1, 12):
        QTest.mouseMove(vp, QPoint(60 + i * 10, 60 + i * 6))
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(170, 126))
    _pump(80)
    check(len(wb._doc.items) == before + 1, "whiteboard pen stroke is recorded")
    if len(wb._doc.items) > before:
        item = wb._doc.items[-1]
        pts = getattr(item, "points", ())
        if pts:
            x0, y0 = pts[0]
            check(abs(x0 - 60) < 8 and abs(y0 - 60) < 8, f"stroke starts under the pointer ({x0:.0f},{y0:.0f})")
    wb.undo()
    _pump(30)
    check(len(wb._doc.items) == before, "whiteboard undo")
    win.workbench.set_mode(WorkbenchMode.CODE)

    # 8. Notes edit
    win.workbench.set_mode(WorkbenchMode.NOTES)
    _pump(50)
    nv = win.workbench.notes_view
    editor = getattr(nv, "editor", None) or getattr(nv, "_editor", None)
    if editor is not None:
        editor.setFocus()
        QTest.keyClicks(editor, "Smoke note line")
        _pump(600)
        check("Smoke note line" in nv.text(), "notes accept typing")
    win.workbench.set_mode(WorkbenchMode.CODE)

    # 9. Run active file (needs a toolchain)
    env = win.controller.environment_view()
    if env.c_compiler.found or env.python.found:
        win.execute_command("run.run")
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            _pump(100)
            st = win.controller.execution.view_state().state if hasattr(win.controller.execution, "view_state") else None
            if st in (RunState.FINISHED, RunState.IDLE) and time.monotonic() > deadline - 22:
                break
        out = win.bottom_panel.console.output.toPlainText()
        check(len(out.strip()) > 0, f"Run produced console output ({out.strip()[:80]!r})")
        NOTES.append(f"run chip: {win.bottom_panel.lbl_status_chip.text()}")

    # 9b. Find bar counts matches
    win.execute_command("edit.find")
    _pump(50)
    win.workbench.find_input.setText("int")
    _pump(50)
    QTest.keyClick(win.workbench.find_input, Qt.Key.Key_Return)
    _pump(50)
    check(win.workbench.find_bar.isVisible() and not win.workbench.lbl_find_count.text().startswith("0"),
          f"find counts matches ({win.workbench.lbl_find_count.text()})")
    QTest.keyClick(win.workbench.find_input, Qt.Key.Key_Escape)
    _pump(30)

    # 9c. Annotate the stage: armed overlay records a red circle on click
    win.stage.btn_annot.setChecked(True)
    _pump(50)
    ov = win.stage.stage_overlay
    from contracts.enums import AnnotationTool
    ov.set_tool(AnnotationTool.RED_CIRCLE)
    n0 = ov.mark_count()
    c = ov.rect().center()
    QTest.mouseClick(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, c)
    _pump(80)
    check(ov.mark_count() == n0 + 1, f"stage annotation click adds a mark ({n0}->{ov.mark_count()})")
    win.execute_command("annot.clear")
    _pump(30)
    check(ov.mark_count() == 0, "clear marks")
    win.stage.btn_annot.setChecked(False)
    _pump(30)
    check(not win.stage.palette_overlay.isVisible(), "annotation palette hides when annotate is off")

    # 9d. Spotlight toggle on stage
    win.stage.btn_spot.setChecked(True)
    _pump(50)
    check(ov.spotlight_machine.active, "stage spotlight turns on")
    win.stage.btn_spot.setChecked(False)
    _pump(50)

    # 9e. Checkpoints round-trip
    original = win.workbench.editor.toPlainText()
    cp = win.controller.create_checkpoint("smoke")
    win.workbench.editor.selectAll()
    QTest.keyClicks(win.workbench.editor, "broken")
    _pump(500)
    win._restore_checkpoint(cp.id)
    _pump(200)
    check(win.workbench.editor.toPlainText().strip() == original.strip(), "checkpoint restore brings code back")

    # 9f. Full-screen stage mode enters and exits
    win.execute_command("view.stage_mode")
    _pump(80)
    check(win.stage_mode_window.isVisible(), "F11 stage mode opens")
    win.execute_command("view.stage_mode")
    _pump(80)
    check(not win.stage_mode_window.isVisible(), "F11 stage mode closes")

    # 9g. Attach a real deck, new file, import image, export zip
    fixture = REPO_ROOT / "tests" / "fixtures" / "pptx" / "F-A_basic_steps.pptx"
    if fixture.is_file():
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(fixture), ""))  # type: ignore[assignment]
        win.execute_command("file.attach_presentation")
        _pump(400)
        pv = win.controller.presentation.view_state()
        check(pv.deck_name.endswith(".pptx") and pv.slide_count > 0, f"attach presentation ({pv.deck_name}, {pv.slide_count} slides)")
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))  # type: ignore[assignment]
    QInputDialog.getText = staticmethod(lambda *a, **k: ("helper_smoke.py", True))  # type: ignore[assignment]
    win.execute_command("file.new_file")
    _pump(150)
    check(any(p.endswith("helper_smoke.py") for p in win.controller.tabs.order), "new source file opens a tab")
    from PySide6.QtGui import QImage, QColor
    img_path = tmp / "smoke.png"
    im = QImage(64, 48, QImage.Format.Format_RGB32)
    im.fill(QColor(30, 120, 200))
    im.save(str(img_path))
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(img_path), ""))  # type: ignore[assignment]
    win.execute_command("file.import_image")
    _pump(150)
    check(win.workbench.mode is WorkbenchMode.IMAGE and win.workbench.image_combo.count() >= 1, "import image shows it")
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))  # type: ignore[assignment]
    zip_path = tmp / "export_smoke.zip"
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(zip_path), ""))  # type: ignore[assignment]
    win.execute_command("file.export_project")
    _pump(200)
    check(zip_path.is_file() and zip_path.stat().st_size > 0, "export project zip")
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))  # type: ignore[assignment]
    win.workbench.set_mode(WorkbenchMode.CODE)

    QInputDialog.getText = staticmethod(lambda *a, **k: ("", False))  # type: ignore[assignment]

    # 10. Every command once
    skip = {"file.quit", "file.close_project", "view.stage_mode", "present.start", "present.start_current", "run.run", "run.build"}
    for spec in COMMAND_TABLE:
        if spec.id in skip:
            continue
        try:
            handled = win.execute_command(spec.id)
            _pump(20)
            if not handled:
                FAILURES.append(f"command not handled: {spec.id}")
        except Exception as exc:  # noqa: BLE001
            FAILURES.append(f"command {spec.id} raised {type(exc).__name__}: {exc}")
    # projector preset toggled twice restores, and return to Workspace after loop 10
    if win.pages.currentIndex() == 2 and hasattr(win, "ai_studio_page"):
        win.ai_studio_page.btn_back.click()
        _pump(50)
    if win.pages.currentIndex() != 1 and win.controller.projects.root is not None:
        win.pages.setCurrentIndex(1)
        _pump(50)
    if getattr(win, "_projector_active", False):
        win.execute_command("view.projector_preset")
        _pump(50)
    for key in ("benchmark", "visualizer", "lens"):
        win.workbench.close_tool_tab(key)
    win.workbench.set_mode(WorkbenchMode.CODE)
    if win.bottom_panel.is_collapsed:
        win.bottom_panel.btn_toggle.click()
        _pump(50)
    win.execute_command("view.restore_split")
    _pump(80)

    # 11. Panel presets / collapse
    bp = win.bottom_panel
    if bp.is_collapsed:
        bp.btn_toggle.click()
        _pump(50)
    bp.btn_size_max.click()
    _pump(50)
    big = win.v_splitter.sizes()[1]
    bp.btn_size_compact.click()
    _pump(50)
    small = win.v_splitter.sizes()[1]
    check(big > small, f"panel size presets change height ({big} > {small})")
    bp.btn_toggle.click()
    _pump(50)
    check(bp.is_collapsed, "panel collapses")
    bp.tab_strip.tabBarClicked.emit(1)
    _pump(50)
    check(not bp.is_collapsed, "clicking a tab re-opens the panel")

    # 12. Layout buttons
    win.btn_layout_stage.click()
    _pump(50)
    check(win.workbench.isHidden() and not win.stage.isHidden(), "Stage-only layout")
    win.btn_layout_code.click()
    _pump(50)
    check(win.stage.isHidden() and not win.workbench.isHidden(), "Workbench-only layout")
    win.btn_layout_split.click()
    _pump(50)
    check(not win.stage.isHidden() and not win.workbench.isHidden(), "Split layout")

    # 12b. Keyboard shortcuts go through the router
    win.workbench.editor.setFocus()
    _pump(30)
    QTest.keyClick(win.workbench.editor, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)
    _pump(50)
    check(win.workbench.mode is WorkbenchMode.NOTES, "Alt+2 switches to Notes")
    QTest.keyClick(QApplication.focusWidget() or win, Qt.Key.Key_1, Qt.KeyboardModifier.AltModifier)
    _pump(50)
    check(win.workbench.mode is WorkbenchMode.CODE, "Alt+1 switches back to Code")
    was = win.bottom_panel.is_collapsed
    QTest.keyClick(QApplication.focusWidget() or win, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    _pump(50)
    check(win.bottom_panel.is_collapsed != was, "Ctrl+J toggles the bottom panel")
    QTest.keyClick(QApplication.focusWidget() or win, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    _pump(50)
    win.execute_command("present.first")
    _pump(80)
    s0 = win.controller.presentation.view_state().slide_index
    QTest.keyClick(QApplication.focusWidget() or win, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
    _pump(120)
    s1 = win.controller.presentation.view_state()
    check(s1.slide_index != s0 or s1.step_index is not None, f"Alt+Right steps the deck from the editor ({s0}->{s1.slide_index})")

    # 13. Theme toggle round trip
    m0 = win.theme_manager.mode
    win.btn_theme_toggle.click()
    _pump(50)
    check(win.theme_manager.mode != m0, "theme toggle switches mode")
    win.btn_theme_toggle.click()
    _pump(50)

    # 14. Home and back
    win.btn_home_nav.click()
    _pump(50)
    check(win.pages.currentIndex() == 0, "Home button shows home")
    win.btn_home_nav.click()
    _pump(50)
    check(win.pages.currentIndex() == 1, "Back to workspace")

    win.controller.save_all()
    win._confirm_unsaved_before_close = lambda *_a, **_k: True
    win.close()
    _pump(100)
    boot.uninstall_crash_hook()

    print("DIALOGS OPENED:", ", ".join(sorted(set(DIALOGS))))
    for n in NOTES:
        print(n)
    print(f"\n{len(FAILURES)} FAILURE(S)")
    for f in FAILURES:
        print(" - " + f)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
