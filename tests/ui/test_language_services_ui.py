"""P3-28: opt-in language services reach Problems (labelled) and a separate completion list."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from infrastructure.analysis.lsp.client import LspServerSpec

FAKE = Path(__file__).resolve().parents[1] / "fixtures" / "lsp" / "fake_lsp_server.py"


def _pump(pred, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if pred():
            return True
        time.sleep(0.03)
    return False


def test_off_by_default_then_opt_in(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    c = w.controller
    try:
        spec = LspServerSpec("fake", ("c", "cpp", "python"), (sys.executable, "-u", str(FAKE)))
        ls = c.language_services
        ls._discover = lambda: {"c": spec, "cpp": spec, "python": spec}
        ls._factory = lambda s, root, **kw: __import__(
            "infrastructure.analysis.lsp.client", fromlist=["LspClient"]).LspClient(s, root, use_job_object=False, **kw)
        ls._debounce = 0
        w.show()
        w.home_view.btn_sample.click()
        QApplication.processEvents()
        key = c.tabs.active
        assert not c.settings.get("lsp.enabled")
        c.update_buffer(key, c.buffer_text(key) + "\n// TODO tidy\n")
        QApplication.processEvents()
        assert ls._worker is None  # nothing started while off

        from ui.language_services_ui import LanguageServicesDialog, show_completions

        dlg = LanguageServicesDialog(c, w)
        assert [r.lbl_title.text() for r in dlg.cards.rows] == ["C and C++", "Python"] and "fake" in dlg.cards.rows[0].lbl_line.text()
        dlg.chk_enabled.setChecked(True)
        assert c.settings.get("lsp.enabled") is True
        dlg.close()

        c.update_buffer(key, c.buffer_text(key) + "// TODO again\n")
        assert _pump(lambda: any(p.message.startswith("[fake]") for p in c.diagnostics.all_items())
                     if hasattr(c.diagnostics, "all_items") else bool(c.diagnostics._sources.get(f"lsp:{key}")))

        # completions: separate list, only when opted in
        assert show_completions(w, exec_menu=False) is None
        c.settings.set("lsp.completions", True)
        menu = show_completions(w, exec_menu=False)
        texts = [a.text() for a in menu.actions()]
        assert "not your reference files" in texts[0] and "printf" in texts
        menu.actions()[-1].trigger()

        c.settings.set("lsp.enabled", False)  # off stops servers and clears their problems
        assert _pump(lambda: not c.diagnostics._sources.get(f"lsp:{key}"))
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.close()
        c.language_services.shutdown()
        boot.uninstall_crash_hook()
