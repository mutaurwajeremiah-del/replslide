"""P1-3: right-click menus for editor, tab bar, Stage, Problems rows and Home recents."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from ui import context_menus as cm


@pytest.fixture(autouse=True)
def _no_blocking_boxes(monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    def _fail(_parent, title: str, text: str, *_a, **_k):
        raise AssertionError(f"Unexpected QMessageBox [{title}]: {text}")

    for name in ("warning", "critical", "information", "question"):
        monkeypatch.setattr(QMessageBox, name, _fail)


@pytest.fixture()
def sample(tmp_path: Path):
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    win.show()
    win.home_view.btn_sample.click()
    QApplication.processEvents()
    try:
        yield boot, win
    finally:
        win.close()
        boot.uninstall_crash_hook()


def _labels(menu) -> list[str]:
    return [a.text().partition("\t")[0] for a in menu.actions() if not a.isSeparator()]


def _action(menu, text: str):
    return next(a for a in menu.actions() if a.text().partition("\t")[0] == text)


def test_surfaces_use_custom_context_menu_policy(sample) -> None:
    _boot, win = sample
    for widget in (
        win.workbench.editor, win.workbench.tab_bar, win.stage.canvas,
        win.bottom_panel.problems_tree, win.home_view.recents_list,
    ):
        assert widget.contextMenuPolicy() is Qt.ContextMenuPolicy.CustomContextMenu


def test_editor_menu_items_and_states(sample) -> None:
    _boot, win = sample
    ed = win.workbench.editor
    win._refresh_enablement()
    menu = win.context_menus.editor_menu(QPoint(5, 5))
    labels = _labels(menu)
    for expected in ("Cut", "Copy", "Paste", "Comment or uncomment", "Go to line…", "Accept Suggestion", "Save Checkpoint…"):
        assert expected in labels, labels
    assert not _action(menu, "Copy").isEnabled()  # no selection yet
    ed.selectAll()
    menu = win.context_menus.editor_menu(QPoint(5, 5))
    assert _action(menu, "Copy").isEnabled() and _action(menu, "Cut").isEnabled()
    _action(menu, "Copy").trigger()
    assert "sort_array" in QGuiApplication.clipboard().text()
    # The cue entry shows exactly when the Cue Engine (P1-1) registers its command.
    assert ("Add a cue here" in labels) == (cm.CUE_ADD_HERE in cm.COMMAND_BY_ID)


def test_editor_menu_shows_cue_entry_when_command_registered(sample, monkeypatch: pytest.MonkeyPatch) -> None:
    _boot, win = sample
    from contracts.commands import CommandSpec

    patched = dict(cm.COMMAND_BY_ID)
    patched[cm.CUE_ADD_HERE] = CommandSpec(cm.CUE_ADD_HERE, "Add a cue here", None, "Editor", "always")
    monkeypatch.setattr(cm, "COMMAND_BY_ID", patched)
    assert "Add a cue here" in _labels(win.context_menus.editor_menu(QPoint(1, 1)))


def test_tab_menu_close_others_and_copy_paths(sample) -> None:
    boot, win = sample
    ctrl = boot.controller
    if len(ctrl.tabs.order) < 2:
        ctrl.open_file("src/sort_demo.py")
        QApplication.processEvents()
    order = ctrl.tabs.order
    assert len(order) >= 2
    tb = win.workbench.tab_bar
    first_center = tb.tabRect(0).center()
    menu = win.context_menus.tab_menu(first_center)
    labels = _labels(menu)
    assert labels[:5] == ["Close", "Close Others", "Close to the Right", "Copy Path", "Copy Relative Path"]
    assert ("Reveal in Explorer" in labels) == cm.IS_WINDOWS

    _action(menu, "Copy Relative Path").trigger()
    assert QGuiApplication.clipboard().text() == Path(order[0]).as_posix()
    _action(menu, "Copy Path").trigger()
    assert Path(QGuiApplication.clipboard().text()).is_absolute()

    _action(menu, "Close Others").trigger()
    QApplication.processEvents()
    assert ctrl.tabs.order == [order[0]]
    # Right-click on empty tab-bar space gives no menu.
    assert win.context_menus.tab_menu(QPoint(tb.width() - 2, tb.height() // 2)) is None


def test_stage_menu_and_copy_slide_title(sample) -> None:
    boot, win = sample
    win._refresh_enablement()
    menu = win.context_menus.stage_menu(QPoint(10, 10))
    labels = _labels(menu)
    for expected in ("Next", "Previous", "Go to slide…", "Blank", "Copy Slide Title"):
        assert expected in labels, labels
    title = win.context_menus.current_slide_title()
    st = boot.controller.presentation.view_state()
    assert st.slide_count > 0
    if title:
        _action(menu, "Copy Slide Title").trigger()
        assert QGuiApplication.clipboard().text() == title


def test_problems_row_menu(sample) -> None:
    boot, win = sample
    bp = win.bottom_panel
    tree = bp.problems_tree
    tree.expandAll()
    QApplication.processEvents()
    # Find the first leaf (problem) row.
    model = tree.model()
    # v2.x C2: section -> file -> problem; sections can be empty, so take the first row two
    # levels down.
    leaf = next(
        model.index(f, 0, model.index(s, 0, model.index(r, 0)))
        for r in range(model.rowCount())
        for s in range(model.rowCount(model.index(r, 0)))
        for f in range(model.rowCount(model.index(s, 0, model.index(r, 0))))
    )
    pos = tree.visualRect(leaf).center()
    menu = win.context_menus.problems_menu(pos)
    assert menu is not None
    labels = _labels(menu)
    assert labels[:2] == ["Go to Location", "Copy Message"]
    assert "Mark Intentional" in labels and "Dismiss" in labels
    item = bp._selected_problem()
    assert item is not None
    _action(menu, "Copy Message").trigger()
    assert QGuiApplication.clipboard().text() == item.message
    dismissed: list[str] = []
    bp.dismiss_problem_requested.connect(dismissed.append)
    _action(menu, "Dismiss").trigger()
    assert dismissed == [item.id]
    assert boot.controller.diagnostics.view_state().items


def test_recent_item_menu(sample) -> None:
    boot, win = sample
    win._refresh_home_data()
    win.home_view.search_edit.setText("sorting")  # the last lesson is shown large; searching lists it too
    lst = win.home_view.recents_list
    assert lst.count() >= 1
    pos = lst.visualItemRect(lst.item(0)).center()
    menu = win.context_menus.recent_menu(pos)
    labels = _labels(menu)
    assert labels[0] == "Open" and labels[-1] == "Remove from list"
    removed: list[str] = []
    win.home_view.recent_removed.disconnect()
    win.home_view.recent_removed.connect(removed.append)
    _action(menu, "Remove from list").trigger()
    assert removed == [lst.item(0).data(Qt.ItemDataRole.UserRole)]


def test_reveal_is_noop_off_windows() -> None:
    if cm.IS_WINDOWS:
        pytest.skip("Windows launches Explorer")
    assert cm.reveal_in_explorer("/tmp") is False
