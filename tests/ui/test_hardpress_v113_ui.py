"""Regression tests for the v1.1.3 hard-press findings that need the real main window."""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication


# --- HPB-007: Focus Tip, then the projector, then quit -> native crash -----------------------


def test_hpb007_focus_tip_then_projector_then_quit_exits_cleanly(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script = (
        "import json, sys\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        "from PySide6.QtWidgets import QApplication\n"
        "from application.workspace_controller import WorkspacePaths\n"
        "from bootstrap import create_application\n"
        f"d = Path({str(tmp_path)!r})\n"
        "cfg = d / 'cfg'\n"
        "cfg.mkdir(parents=True, exist_ok=True)\n"
        "(cfg / 'settings.json').write_text(json.dumps({'values': {'presentation.backend_order': "
        "'outline_only', 'general.detect_math_tools': False}, 'version': 1}))\n"
        "boot = create_application([], paths=WorkspacePaths(cfg, d / 'd', d / 'k', d / 'l'))\n"
        "w = boot.window\n"
        "w.show(); QApplication.processEvents()\n"
        "w.home_view.btn_sample.click(); QApplication.processEvents()\n"
        "w.execute_command('help.focus_tip'); QApplication.processEvents()\n"
        "w.execute_command('projector.next_source'); QApplication.processEvents()\n"
        "w.close(); boot.uninstall_crash_hook(); QApplication.processEvents()\n"
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    proc = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True,
                          timeout=90)
    assert proc.returncode == 0, f"exit code {proc.returncode}: {proc.stderr[-2000:]}"


def test_hpb007_focus_tip_shows_on_the_stage_window(teacher_win) -> None:
    from application.focus_tip import SETTING

    w = teacher_win
    w.controller.settings.set(SETTING, False)
    w.focus_tip.show_now()
    assert w.focus_tip.banner.parentWidget() is w
    assert w.focus_tip.maybe_show(host=w.stage_mode_window)
    stage_banner = w.focus_tip._banner_for(w.stage_mode_window)
    assert stage_banner is w.focus_tip.banner
    assert stage_banner.parentWidget() is w
    assert w.focus_tip.banner.parentWidget() is w, "the main window's banner never moves onto the projector stage"


# --- HP-007: the crash dialog copies unsaved work first, then says so -----------------------


def test_hp007_crash_dialog_flushes_unsaved_work_before_promising_it(teacher_win, tmp_path) -> None:
    from contracts.commands import ProjectSpec

    w = teacher_win
    c = w.controller
    c.create_project(ProjectSpec(name="CrashProj", location=str(tmp_path), language="python"))
    rel = "src/main.py"
    c.open_file(rel)
    c.update_buffer(rel, "print('typed one second before the crash')\n")
    # The autosave debounce has not fired yet: nothing is in the recovery folder.
    try:
        raise RuntimeError("simulated bug in a Qt slot")
    except RuntimeError:
        sys.excepthook(*sys.exc_info())
    crash = [s for s in w._seen if s.startswith("critical:")]
    assert crash and "copied to the recovery folder" in crash[-1], w._seen
    journal = c._autosave._journal
    latest = journal.latest(rel)
    assert latest is not None
    assert journal.read_snapshot(latest) == "print('typed one second before the crash')\n"


# --- HPB-004 / HP-008: theme toggle with a read-only settings.json --------------------------


def test_hpb004_read_only_settings_theme_toggle_shows_message_not_crash(teacher_win, error_logs) -> None:
    w = teacher_win
    settings_path = w.controller.config_dir / "settings.json"
    before = w.controller.settings.get("appearance.theme")
    os.chmod(settings_path, stat.S_IREAD)
    try:
        w.btn_theme_toggle.click()
        QApplication.processEvents()
    finally:
        os.chmod(settings_path, stat.S_IWRITE | stat.S_IREAD)
    assert not error_logs, error_logs
    assert not any(s.startswith("critical:") for s in w._seen)
    assert any(s.startswith("toast:") and "not changed" in s for s in w._seen), w._seen
    assert w.controller.settings.get("appearance.theme") == before


# --- HP-002b / HPB-020: Stage preference with monitors that share a name ----------------------


class _Sig:
    def connect(self, *_a, **_k) -> None:
        pass


class _FakeScreen:
    def __init__(self, name: str, rect) -> None:
        self._name, self._rect = name, rect
        self.logicalDotsPerInchChanged = _Sig()
        self.geometryChanged = _Sig()

    def name(self) -> str:
        return self._name

    def geometry(self):
        return self._rect

    def availableGeometry(self):
        return self._rect

    def devicePixelRatio(self) -> float:
        return 1.0


def test_hp002b_stage_goes_to_the_projector_when_names_are_shared(app, monkeypatch) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication

    from ui.display_manager import DisplayManager

    laptop = _FakeScreen("Generic PnP Monitor", QRect(0, 0, 1920, 1080))
    projector = _FakeScreen("Generic PnP Monitor", QRect(1920, 0, 1280, 720))
    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: [laptop, projector]))
    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: laptop))
    dm = DisplayManager()
    assert dm.select_stage_screen(preferred_name="Generic PnP Monitor", stage_on_external=True) is projector
    assert dm.select_stage_screen(preferred_name="Generic PnP Monitor", stage_on_external=False) is laptop
    # A unique name still wins outright.
    projector._name = "Epson"
    assert dm.select_stage_screen(preferred_name="Epson", stage_on_external=False) is projector


