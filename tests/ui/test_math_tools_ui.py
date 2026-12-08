"""P3-31: maths tools show on Home's Machine readiness card and in Environment Check."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.view_states import MathToolItem, MathToolsViewState
from ui.dialogs.system_dialogs import EnvironmentDetailsDialog

ITEMS = (
    MathToolItem("r", "R", True, "4.6.2", r"C:\Program Files\R\R-4.6.2\bin\Rscript.exe", "Includes the Rmath maths library."),
    MathToolItem("latex", "MiKTeX", True, "25.4", r"C:\MiKTeX\pdflatex.exe", "Engines: pdflatex"),
    MathToolItem("pystack", "Anaconda", True, "3.12.4", r"C:\Users\hp\anaconda3\python.exe", "Full maths stack.",
                 ("NumPy 2.3.1", "SciPy 1.16.0", "matplotlib 3.10.3", "pandas 2.3.0", "SymPy 1.14.0")),
)


def test_home_card_and_environment_dialog(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        rows = w.home_view._env_rows
        assert {"r", "tex", "mathpy"} <= set(rows)
        assert "Not checked" in rows["r"].lbl_detail.text()  # safe mode: no automatic probe

        class FakeProbe:
            def probe_all(self, interpreters):
                return ITEMS

        w.controller._make_math_probe = lambda: FakeProbe()
        w.controller.math_tools._factory = lambda: FakeProbe()
        assert w.controller.refresh_math_tools()
        assert "Checking" in rows["r"].lbl_detail.text()
        w.controller.math_tools.join()
        for _ in range(20):
            QApplication.processEvents()
        assert "R 4.6.2" in rows["r"].lbl_detail.text()
        assert "MiKTeX 25.4" in rows["tex"].lbl_detail.text()
        assert "Anaconda 3.12.4" in rows["mathpy"].lbl_detail.text() and "SymPy" in rows["mathpy"].lbl_detail.text()
        assert (tmp_path / "c" / "math_tools.json").is_file()  # cached for the next launch

        dlg = EnvironmentDetailsDialog(w.controller.environment_view())
        dlg.set_math_lines(w._math_report_lines(w.controller.math_tools_view()))
        text = dlg.box.toPlainText()
        assert "Maths tools" in text and "Rscript.exe" in text and "SymPy 1.14.0" in text and "PowerPoint" in text
        dlg.close()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        boot.uninstall_crash_hook()


def test_next_launch_reads_the_cache_instantly(tmp_path: Path) -> None:
    from application.math_tools import to_json

    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "math_tools.json").write_text(to_json(MathToolsViewState(ITEMS, checked_at="now")), encoding="utf-8")
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        assert "R 4.6.2" in w.home_view._env_rows["r"].lbl_detail.text()
    finally:
        w.close()
        boot.uninstall_crash_hook()
