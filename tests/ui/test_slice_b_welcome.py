"""Slice B (spec 2.1-2.3, 4.2): welcome screen, activity rail, Machine Readiness, samples,
templates and the New Project dialog."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QFocusEvent
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from application import readiness as rd
from application.samples_and_templates import (
    SAMPLE_PROJECTS,
    TEMPLATES,
    TEMPLATE_BY_ID,
    is_sample_project_path,
    restore_missing_samples,
    seed_samples_once,
)
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.view_states import EnvironmentViewState, MathToolItem, MathToolsViewState
from core.recents import RecentEntry
from theme.tokens import ThemeTokens
from ui.home_view import HomeView, greeting_for, relative_date


def _tokens() -> ThemeTokens:
    return ThemeTokens.load(Path("design/design_tokens.json"))


@pytest.fixture
def boot(app, tmp_path, monkeypatch):
    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok))
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text(
        json.dumps({"values": {"presentation.backend_order": "outline_only", "general.detect_math_tools": False}, "version": 1}),
        encoding="utf-8",
    )
    paths = WorkspacePaths(config_dir=cfg, data_dir=tmp_path / "data", cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs")
    b = create_application([], paths=paths)
    b.window._samples_dir = lambda: tmp_path / "Samples"  # never touch the real Documents folder
    yield b
    b.window.close()
    b.uninstall_crash_hook()


# ----------------------------------------------------------------------------- pure helpers
def test_greeting_and_relative_dates() -> None:
    assert greeting_for(8) == "Good morning"
    assert greeting_for(14) == "Good afternoon"
    assert greeting_for(21) == "Good evening"
    now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    assert relative_date((now - timedelta(seconds=30)).isoformat(), now) == "Just now"
    assert relative_date((now - timedelta(minutes=20)).isoformat(), now) == "20 minutes ago"
    assert relative_date((now - timedelta(days=1)).isoformat(), now).startswith("Yesterday at ")
    assert relative_date("2026-11-06T10:00:00+00:00", now) == "6 November"
    assert relative_date("", now) == ""


def _env(ppt=True, cc=True, py=True, lo=False) -> EnvironmentViewState:
    from contracts.view_states import CompilerEnv, EnvItem, PythonEnv

    return EnvironmentViewState(
        powerpoint=EnvItem(found=ppt, version="16"),
        python=PythonEnv(found=py, version="3.13", path=r"C:\Users\someone\py\python.exe"),
        c_compiler=CompilerEnv(found=cc, name="gcc", version="14.2"),
        libreoffice=EnvItem(found=lo),
    )


def _math(pystack=True) -> MathToolsViewState:
    return MathToolsViewState(items=(MathToolItem("pystack", "Python", pystack, "3.13", "", "", ("NumPy 2",)),))


def test_readiness_dot_only_for_required_set() -> None:
    # Optional tools missing (LibreOffice, R, LaTeX) never raise the dot.
    assert not rd.needs_attention(rd.evaluate(_env(lo=False), _math(True)))
    # Pending (not yet probed) never raises it either.
    assert not rd.needs_attention(rd.evaluate(None, None))
    for kw in ({"ppt": False}, {"cc": False}, {"py": False}):
        assert rd.needs_attention(rd.evaluate(_env(**kw), _math(True))), kw
    assert rd.needs_attention(rd.evaluate(_env(), _math(False)))
    assert set(rd.REQUIRED_KEYS) == {"ppt", "cc", "py", "mathpy"}
    # Private paths are shortened.
    py_row = next(r for r in rd.evaluate(_env(), _math()) if r.key == "py")
    assert "someone" not in py_row.detail


# ----------------------------------------------------------------------------- rail
def test_rail_hover_timer_is_cancellable_and_never_reflows(app) -> None:
    home = HomeView(_tokens())
    home.resize(1366, 768)
    home.show()
    QApplication.processEvents()
    rail = home.rail
    assert rail.hover_timer.interval() == 2000
    zone_x0 = home.content_zone.mapTo(home, QPoint(0, 0)).x()
    zone_geom = home.content_zone.geometry()
    QApplication.sendEvent(rail, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
    assert rail.hover_timer.isActive() and not rail.is_expanded
    QApplication.sendEvent(rail, QEvent(QEvent.Type.Leave))
    assert not rail.hover_timer.isActive() and not rail.is_expanded  # leaving cancels at once
    rail.set_expanded(True, animate=False)
    QApplication.processEvents()
    assert rail.width() == rail.expanded_w
    assert home.content_zone.mapTo(home, QPoint(0, 0)).x() > (
        zone_x0 + (rail.expanded_w - rail.collapsed_w) - 12
    )
    rail.set_expanded(False, animate=False)
    QApplication.processEvents()
    assert rail.width() == rail.collapsed_w
    assert home.content_zone.mapTo(home, QPoint(0, 0)).x() == zone_x0
    home.close()


def test_rail_keyboard_focus_expands_at_once_and_esc_collapses(app) -> None:
    home = HomeView(_tokens())
    home.show()
    item = home.rail.items["home"]
    QApplication.sendEvent(item, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
    assert home.rail.is_expanded and not home.rail.hover_timer.isActive()
    from PySide6.QtGui import QKeyEvent

    QApplication.sendEvent(item, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert not home.rail.is_expanded
    home.close()


def test_rail_order_and_readiness_above_about(app) -> None:
    home = HomeView(_tokens())
    keys = list(home.rail.items)
    assert keys == ["home", "new", "open", "settings", "extensions", "help", "readiness", "about"]
    home.close()


def test_readiness_popover_anchored_and_double_click_outside_closes(app) -> None:
    home = HomeView(_tokens())
    home.resize(1200, 800)
    home.show()
    home.set_environment(_env(cc=False))
    assert home.rail.items["readiness"].attention
    assert "needs attention" in home.rail.items["readiness"].accessibleName()
    home.toggle_readiness_popover()
    pop = home.readiness_popover
    assert pop.isVisible()
    far = pop.frameGeometry().bottomRight() + QPoint(200, 200)
    assert not pop.handle_outside_mouse_event(QEvent.Type.MouseButtonPress, far)  # single click: stays
    assert pop.isVisible()
    assert pop.handle_outside_mouse_event(QEvent.Type.MouseButtonDblClick, far)
    assert pop._closing or not pop.isVisible()
    if pop._closing:
        import time
        from PySide6.QtTest import QTest

        end = time.monotonic() + 1.0
        while pop._closing and time.monotonic() < end:
            QTest.qWait(20)
            QApplication.processEvents()
    assert not pop.isVisible()
    # Re-check that passes clears the dot.
    home.set_environment(_env())
    home.set_math_tools(_math(True))
    assert not home.rail.items["readiness"].attention
    home.close()


# ----------------------------------------------------------------------------- welcome page
def test_welcome_hides_menu_and_status_bar_and_removes_old_widgets(boot) -> None:
    w = boot.window
    w.show()
    QApplication.processEvents()
    assert w.pages.currentIndex() == 0
    assert not w.menuBar().isVisible() and not w.statusBar().isVisible()
    home = w.home_view
    # The old hero tiles, readiness card and shortcut strip are gone.
    assert not hasattr(home, "hero_canvas")
    from PySide6.QtWidgets import QLabel

    assert not [lbl for lbl in home.findChildren(QLabel) if lbl.objectName() == "kbd"]
    # New row: Blank, Import right after it, then templates; More templates opens the gallery.
    titles = [c.text() for c in home.new_cards]
    assert titles[:2] == ["Blank Project", "Import Project"] and 4 <= len(titles) - 2 <= 6
    home.btn_more_templates.click()
    assert home.pages.currentIndex() == home.PAGE_TEMPLATES
    assert len(home.template_cards) >= 9
    home.show_home_page()


def test_projects_list_filters_pin_and_search(app) -> None:
    home = HomeView(_tokens())
    now = datetime.now(timezone.utc).isoformat()
    home.set_recents([
        RecentEntry("C:/p/a", "Alpha", now),
        RecentEntry("C:/p/b", "Beta", now),
        RecentEntry("C:/s/sorting", "Sorting Showdown", now),
    ])
    home.set_sample_paths(["C:/s/sorting"])
    home.set_pinned(["C:/p/b"])
    assert home.visible_project_paths()[0] == "C:/p/b"  # pinned lead
    home.set_filter("pinned")
    assert home.visible_project_paths() == ["C:/p/b"]
    home.set_filter("samples")
    assert home.visible_project_paths() == ["C:/s/sorting"]
    home.set_filter("recent")
    home.search_edit.setText("alp")
    assert home.visible_project_paths() == ["C:/p/a"]
    labels = [label for label, _fn in home.project_menu_actions("C:/p/a")]
    assert labels == ["Open", "Reveal in Explorer", "Copy path", "Pin", "Remove from list"]
    home.close()


# ----------------------------------------------------------------------------- samples & templates
def test_samples_seed_once_never_recreate_and_restore_only_missing(boot, tmp_path) -> None:
    ctrl = boot.controller
    samples = tmp_path / "Samples"
    created = seed_samples_once(ctrl, samples)
    assert len(created) == 3 and all(is_sample_project_path(p) for p in created)
    for info, root in zip(SAMPLE_PROJECTS, created):
        assert (root / info.primary_file).is_file()
        res = ctrl.open_project(root)  # every sample opens
        assert ctrl.projects.root == root and res is not None
        manifest = json.loads((root / "project.pw.json").read_text(encoding="utf-8"))
        for ref in manifest.get("references", []):  # every internal reference resolves
            assert (root / ref["path"]).is_file()
        ctrl.close_project()
    import shutil

    shutil.rmtree(samples / SAMPLE_PROJECTS[1].folder_name)
    assert seed_samples_once(ctrl, samples) == []  # deleted sample is never re-created
    main_c = samples / SAMPLE_PROJECTS[0].folder_name / "src" / "main.c"
    main_c.write_text("// my edits\n", encoding="utf-8")
    restored = restore_missing_samples(ctrl, samples)
    assert [p.name for p in restored] == [SAMPLE_PROJECTS[1].folder_name]
    assert main_c.read_text(encoding="utf-8") == "// my edits\n"  # never overwritten


@pytest.mark.parametrize("template_id", [t.id for t in TEMPLATES])
def test_each_template_creates_a_valid_project(boot, tmp_path, template_id) -> None:
    from application.samples_and_templates import materialize_template
    from contracts.commands import ProjectSpec

    ctrl = boot.controller
    t = TEMPLATE_BY_ID[template_id]
    ctrl.create_project(ProjectSpec(name=t.suggested_name, location=str(tmp_path), presentation_path=None,
                                    presentation_mode="copy", workspace_type=t.workspace_type, language=t.language))
    materialize_template(ctrl, template_id)
    root = ctrl.projects.root
    assert root is not None and (root / "project.pw.json").is_file()
    ctrl.close_project()
    res = ctrl.open_project(root)  # it reopens cleanly
    assert res is not None
    ctrl.close_project()


def test_at_least_eight_templates_with_thumbnails() -> None:
    assert len([t for t in TEMPLATES if t.id != "blank"]) >= 8
    assert all(t.motif for t in TEMPLATES)


# ----------------------------------------------------------------------------- New Project dialog
def test_new_project_path_line_matches_created_project(app, tmp_path) -> None:
    from ui.dialogs.new_project_wizard import NewProjectDialog

    dlg = NewProjectDialog(default_parent_dir=tmp_path)
    dlg.name_edit.setText("Lecture_07")
    assert dlg.resolved_path == str(tmp_path / "Lecture_07")
    assert dlg.lbl_resolved_path.toolTip() == str(tmp_path / "Lecture_07")
    (tmp_path / "Taken").mkdir()
    dlg.name_edit.setText("Taken")
    assert not dlg.btn_ok.isEnabled() and "already exists" in dlg.lbl_resolved_path.toolTip()
    dlg.name_edit.setText("Lecture_07")
    dlg._on_accept()
    spec = dlg.project_spec
    assert spec is not None and str(Path(spec.location) / spec.name) == dlg.resolved_path
    # A second click while creating does nothing (no double submission).
    dlg._result_spec = None
    dlg._on_accept()
    assert dlg.project_spec is None


def test_new_project_dialog_fits_small_screens_and_template_preselects(app, tmp_path) -> None:
    from ui.dialogs.new_project_wizard import NewProjectDialog

    t = TEMPLATE_BY_ID["maths_chalk_talk"]
    dlg = NewProjectDialog(default_parent_dir=tmp_path, template=t)
    assert dlg.minimumWidth() <= 911 and dlg.minimumHeight() <= 512  # 1366x768 at 150%
    dlg.resize(911, 512)
    dlg.show()
    QApplication.processEvents()
    ok_rect = dlg.btn_ok.mapTo(dlg, QPoint(0, 0))
    assert 0 <= ok_rect.y() and ok_rect.y() + dlg.btn_ok.height() <= dlg.height()  # footer visible
    assert dlg.workspace_type_id == t.workspace_type and dlg.template_id == "maths_chalk_talk"
    assert dlg.name_edit.text() == t.suggested_name
    dlg.close()


def _form_fits_width(dlg) -> bool:
    # The form is laid out for at least FORM_MIN_WIDTH; narrower, its cards and fields get cut off.
    return dlg.form_scroll.viewport().width() >= dlg.FORM_MIN_WIDTH


@pytest.mark.parametrize("size", [(856, 460), (911, 512)])
def test_new_project_form_is_not_cut_off_at_150_percent(app, tmp_path, size) -> None:
    """1366x768 at 150%: the showcase column gives way so the form is not clipped on the right."""
    from ui.dialogs.new_project_wizard import NewProjectDialog

    dlg = NewProjectDialog(default_parent_dir=tmp_path)
    dlg.show()
    dlg.resize(*size)
    QApplication.processEvents()
    assert not dlg.showcase.isVisible()
    assert _form_fits_width(dlg)
    dlg.resize(dlg.showcase.minimumWidth() + dlg._form_width(), 636)  # a roomy screen keeps the showcase
    QApplication.processEvents()
    assert dlg.showcase.isVisible() and _form_fits_width(dlg)
    dlg.close()


def test_main_window_minimum_size_fits_a_small_screen(boot) -> None:
    """1366x768 at 150% leaves 911x~480 logical: the window must be able to fit it."""
    from PySide6.QtCore import QRect

    w = boot.window

    class _FakeScreen:
        def __init__(self, rect: QRect) -> None:
            self._rect = rect

        def availableGeometry(self) -> QRect:  # noqa: N802
            return self._rect

    w.screen = lambda: _FakeScreen(QRect(0, 0, 911, 472))
    w._fit_minimum_size_to_screen()
    assert w.minimumWidth() <= 911 and w.minimumHeight() <= 472
    w.screen = lambda: _FakeScreen(QRect(0, 0, 1920, 1040))
    w._fit_minimum_size_to_screen()
    assert (w.minimumWidth(), w.minimumHeight()) == w.PREFERRED_MINIMUM_SIZE


# ----------------------------------------------------------------------------- commands
def test_new_welcome_commands(boot) -> None:
    w = boot.window
    w.show()
    assert w.execute_command("file.new_from_template")
    assert w.home_view.pages.currentIndex() == w.home_view.PAGE_TEMPLATES
    assert w.execute_command("tools.environment")
    assert w.home_view.pages.currentIndex() == w.home_view.PAGE_DETAILS  # a page, not a popup
    assert w.execute_command("help.restore_samples")
    assert len([e for e in boot.controller.recent_projects() if is_sample_project_path(e.path)]) == 3
    assert w.execute_command("tools.machine_readiness")
    assert w.home_view.readiness_popover.isVisible()
    w.home_view.readiness_popover.close_popover()