# --- HPB-002: a read-only project.pw.json -------------------------------------------------------


def test_hpb002_read_only_project_file_opens_read_only_with_a_reason(teacher_win, tmp_path) -> None:
    from contracts.commands import ProjectSpec

    w = teacher_win
    w.controller.create_project(ProjectSpec(name="ROManifest", location=str(tmp_path), language="python"))
    proot = w.controller.projects.root
    w._close_current_project()
    QApplication.processEvents()
    manifest = proot / "project.pw.json"
    os.chmod(manifest, stat.S_IREAD)
    try:
        w._open_project_folder(proot)
        QApplication.processEvents()
        projects = w.controller.projects
        assert projects.root == proot
        assert projects.read_only is True
        assert "project.pw.json" in (projects.view_state().read_only_reason or "")
        assert w.pages.currentIndex() == 1
        assert not any("Cannot Open Project" in s for s in w._seen), w._seen
    finally:
        os.chmod(manifest, stat.S_IWRITE | stat.S_IREAD)


# --- HPB-006: the project folder disappears while open -----------------------------------------


def test_hpb006_save_after_project_folder_moved_fails_plainly_and_makes_no_ghost(teacher_win, tmp_path) -> None:
    from contracts.commands import ProjectSpec

    c = teacher_win.controller
    c.create_project(ProjectSpec(name="VanishProj", location=str(tmp_path), language="python"))
    proot = c.projects.root
    c.open_file("src/main.py")
    c.update_buffer("src/main.py", "print('edited after vanish')\n")
    proot.rename(tmp_path / "VanishProj_Moved")

    assert c.save_file("src/main.py") is False
    assert "moved, renamed or deleted" in c.last_save_error()
    assert c.flush_recovery_snapshots() is False
    assert not proot.exists(), "no empty ghost folder is recreated at the old path"


# --- HP-016 / HPB-005: the Find in Project dialog says when it stopped early -----------------------


def test_hp016_find_dialog_says_when_results_are_cut_off(app, tmp_path) -> None:
    from application.find_in_project import search_project
    from ui.dialogs.system_dialogs import FindInProjectDialog

    root = tmp_path / "proj"
    root.mkdir()
    for i in range(30):
        (root / f"f{i:03d}.py").write_text("needle\n" * 3 if i != 29 else "late needle\n", encoding="utf-8")

    dlg = FindInProjectDialog(lambda q, cs, ww: search_project(root, q, max_hits=10))
    dlg.query_edit.setText("needle")
    dlg.run_search()
    assert dlg.table.rowCount() == 10
    assert "first 10 matches; there are more" in dlg.lbl_summary.text()

    dlg2 = FindInProjectDialog(lambda q, cs, ww: search_project(root, q, max_files=20))
    dlg2.query_edit.setText("late")
    dlg2.run_search()
    assert "first 20 files" in dlg2.lbl_summary.text() and "may be missing" in dlg2.lbl_summary.text()

    dlg3 = FindInProjectDialog(lambda q, cs, ww: search_project(root, q))
    dlg3.query_edit.setText("late")
    dlg3.run_search()
    assert dlg3.lbl_summary.text() == "1 match(es) found."
    for d in (dlg, dlg2, dlg3):
        d.close()


# --- HPB-017: one 250 KB line froze the window while it was coloured -------------------------------


def test_hpb017_very_long_line_is_left_plain_and_later_lines_are_coloured(app) -> None:
    from domain.language_profile import PYTHON_PROFILE
    from ui.widgets.code_editor import CodeEditor

    ed = CodeEditor(PYTHON_PROFILE)
    try:
        ed.setPlainText("x = " + ("a+" * 125_000) + "1\nif True:\n    pass\n")
        QApplication.processEvents()
        doc = ed.document()
        long_block, next_block = doc.findBlockByNumber(0), doc.findBlockByNumber(1)
        assert len(long_block.text()) > 200_000
        assert list(long_block.layout().formats()) == [], "the long line is not coloured token by token"
        assert list(next_block.layout().formats()), "the lines after it are still coloured"
    finally:
        ed.deleteLater()
        QApplication.processEvents()


# --- HPB-021: overlay geometry on a mixed-DPI desktop (200 % laptop + 100 % projector) -------------


class _DpiScreen(_FakeScreen):
    def __init__(self, name: str, rect, dpr: float) -> None:
        super().__init__(name, rect)
        self._dpr = dpr

    def devicePixelRatio(self) -> float:
        return self._dpr


