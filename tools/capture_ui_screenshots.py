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

from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication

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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, help="Output directory for PNG screenshots")
    args = ap.parse_args()
    paths = capture_all(Path(args.out))
    for p in paths:
        print(f"Saved: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
