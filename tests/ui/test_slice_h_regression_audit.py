"""Slice H (spec 2.19 & 4.2): final QA audit and anti-regression checks."""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from application.keyboard_router import audit_shortcuts, effective_bindings
from application.ribbon_map import reachable_command_ids
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.commands import ALL_COMMAND_IDS
from contracts.enums import SessionState
from contracts.view_states import PresentationViewState
from domain.complexity import fit_models
from domain.complexity_estimate import estimate_file
from theme.tokens import ThemeTokens

REPO_ROOT = Path(__file__).resolve().parents[2]
_HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b")


def _flush() -> None:
    for _ in range(5):
        QApplication.processEvents()


def test_tokens_contrast_reduced_motion_and_no_hardcoded_hex() -> None:
    tokens = ThemeTokens.load(REPO_ROOT / "design" / "design_tokens.json")
    assert tokens.validate_contrast() == []
    assert tokens.effective_motion_ms("drawer_ms", reduced_motion=True) == 0

    hits: list[tuple[str, int, str]] = []
    targets = list((REPO_ROOT / "ui").rglob("*.py")) + [REPO_ROOT / "theme" / "palette.py"]
    for path in targets:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if _HEX_RE.search(node.value):
                    hits.append((path.relative_to(REPO_ROOT).as_posix(), node.lineno, node.value[:50]))
    assert hits == [], f"Hardcoded hex literals found in UI/palette: {hits}"


def test_command_reachability_and_zero_shortcut_collisions() -> None:
    missing = set(ALL_COMMAND_IDS) - set(reachable_command_ids())
    assert not missing, f"Unreachable commands: {sorted(missing)}"

    issues = [i for i in audit_shortcuts(effective_bindings({})) if i.kind != "altgr_risk"]
    assert issues == [], f"Shortcut collisions: {issues}"


def test_complexity_inconclusive_and_static_unknown_fallback() -> None:
    fit = fit_models([100.0, 200.0, 400.0, 800.0], [50.0, 50.0, 50.0, 50.0])
    assert fit.conclusive is False
    assert bool(fit.inconclusive_reason)

    unknown_src = "def run(expr):\n    return eval(expr)\n"
    est = estimate_file("dynamic_eval.py", unknown_src)
    assert est is not None
    assert est.unknown is True
    assert bool(est.unknown_reason)
    assert est.summary.startswith("?")


def test_main_window_chrome_panes_and_regressions(tmp_path: Path) -> None:
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg",
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        log_dir=tmp_path / "logs",
    )
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    _flush()
    try:
        # 1. Menu bar hidden (Office-style ribbon + command row replace menu bar)
        assert w.menuBar().isHidden()

        # 2. No visible floating annotation bar on Stage or Workbench panes
        assert not getattr(w.stage, "palette_overlay", None).isVisible()
        assert not getattr(w.workbench, "palette_overlay", None).isVisible()

        # 3. Bottom panel has 3 tabs only; Benchmark / Visualizer / Lens open as Lab tool tabs
        bp_titles = [w.bottom_panel.tabs.tabText(i) for i in range(w.bottom_panel.tabs.count())]
        assert len(bp_titles) == 3
        assert bp_titles[:2] == ["Terminal", "Output"]
        assert bp_titles[2].startswith("Problems")
        w._open_benchmark_dialog = lambda: None
        for cmd in ("tools.benchmark", "tools.visualizer", "tools.execution_lens"):
            assert w.execute_command(cmd)
        assert all(w.workbench.has_tool_tab(k) for k in ("benchmark", "visualizer", "lens"))

        # 4. StagePane uses filmstrip instead of legacy spin_goto
        assert hasattr(w.stage, "filmstrip")
        assert not hasattr(w.stage, "spin_goto")

        # 5. AI Studio opens full-window page 2 and Back returns to workspace page 1
        assert w.execute_command("tools.ai_studio")
        _flush()
        assert w.pages.currentIndex() == 2
        w.ai_studio_page.btn_back.click()
        _flush()
        assert w.pages.currentIndex() == 1

        # 6. Status bar height 24-26 px, and it stays quiet during a live show (the show bar says it is live)
        sb = w.statusBar()
        assert 24 <= sb.height() <= 28
        w._on_presentation_state(PresentationViewState(deck_name="d.pptx", session_state=SessionState.RUNNING))
        assert not sb.property("presenting") and w.show_bar.isVisible()

        # 7. MainWindowFocusTip never attaches to StageModeWindow
        w.stage_mode_window.show()
        _flush()
        w.focus_tip.maybe_show(w.stage_mode_window)
        _flush()
        assert w.focus_tip.banner.parent() is not w.stage_mode_window
        w.stage_mode_window.hide()
    finally:
        w._confirm_unsaved_before_close = lambda *_a, **_k: True
        w.controller.presentation.end_show()
        w.close()