def test_hpb021_qt_path_picks_the_screen_holding_the_physical_rect(app, monkeypatch) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication

    import ui.overlays.stage_overlay_window as sow

    s0 = _DpiScreen("Laptop", QRect(0, 0, 960, 540), 2.0)
    s1 = _DpiScreen("Projector", QRect(960, 0, 1920, 1080), 1.0)
    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: [s0, s1]))
    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: s0))
    monkeypatch.setattr(sow.sys, "platform", "linux")
    r = sow._physical_to_logical_rect((0, 0, 1920, 1080))
    assert (r.width(), r.height()) == (960, 540)


def _patch_win32_monitors(monkeypatch, phys: dict) -> None:
    import ctypes

    def fake_mfp(pt, _flags):
        x, y = int(pt.x), int(pt.y)
        for idx, (px, py, pw, ph) in phys.items():
            if px <= x < px + pw and py <= y < py + ph:
                return idx
        return 1

    def fake_gmi(hmon, lpmi):
        px, py, pw, ph = phys[int(hmon)]
        mi = ctypes.cast(lpmi, ctypes.POINTER(ctypes.c_long))
        mi[1], mi[2], mi[3], mi[4] = px, py, px + pw, py + ph
        mi[5], mi[6], mi[7], mi[8] = px, py, px + pw, py + ph
        return 1

    user32 = ctypes.windll.user32
    monkeypatch.setattr(user32, "MonitorFromPoint", fake_mfp)
    monkeypatch.setattr(user32, "GetMonitorInfoW", fake_gmi)


@pytest.mark.skipif(sys.platform != "win32", reason="the Win32 monitor path only runs on Windows")
@pytest.mark.parametrize("projector_logical_x", [1920, 3840])  # contiguous layout, Qt 6 native origin
def test_hpb021_win32_path_maps_the_100_percent_projector_at_full_size(app, monkeypatch, projector_logical_x) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication

    from ui.overlays.stage_overlay_window import _physical_to_logical_rect

    s0 = _DpiScreen("Laptop", QRect(0, 0, 1920, 1080), 2.0)
    s1 = _DpiScreen("Projector", QRect(projector_logical_x, 0, 1280, 720), 1.0)
    _patch_win32_monitors(monkeypatch, {1: (0, 0, 3840, 2160), 2: (3840, 0, 1280, 720)})
    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: [s0, s1]))
    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: s0))
    r = _physical_to_logical_rect((3840, 0, 1280, 720))
    assert (r.x(), r.width(), r.height()) == (projector_logical_x, 1280, 720)
    laptop = _physical_to_logical_rect((0, 0, 3840, 2160))
    assert (laptop.width(), laptop.height()) == (1920, 1080)


# --- HP-012 (not a bug): PageDown drives a running show even from the code editor ------------------


def test_hp012_pagedown_from_the_code_editor_advances_a_running_show(teacher_win) -> None:
    import time

    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    w = teacher_win

    def pump(ms: int) -> None:
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.01)

    w.btn_present.click()
    for _ in range(120):
        pump(50)
        if w.controller.presentation.view_state().session_state.value == "running":
            break
    before = w.controller.presentation.view_state()
    w.presenter.set_mode("app")
    w.activateWindow()
    pump(50)
    ed = w.workbench.editor
    ed.setFocus()
    pump(100)
    assert QApplication.focusWidget() is ed
    QApplication.sendEvent(ed, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_PageDown, Qt.KeyboardModifier.NoModifier, ""))
    pump(300)
    after = w.controller.presentation.view_state()
    assert (after.slide_index, after.step_index) != (before.slide_index, before.step_index)


# --- HP-022: renaming the open project folder never makes a phantom copy --------------------------


def test_hp022_save_after_folder_rename_says_so_and_keeps_the_edit(teacher_win) -> None:
    import shutil

    c = teacher_win.controller
    key = "src/main.c"
    c.open_file(key, activate=True)
    QApplication.processEvents()
    old_root = c.projects.root
    new_root = old_root.parent / (old_root.name + "_renamed")
    shutil.move(str(old_root), str(new_root))

    teacher_win.workbench.editor.setPlainText("// saved after the folder was renamed\n")
    QApplication.processEvents()
    assert c.save_active_file() is False
    QApplication.processEvents()
    assert not old_root.exists(), "the old folder must not be recreated"
    assert c.tabs.is_dirty(key), "the edit stays unsaved in the tab"
    assert "renamed" in c.last_save_error()


# --- HP-021: a file another program holds open fails fast instead of freezing the window ----------


def test_hp021_locked_file_save_fails_fast_and_plainly(teacher_win) -> None:
    import time

    c = teacher_win.controller
    key = "src/main.c"
    c.open_file(key, activate=True)
    QApplication.processEvents()
    target = c.projects.root / key
    teacher_win.workbench.editor.setPlainText("int main(void){return 1;}\n")
    QApplication.processEvents()
    with open(target, "r+b"):  # another program has the file open (OneDrive / antivirus)
        t0 = time.perf_counter()
        ok = c.save_file(key)
        took = time.perf_counter() - t0
    assert ok is False
    assert "another program" in (c.last_save_error() or "")
    assert took < 0.5, f"the window was blocked for {took:.2f}s"
    assert c.save_file(key) is True, "once the other program lets go, saving works"
