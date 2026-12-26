#!/usr/bin/env python3
"""Render real PySide6 UI screenshots across Light/Dark themes and screen sizes."""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from PySide6.QtCore import QEvent, QEventLoop, QObject, QPointF, QRect, Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import AnnotationTool, WorkbenchMode
from ui.dialogs import ExtensionsDialog, FirstRunNoticeDialog, NewProjectDialog, SettingsDialog


def _flush() -> None:
    for _ in range(4):
        QApplication.processEvents()


def capture_all(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []

    with tempfile.TemporaryDirectory(prefix="pw_shots_", ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        ws_paths = WorkspacePaths(
            config_dir=base / "cfg",
            data_dir=base / "data",
            cache_dir=base / "cache",
            log_dir=base / "logs",
        )
        boot = create_application([], paths=ws_paths, run_com_probe=False)
        win = boot.window
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        try:
            # 1. Home Screen (Dark & Light, 1366x768)
            win.resize(1366, 768)
            boot.controller.settings.set("appearance.theme", "dark")
            win._apply_all_settings_and_theme()
            win.show()
            _flush()
            p1 = out_dir / "01_home_dark_1366x768.png"
            win.grab().save(str(p1), "PNG")
            saved.append(p1)

            boot.controller.settings.set("appearance.theme", "light")
            win._apply_all_settings_and_theme()
            _flush()
            p2 = out_dir / "02_home_light_1366x768.png"
            win.grab().save(str(p2), "PNG")
            saved.append(p2)

            # 1b/c/d. Onboarding: New Project Dialog (Dark & Light) & First-Run Welcome
            boot.controller.settings.set("appearance.theme", "dark")
            win._apply_all_settings_and_theme()
            _flush()
            np_dark = NewProjectDialog(
                default_parent_dir=base / "Projects",
                default_link_or_copy="link",
                cpp_available=True,
                parent=win,
            )
            np_dark.name_edit.setText("Sorting_Algorithms_Week03")
            np_dark.deck_edit.setText(str(base / "Sorting_Slides.pptx"))
            np_dark.ref_edit.setText(str(base / "sort_ref.c"))
            np_dark.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            np_dark.show()
            _flush()
            p1b = out_dir / "01b_new_project_dark.png"
            np_dark.grab().save(str(p1b), "PNG")
            saved.append(p1b)
            np_dark.close()

            fr_dlg = FirstRunNoticeDialog(boot.controller.environment_view(), parent=win)
            fr_dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            fr_dlg.show()
            _flush()
            p1d = out_dir / "01d_first_run_welcome_dark.png"
            fr_dlg.grab().save(str(p1d), "PNG")
            saved.append(p1d)
            fr_dlg.close()

            boot.controller.settings.set("appearance.theme", "light")
            win._apply_all_settings_and_theme()
            _flush()
            np_light = NewProjectDialog(
                default_parent_dir=base / "Projects",
                default_link_or_copy="copy",
                cpp_available=True,
                parent=win,
            )
            np_light.name_edit.setText("Sorting_Algorithms_Week03")
            np_light.deck_edit.setText(str(base / "Sorting_Slides.pptx"))
            np_light._select_language("python")
            np_light.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            np_light.show()
            _flush()
            p1c = out_dir / "01c_new_project_light.png"
            np_light.grab().save(str(p1c), "PNG")
            saved.append(p1c)
            np_light.close()

            # 2. Sample Project Workspace — Dark 1366x768 (Code + Slide Stage + Problems)
            boot.controller.settings.set("appearance.theme", "dark")
            win._apply_all_settings_and_theme()
            win.home_view.btn_sample.click()
            _flush()
            win.bottom_panel.select_tab("problems")
            _flush()
            p3 = out_dir / "03_workspace_code_stage_dark_1366x768.png"
            win.grab().save(str(p3), "PNG")
            saved.append(p3)

            # 3. Minimum 1024x640 Light mode with Projector Preset check
            win.resize(1024, 640)
            boot.controller.settings.set("appearance.theme", "light")
            win._apply_all_settings_and_theme()
            _flush()
            p4 = out_dir / "04_workspace_light_1024x640.png"
            win.grab().save(str(p4), "PNG")
            saved.append(p4)

            # 4. Spotlight + Annotation Palette active over Stage (Dark 1366x768)
            win.resize(1366, 768)
            boot.controller.settings.set("appearance.theme", "dark")
            win._apply_all_settings_and_theme()
            win.stage.stage_overlay.set_spotlight_active(
                True,
                initial_point=(260.0, 180.0),
                pointer_inside=True,
            )
            win.stage.stage_overlay.toggle_spotlight_pin()
            win.stage.palette_overlay.show()
            win.stage.palette_overlay.raise_()
            win.stage.stage_overlay.update()
            win.stage.palette_overlay.btn_spot_opts.setChecked(True)
            win.stage.palette_overlay.adjustSize()
            _flush()
            p5 = out_dir / "05_spotlight_stage_dark_1366x768.png"
            win.grab().save(str(p5), "PNG")
            saved.append(p5)
            win.stage.btn_spot.setChecked(False)

            # 5. Whiteboard Mode + Benchmark Results (Demo all_ok)
            win.workbench.set_mode(WorkbenchMode.BOARD)
            win.workbench.whiteboard.set_tool("pen")
            _flush()
            p6 = out_dir / "06_whiteboard_and_stage.png"
            win.grab().save(str(p6), "PNG")
            saved.append(p6)

            # 6. Settings & Classroom Extensions dialogs
            s_dlg = SettingsDialog(boot.controller.settings, parent=win)
            s_dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            s_dlg.show()
            _flush()
            p7 = out_dir / "07_settings_dialog.png"
            s_dlg.grab().save(str(p7), "PNG")
            saved.append(p7)
            s_dlg.close()

            e_dlg = ExtensionsDialog(boot.controller.extensions, parent=win)
            e_dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            e_dlg.show()
            _flush()
            p8 = out_dir / "08_extensions_dialog.png"
            e_dlg.grab().save(str(p8), "PNG")
            saved.append(p8)
            e_dlg.close()
        finally:
            win.close()
            boot.uninstall_crash_hook()

    # 7. Demo scenario all_ok (Benchmark Results tab)
    with tempfile.TemporaryDirectory(prefix="pw_demo_shot_", ignore_cleanup_errors=True) as tmp2:
        b2 = Path(tmp2)
        ws2 = WorkspacePaths(b2 / "cfg", b2 / "data", b2 / "cache", b2 / "logs")
        boot2 = create_application(["--demo=all_ok"], paths=ws2)
        try:
            boot2.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            boot2.window.resize(1366, 768)
            boot2.controller.settings.set("appearance.theme", "dark")
            boot2.window._apply_all_settings_and_theme()
            boot2.window.bottom_panel.select_tab("benchmark")
            boot2.window.show()
            _flush()
            p9 = out_dir / "09_demo_benchmark_results.png"
            boot2.window.grab().save(str(p9), "PNG")
            saved.append(p9)
        finally:
            boot2.window.close()
            boot2.uninstall_crash_hook()

    return saved


class _OffScreen(QObject):
    """Keep every window the app opens off the real screen while it is being pictured."""

    def eventFilter(self, obj, event):  # noqa: N802 (Qt name)
        if event.type() == QEvent.Type.Polish and isinstance(obj, QWidget) and obj.isWindow():
            obj.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        return False


# Windows opened by a command, by picture name. The app's own command opens each one.
COMMAND_WINDOWS: tuple[tuple[str, str], ...] = (
    ("settings", "file.settings"),
    ("new_project", "file.new_project"),
    ("shortcut_editor", "view.keyboard_shortcuts"),
    ("help", "help.help"),
    ("about", "help.about"),
    ("updates", "help.check_updates"),
    ("readiness", "tools.machine_readiness"),
    ("compiler", "run.select_toolchain"),
    ("problem_report", "tools.diagnostic_report"),
    ("extensions", "tools.extensions"),
    ("language_services", "tools.language_services"),
    ("lesson_pack", "file.export_lesson"),
    ("benchmark_setup", "tools.benchmark"),
    ("rehearsal_check", "tools.preflight"),
    ("clip_studio", "tools.clip_studio"),
    ("skills", "tools.skill_studio"),
    ("equation", "edit.insert_equation"),
    ("equation_history", "notes.equation_history"),
    ("formula_import", "edit.formula_from_image"),
    ("math_ink", "edit.math_ink"),
    ("find_in_project", "edit.find_in_project"),
    ("go_to_slide", "present.goto"),
    ("search_everything", "view.command_palette"),
    ("poll", "share.poll"),
    ("student_work", "share.submissions"),
    ("quiz", "share.quiz"),
    ("replay", "session.replay"),
)


def show_slide_pictures(win, folder: Path, current: int = 2) -> None:
    """Give the window a deck made of the pictures in ``folder`` (1.png, 2.png, ...), and a cue,
    so slides can be pictured without starting PowerPoint."""
    from dataclasses import replace

    from contracts.enums import BackendMode, SessionState
    from contracts.view_states import SlideSummary, TimerState
    from domain.cues import Cue, CueKind

    pictures = sorted(folder.glob("*.png"), key=lambda p: int(p.stem))
    slides = tuple(SlideSummary(i, f"Slide {i}", thumbnail_path=str(p)) for i, p in enumerate(pictures, 1))
    state = replace(
        win.controller.presentation.view_state(), backend_mode=BackendMode.COM_LIVE,
        session_state=SessionState.READY, slides=slides, slide_count=len(slides), slide_index=current,
        current_still_path=str(pictures[current - 1]), badges=(), error=None, timer=TimerState(elapsed_s=760),
    )
    win.controller.cues.add(Cue(id="run", slide=current, kind=CueKind.RUN_FILE, file="src/main.c"))
    win._on_presentation_state(state)
    win._last_presentation_state = state
    getattr(win, "slide_light", None) and win.slide_light.finish()


PRESENTING = ("presenter_view", "presenting_whole_app", "presenting_code_only", "projector")


def capture_presenting(win, wanted, save, wait, size: tuple[int, int]) -> None:
    """The lecturer's three screens during a show, with a made-up projector beside the laptop."""
    from application.presenter_view import ScreenInfo
    from contracts.enums import SessionState
    from contracts.view_states import TimerState
    from ui import presenter_window as pw

    pres = win.controller.presentation
    state = replace_state(win, session_state=SessionState.RUNNING, timer=TimerState(running=True, elapsed_s=760, target_s=3000))
    pres.view_state = lambda: state
    laptop = ScreenInfo("laptop", True, (0, 0, *size))
    projector = ScreenInfo("proj", False, (size[0], 0, 1920, 1080))
    win.workbench.notes_view.set_text("## Slide 2\nAsk: \u201cHow many passes until this list is sorted?\u201d\n\n"
                                      "Give them 30 seconds, then run main.c and point at the swap counter. Most will guess n.\n")
    coord = pw.PresenterCoordinator(win, screens=lambda: [laptop, projector], stage_screen=lambda: "proj",
                                    output_names=lambda: {"proj": "HDMI-1"})
    win.presenter = coord
    win.cue_ui._host = lambda: win.stage  # the made-up projector is really this same screen
    win.stage_mode_window.enter_on_geometry(QRect(size[0], 0, 1920, 1080))
    win._on_presentation_state(state)
    win.controller.cues.observe(2, 0, running=True)
    coord._on_state(state)
    wait(700)
    if wanted("presenter_view"):
        save(coord.view, "presenter_view")
    if wanted("projector"):
        save(win.stage_mode_window, "projector")
    for name, mode in (("presenting_whole_app", pw.APP), ("presenting_code_only", pw.CODE)):
        if wanted(name):
            coord.set_mode(mode)
            wait(500)
            win.toast.hide()
            save(win, name)
            if hasattr(coord, "control_bar"):  # 2.9.0: a small window of its own
                save(coord.control_bar, name + "_bar")
    coord.set_mode(pw.SLIDES)
    win.stage_mode_window.close()


def capture_show_windows(win, wanted, save, wait, open_and_save, size: tuple[int, int]) -> None:
    """The small windows around a show, and the controls over a projector on this same screen."""
    from contracts.enums import SessionState
    from domain.cues import Cue, CueKind

    cues = win.controller.cues
    if not cues.cues:
        cues.add(Cue(id="run", slide=2, kind=CueKind.RUN_FILE, file="src/main.c"))
    cues.update(Cue(id="run", slide=2, build_step=2, kind=CueKind.RUN_FILE, file="src/main.c", label="Run it"))
    cues.add(Cue(id="open", slide=3, kind=CueKind.OPEN_FILE, file="src/main.c", line_start=12))
    cues.add(Cue(id="gone", slide=3, kind=CueKind.OPEN_FILE, file="src/old.c"))
    cues.add(Cue(id="board", slide=4, kind=CueKind.WORKBENCH_MODE, mode="board"))
    if wanted("lecture_cues"):
        open_and_save("lecture_cues", lambda: win.execute_command("cue.list"))
    if wanted("edit_cue"):
        open_and_save("edit_cue", lambda: win.cue_ui.edit_cue_dialog("run"))
    if wanted("ready_to_present"):
        open_and_save("ready_to_present", win.ready_to_present_chip.click)
    if wanted("stage_mode"):
        smw = win.stage_mode_window
        smw.enter_on_geometry(QRect(0, 0, *size))
        smw.apply_state(replace_state(win, session_state=SessionState.RUNNING))
        smw.lbl_timer.setText("12:40")
        smw.pill.show()
        smw._reposition_pill()
        wait(400)
        save(smw, "stage_mode")
        smw.close()


def replace_state(win, **changes):
    from dataclasses import replace

    return replace(win._last_presentation_state, **changes)


def show_lessons_on_home(win, slides: Path | None) -> None:
    """Fill Home with made-up lessons, the first one with a slide picture."""
    from datetime import datetime, timedelta, timezone

    from application.lesson_preview import LessonPreview
    from core.recents import RecentEntry

    names = (("Sorting_Algorithms", "C", 0), ("Searching and Hashing", "C", 1), ("Recursion with Trees", "Python", 8), ("Limits and Continuity", "Notes", 14))
    now = datetime.now(timezone.utc)
    pictures = sorted(slides.glob("*.png")) if slides is not None else []
    previews = {f"C:/lessons/{n}": LessonPreview(0, "", kind, kind != "Notes") for n, kind, _d in names}
    if pictures:
        previews["C:/lessons/Sorting_Algorithms"] = LessonPreview(2, str(pictures[min(1, len(pictures) - 1)]), "C", True)
    win.home_view.set_sample_lessons(())
    win.home_view.set_sample_paths(())
    win.home_view.set_previews(previews)
    win.home_view.set_recents([RecentEntry(f"C:/lessons/{n}", n, (now - timedelta(days=d)).isoformat()) for n, _k, d in names])
    win.home_view.recents_list.stagger(())
    win.slide_light.finish()


def capture_windows(out_dir: Path, *, theme: str = "dark", only: tuple[str, ...] = (), size: tuple[int, int] = (1366, 768),
                    settings: dict[str, object] | None = None, slides: Path | None = None) -> list[Path]:
    """Picture every window of the app, each opened by the command a teacher would use."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []

    def wanted(name: str) -> bool:
        return not only or name in only

    def wait(ms: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def save(widget: QWidget, name: str) -> None:
        target = out_dir / f"{name}.png"
        widget.grab().save(str(target), "PNG")
        saved.append(target)

    with tempfile.TemporaryDirectory(prefix="pw_shots_", ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        paths = WorkspacePaths(base / "cfg", base / "data", base / "cache", base / "logs")
        boot = create_application([], paths=paths, run_com_probe=False)
        app = QApplication.instance()
        off_screen = _OffScreen()
        app.installEventFilter(off_screen)
        win = boot.window
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        store = boot.controller.settings
        plain = {"presentation.backend_order": "outline_only"} if slides is not None else {}
        for key, value in {"appearance.theme": theme, **plain, **(settings or {})}.items():
            store.set(key, value)
        win._apply_all_settings_and_theme()
        win.resize(*size)
        win.show()

        def open_and_save(name: str, opener) -> None:
            """Run ``opener``; picture the windows it opens; close them again."""
            before = {id(w) for w in QApplication.topLevelWidgets() if w.isVisible()}

            def grab() -> None:
                checking = [w for w in QApplication.topLevelWidgets() if w.isVisible() and hasattr(w, "card_widgets")]
                if checking and not checking[0].btn_run.isEnabled():
                    QTimer.singleShot(200, grab)
                    return
                if name == "find_in_project":
                    win._find_in_project_dlg.query_edit.setText("sort_array")
                    win._find_in_project_dlg.run_search()
                elif name == "new_project":
                    dlg = next(w for w in QApplication.topLevelWidgets() if isinstance(w, NewProjectDialog) and w.isVisible())
                    dlg.name_edit.setText("Sorting_Algorithms_Week03")
                elif name == "search_everything":
                    win.command_palette.ed_query.setText("sort")
                QApplication.processEvents()
                fresh = [w for w in QApplication.topLevelWidgets()
                         if w.isVisible() and id(w) not in before and w is not win and w.width() > 60]
                for i, w in enumerate(fresh):
                    save(w, name if i == 0 else f"{name}_{i + 1}")
                if not fresh:
                    print(f"no window for {name}")
                for w in reversed(fresh):
                    if isinstance(w, QMessageBox):
                        print(f"message for {name}: {w.text()}")
                    w.reject() if isinstance(w, QDialog) else w.close()

            QTimer.singleShot(350, grab)
            opener()
            wait(400)

        try:
            wait(300)
            win.seed_sample_projects(base / "Samples")
            wait(300)
            if any(wanted(n) for n in ("home", "home_first_start", "home_menu_closed", "home_templates", "home_empty")):
                if wanted("home_first_start"):
                    win.home_view.recents_list.stagger(())
                    save(win, "home_first_start")
                show_lessons_on_home(win, slides)
                wait(400)
                if wanted("home"):
                    save(win, "home")
                if wanted("home_menu_closed"):
                    win.home_view.set_menu_collapsed(True)
                    wait(100)
                    save(win, "home_menu_closed")
                    win.home_view.set_menu_collapsed(False)
                if wanted("home_templates"):
                    win.home_view.pages.setCurrentIndex(1)
                    wait(100)
                    save(win, "home_templates")
                    win.home_view.pages.setCurrentIndex(0)
                if wanted("home_empty"):
                    win.home_view.set_recents([])
                    wait(100)
                    save(win, "home_empty")
            if wanted("welcome"):
                open_and_save("welcome", lambda: FirstRunNoticeDialog(boot.controller.environment_view(), parent=win).exec())
            win._open_sample_project()
            wait(900)
            win.toast.hide()
            if slides is not None:
                show_slide_pictures(win, slides)
                wait(100)
            if wanted("main"):
                save(win, "main")
            for name, tab in (("terminal", "terminal"), ("output", "output"), ("problems", "problems")):
                if wanted(f"main_{name}"):
                    win.bottom_panel.select_tab(tab)
                    wait(250)
                    save(win, f"main_{name}")
            for name in ("compact", "expanded", "max"):
                if wanted(f"bottom_{name}"):
                    win.bottom_panel._request_size(name)
                    wait(450)
                    save(win, f"bottom_{name}")
            win.bottom_panel._request_size("compact")
            for name in ("notes", "board", "image", "code"):
                win.execute_command(f"bench.mode_{name}")
                wait(300)
                if wanted(f"main_{name}"):
                    save(win, f"main_{name}")
            for name, cid in COMMAND_WINDOWS:
                if wanted(name):
                    pres = win.controller.presentation
                    if name == "go_to_slide" and slides is not None:
                        pres.view_state = lambda: win._last_presentation_state  # the made-up slides
                    open_and_save(name, lambda c=cid: win.execute_command(c))
                    pres.__dict__.pop("view_state", None)
            if any(wanted(n) for n in ("lecture_cues", "edit_cue", "ready_to_present", "stage_mode")):
                capture_show_windows(win, wanted, save, wait, open_and_save, size)
            if wanted("compare"):
                open_and_save("compare", win._open_compare_dialog)
            if wanted("recover"):
                for rel in ("src/main.c", "notes/notes.md"):
                    win.controller.projects.journal.snapshot(rel, "Work that was not saved\n")
                open_and_save("recover", win._prompt_recovery_dialog)
            if wanted("complexity"):
                win.execute_command("tools.complexity_studio")
                wait(500)
                save(win, "complexity")
            if only and any(wanted(n) for n in PRESENTING) and slides is not None:
                capture_presenting(win, wanted, save, wait, size)
            if wanted("ai_studio"):
                win.execute_command("tools.ai_studio")
                wait(500)
                save(win, "ai_studio")
        finally:
            app.removeEventFilter(off_screen)
            win.close()
            boot.uninstall_crash_hook()
    return saved


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, help="Output directory for PNG screenshots")
    ap.add_argument("--windows", action="store_true", help="Picture every window, opened by its own command")
    ap.add_argument("--only", default="", help="With --windows: comma-separated picture names")
    ap.add_argument("--theme", default="dark", choices=("dark", "light"))
    ap.add_argument("--size", default="1366x768", help="With --windows: main window size, such as 1024x640")
    ap.add_argument("--slides", type=Path, help="With --windows: a folder of slide pictures (1.png, 2.png, ...) to show")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="With --windows: a setting, as JSON")
    args = ap.parse_args()
    if args.windows:
        import json

        width, height = (int(v) for v in args.size.split("x"))
        settings = {k: json.loads(v) for k, v in (item.split("=", 1) for item in args.set)}
        only = tuple(n for n in args.only.split(",") if n)
        paths = capture_windows(Path(args.out), theme=args.theme, only=only, size=(width, height),
                                settings=settings, slides=args.slides)
    else:
        paths = capture_all(Path(args.out))
    for p in paths:
        print(f"Saved: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
