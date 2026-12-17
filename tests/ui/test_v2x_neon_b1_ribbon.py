"""B1 regression tests: priority-based non-clipping ribbon, More menu, and toolbar keyboard nav."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from application import ribbon_map as rm
from contracts.enums import WorkbenchMode


def _flush() -> None:
    for _ in range(5):
        QApplication.processEvents()


def _menu_command_ids(menu: QMenu) -> set[str]:
    out: set[str] = set()
    for act in menu.actions():
        sub = act.menu()
        if sub is not None:
            out.update(_menu_command_ids(sub))
        data = act.data()
        if isinstance(data, str) and data:
            out.add(data)
    return out


def _group_reachable_commands(g) -> set[str]:
    out: set[str] = set()
    for b in g.buttons:
        if b.command_id:
            out.add(b.command_id)
        if b._menu is not None:
            out.update(_menu_command_ids(b._menu))
    return out


def _assert_no_overlap_or_clip(parent: QWidget, children: list[QWidget], context: str) -> None:
    parent_rect = QRect(QPoint(0, 0), parent.size())
    rects: list[tuple[str, QRect]] = []
    for child in children:
        if not child.isVisible():
            continue
        top_left = child.mapTo(parent, QPoint(0, 0))
        r = QRect(top_left, child.size())
        assert r.left() >= parent_rect.left() - 1, f"{context}: {child.objectName()} clipped left {r} vs {parent_rect}"
        assert r.top() >= parent_rect.top() - 1, f"{context}: {child.objectName()} clipped top {r} vs {parent_rect}"
        assert r.right() <= parent_rect.right() + 1, f"{context}: {child.objectName()} clipped right {r} vs {parent_rect}"
        assert r.bottom() <= parent_rect.bottom() + 1, f"{context}: {child.objectName()} clipped bottom {r} vs {parent_rect}"
        for other_name, other_r in rects:
            assert not r.intersects(other_r), f"{context}: {child.objectName()} {r} overlaps {other_name} {other_r}"
        rects.append((child.objectName() or type(child).__name__, r))


@pytest.mark.parametrize("width", [1024, 1280, 1366, 1600, 1920])
def test_ribbon_never_clips_or_overlaps_across_widths_and_tabs(teacher_win, width: int) -> None:
    w = teacher_win
    rc = w.ribbon_chrome
    rc.set_display("classic", "always", emit=False)
    w.resize(width, 900)
    _flush()

    # Check CommandRow has no overlapping or clipped controls
    row = rc.command_row
    row_controls = [
        row.btn_file,
        row.findChild(QWidget, "runSplit"),
        *row.tab_buttons.values(),
        row.btn_command_palette,
        row.btn_present,
        row.btn_help,
    ]
    _assert_no_overlap_or_clip(row, row_controls, f"commandRow@{width}")

    # Check every ribbon tab + Home across all 4 workbench modes
    combos: list[tuple[str, WorkbenchMode]] = [(t.id, WorkbenchMode.CODE) for t in rm.TABS]
    combos.extend([
        ("home", WorkbenchMode.NOTES),
        ("home", WorkbenchMode.BOARD),
        ("home", WorkbenchMode.IMAGE),
    ])
    for tab_id, mode in combos:
        w.workbench.set_mode(mode)
        rc.select_tab(tab_id, reveal=False)
        _flush()
        page = rc.pages[tab_id]
        page.fit(force=True)
        _flush()

        shown_groups = [g for g in page.groups.values() if g.isVisible()]
        page_items: list[QWidget] = list(shown_groups)
        if page.btn_more.isVisible():
            page_items.append(page.btn_more)
        _assert_no_overlap_or_clip(rc.card, page_items, f"{tab_id}/{mode.value}@{width}")

        for g in shown_groups:
            if g.collapsed:
                _assert_no_overlap_or_clip(g, [g.collapse_btn], f"{tab_id}.{g.group.id}@{width}")
            else:
                if g.caption.isVisible():
                    _assert_no_overlap_or_clip(g, [g.body, g.caption], f"{tab_id}.{g.group.id}.body@{width}")
                if not g._buttons_replaced:
                    visible_btns = [b for b in g.buttons if b.isVisible()]
                    _assert_no_overlap_or_clip(g.body, visible_btns, f"{tab_id}.{g.group.id}.btns@{width}")

        # Every command belonging to active groups is still reachable (visible, collapsed popup, or More menu)
        more_ids = _menu_command_ids(page._more_menu) if page.btn_more.isVisible() else set()
        for g in page.groups.values():
            if not g._active_in_page:
                continue
            expected = _group_reachable_commands(g)
            if g.isVisible():
                assert expected <= _group_reachable_commands(g)
            else:
                assert expected <= more_ids, f"Commands missing from More menu in {tab_id}.{g.group.id}@{width}"


def test_lowest_priority_groups_shrink_first_and_keep_accessible_metadata(teacher_win) -> None:
    w = teacher_win
    rc = w.ribbon_chrome
    rc.set_display("classic", "always", emit=False)
    rc.select_tab("code", reveal=False)
    w.resize(1920, 900)
    _flush()

    page = rc.pages["code"]
    for b in page.buttons():
        assert b.accessibleName()
        assert b.toolTip()

    # Shrink to 1024 px: priority-1 groups ("tabs", "theme") must compact/collapse before priority-3 ("find", "assist")
    w.resize(1024, 900)
    _flush()
    p1_compact = max(page.groups[gid]._compact for gid in ("tabs", "theme"))
    p1_collapsed = any(page.groups[gid].collapsed or not page.groups[gid].isVisible() for gid in ("tabs", "theme"))
    assert p1_compact >= 1 or p1_collapsed
    for b in page.buttons():
        assert b.accessibleName()
        assert b.toolTip()


def test_toolbar_keyboard_navigation_roving_tab_and_arrows(teacher_win) -> None:
    w = teacher_win
    rc = w.ribbon_chrome
    rc.set_display("classic", "always", emit=False)
    rc.select_tab("home", reveal=False)
    w.resize(1600, 900)
    _flush()

    page = rc.pages["home"]
    controls = page.focusable_controls()
    assert len(controls) >= 3
    tab_focus_count = sum(1 for c in controls if c.focusPolicy() == Qt.FocusPolicy.TabFocus)
    assert tab_focus_count == 1, "Roving tabindex requires exactly one TabFocus button per toolbar"

    first = controls[0]
    first.setFocus()
    _flush()
    ev_right = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    page.keyPressEvent(ev_right)
    assert page._roving_widget is controls[1]
    assert controls[1].focusPolicy() == Qt.FocusPolicy.TabFocus
    assert first.focusPolicy() == Qt.FocusPolicy.ClickFocus

    ev_left = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)
    page.keyPressEvent(ev_left)
    assert page._roving_widget is first
