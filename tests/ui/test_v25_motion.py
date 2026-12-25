"""Stage 2 (v2.5.0) motion system regression tests.

Covers tokens, shared curves, interruptibility, shorter exits, reduced motion,
theme-switch suppression, static hygiene, must-not-animate paths, and recipes.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRect, Qt
from PySide6.QtGui import QEnterEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.settings import SettingsStore

REPO_ROOT = Path(__file__).resolve().parents[2]
_OPEN_WIDGETS: list[QWidget] = []


def _track(w: QWidget) -> QWidget:
    _OPEN_WIDGETS.append(w)
    return w


@pytest.fixture(autouse=True)
def _cleanup_motion_tests():
    """Close/delete parentless widgets and reset motion providers after each test."""
    yield
    try:
        from ui import motion

        motion.set_reduced_motion_provider(lambda: False)
        motion.set_touch_mode_provider(lambda: False)
    except Exception:
        pass
    while _OPEN_WIDGETS:
        w = _OPEN_WIDGETS.pop()
        try:
            w.close()
            w.deleteLater()
        except RuntimeError:
            pass
    QApplication.processEvents()


def test_no_forbidden_easings_or_literal_durations_in_ui() -> None:
    """Static check: no In* entrance curves, no literal setDuration(<n>), no hex colours in ui/."""
    ui_root = REPO_ROOT / "ui"
    in_pat = re.compile(r"QEasingCurve\.Type\.In(?!Out)[A-Z]\w*")
    dur_pat = re.compile(r"\.setDuration\(\s*\d+\s*\)")
    hex_pat = re.compile(r"(?<!&)#[0-9a-fA-F]{3,8}\b")

    bad: list[str] = []
    for path in sorted(ui_root.rglob("*.py")):
        rel = path.relative_to(REPO_ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue
            code = stripped.split("#", 1)[0]
            if in_pat.search(code):
                bad.append(f"{rel}:{lineno}: forbidden In* curve: {stripped}")
            if dur_pat.search(code):
                bad.append(f"{rel}:{lineno}: literal setDuration(): {stripped}")
            # Check hex literals inside quotes only (skip comments and HTML &#9679; entities)
            for m in hex_pat.finditer(line):
                # Ignore comment portions that aren't inside strings
                if line.lstrip().startswith("#"):
                    continue
                if "&#" in line[max(0, m.start() - 1) : m.end() + 1]:
                    continue
                if m.start() > line.find("#") >= 0 and not re.search(r"['\"][^'\"]*#[0-9a-fA-F]", line):
                    continue
                bad.append(f"{rel}:{lineno}: hex colour literal {m.group(0)}: {stripped}")

    assert bad == [], "Static UI motion/colour violations:\n" + "\n".join(bad)


def test_motion_tokens_and_shared_curves() -> None:
    tokens_path = REPO_ROOT / "design" / "design_tokens.json"
    data = json.loads(tokens_path.read_text(encoding="utf-8"))
    motion_ms = data["motion_ms"]

    assert motion_ms["dur-fast"] == 150
    assert motion_ms["dur-base"] == 220
    assert motion_ms["dur-slow"] == 320
    assert motion_ms["press-scale-pct"] == 97
    assert motion_ms["shake"] == 350
    assert motion_ms["stagger-step"] == 30
    assert motion_ms["stagger-cap"] == 300
    assert 0 < motion_ms["reduced-fade"] <= 100
    assert motion_ms["shimmer"] > 0
    assert motion_ms["spin"] > 0

    from ui import motion

    for fn in (motion.ease_out, motion.ease_in_out, motion.ease_drawer):
        c = fn()
        assert isinstance(c, QEasingCurve)
        assert abs(c.valueForProgress(0.0) - 0.0) < 1e-3
        assert abs(c.valueForProgress(1.0) - 1.0) < 1e-3
        mid = c.valueForProgress(0.5)
        assert 0.0 <= mid <= 1.0

    assert motion.exit_ms(150) == 120
    assert motion.exit_ms(220) == 176
    assert motion.exit_ms(320) == 256
    assert motion.press_scale() == pytest.approx(0.97)

    with motion.suppress_motion():
        assert motion.is_motion_suppressed()
        assert motion.duration_for("dur-fast") == 0
        assert motion.duration_for("dur-base", allow_reduced_opacity=True) == 0
    assert not motion.is_motion_suppressed()


def test_settings_fold_animation_interruptible_and_shorter_exit(app, tmp_path: Path) -> None:
    from ui import motion
    from ui.dialogs.settings_dialog import SettingsDialog

    dlg = SettingsDialog(SettingsStore(tmp_path / "settings.json"))
    _track(dlg)
    dlg.show()
    dlg.resize(760, 560)
    dlg.show_category("Annotation")
    tabs = dlg.category_tabs("Annotation")
    assert tabs is not None
    tabs.setCurrentIndex(tabs.count() - 1)
    QApplication.processEvents()

    fold = dlg.folds("Annotation")[0]
    assert not fold.is_open()
    fold.set_open(True, animate=True)
    assert fold.is_open()
    anim = fold._height_anim
    assert isinstance(anim, QPropertyAnimation)
    assert bytes(anim.propertyName()) == b"maximumHeight"
    anim_id = id(anim)
    open_dur = anim.duration()
    assert open_dur == motion.token_ms("dur-base")
    assert anim.easingCurve().valueForProgress(0.25) == pytest.approx(
        motion.ease_in_out().valueForProgress(0.25), abs=1e-3
    )

    # Interrupt halfway and reverse
    anim.setCurrentTime(open_dur // 2)
    mid_h = int(fold.body.maximumHeight())
    fold.set_open(False, animate=True)
    assert id(fold._height_anim) == anim_id, "must reuse the same QPropertyAnimation"
    assert not fold.is_open()
    close_dur = fold._height_anim.duration()
    assert close_dur == motion.exit_ms(open_dur)
    assert close_dur < open_dur
    assert int(fold._height_anim.startValue()) == mid_h
    assert int(fold._height_anim.endValue()) == 0

    # Finish closing
    fold._height_anim.setCurrentTime(close_dur)
    QTest.qWait(close_dur + 30)
    QApplication.processEvents()
    assert not fold.is_open()
    assert fold.body.isHidden()

    # Search opens multiple matching folds with no stagger (all open immediately)
    dlg.search_input.setText("spotlight")
    QApplication.processEvents()
    assert all(f.is_open() and not f.body.isHidden() for f in dlg.folds("Annotation"))


def test_popover_grows_from_trigger_and_exits_faster(app) -> None:
    from ui import motion
    from ui.widgets.shared_chrome import PopoverItem, StudioPopover

    host = QWidget()
    _track(host)
    host.resize(640, 480)
    btn = QPushButton("Open", host)
    btn.setGeometry(40, 40, 90, 32)
    host.show()
    QApplication.processEvents()

    pop = StudioPopover(host, anchor=btn, min_width=200)
    _track(pop)
    pop.set_items([PopoverItem(title="Action A"), PopoverItem(title="Action B")])
    pop.popup_beside(btn, side="below")

    geo_anim = pop._geo_anim
    op_anim = pop._op_anim
    assert isinstance(geo_anim, QPropertyAnimation)
    assert isinstance(op_anim, QPropertyAnimation)
    open_dur = geo_anim.duration()
    assert open_dur == motion.token_ms("dur-fast")
    start_rect: QRect = geo_anim.startValue()
    end_rect: QRect = geo_anim.endValue()
    assert start_rect.width() == pytest.approx(end_rect.width() * 0.95, abs=3)
    assert start_rect.height() == pytest.approx(end_rect.height() * 0.95, abs=3)
    assert start_rect.topLeft() == end_rect.topLeft()

    # Close exits faster and reuses the same animation objects
    geo_id, op_id = id(geo_anim), id(op_anim)
    geo_anim.setCurrentTime(open_dur // 2)
    pop.close_popover(restore_focus=False, animate=True)
    assert id(pop._geo_anim) == geo_id
    assert id(pop._op_anim) == op_id
    close_dur = pop._geo_anim.duration()
    assert close_dur == motion.exit_ms(open_dur)
    assert close_dur < open_dur

    # Reopen mid-close reuses animation objects cleanly
    pop._geo_anim.setCurrentTime(close_dur // 2)
    pop.popup_beside(btn, side="below")
    assert id(pop._geo_anim) == geo_id
    assert id(pop._op_anim) == op_id
    pop.close_popover(restore_focus=False, animate=False)


def test_toast_drawer_slide_shorter_exit_and_undo_hover_pause(app) -> None:
    from ui import motion
    from ui.dialogs.system_dialogs import ToastBanner

    host = QWidget()
    _track(host)
    host.resize(800, 500)
    host.show()
    QApplication.processEvents()

    toast = ToastBanner(host)
    toast.show_toast("Deleted file", duration_ms=4000, undo_callback=lambda: None)
    anim = toast._slide_anim
    assert isinstance(anim, QPropertyAnimation)
    assert bytes(anim.propertyName()) == b"pos"
    enter_dur = anim.duration()
    assert enter_dur == motion.token_ms("dur-slow")
    assert anim.easingCurve().valueForProgress(0.3) == pytest.approx(
        motion.ease_drawer().valueForProgress(0.3), abs=1e-3
    )
    start_pos: QPoint = anim.startValue()
    end_pos: QPoint = anim.endValue()
    assert start_pos.x() > end_pos.x(), "slides in from right edge"

    # Undo toast pauses dismiss timer on hover and resumes on leave
    assert toast._timer.isActive()
    toast.enterEvent(QEnterEvent(QPointF(5.0, 5.0), QPointF(5.0, 5.0), QPointF(5.0, 5.0)))
    assert not toast._timer.isActive()
    toast.leaveEvent(QEvent(QEvent.Type.Leave))
    assert toast._timer.isActive()

    # Exit is shorter than entrance
    toast.dismiss(animate=True)
    exit_dur = toast._slide_anim.duration()
    assert exit_dur == motion.exit_ms(enter_dur)
    assert exit_dur < enter_dur


def test_reduced_motion_drops_movement_for_fold_popover_toast_dialog(app, tmp_path: Path) -> None:
    from ui import motion
    from ui.dialogs.settings_dialog import SettingsDialog
    from ui.dialogs.system_dialogs import ToastBanner
    from ui.widgets.shared_chrome import PopoverItem, StudioPopover

    motion.set_reduced_motion_provider(lambda: True)

    # Fold: instant open with no height animation
    dlg = SettingsDialog(SettingsStore(tmp_path / "settings.json"))
    _track(dlg)
    dlg.show()
    fold = dlg.folds("Annotation")[0]
    fold.set_open(True, animate=True)
    assert fold.is_open()
    assert not fold.body.isHidden()
    assert fold._height_anim.state() != QPropertyAnimation.State.Running

    # Popover: no geometry animation; opacity fade <= 100 ms
    host = QWidget()
    _track(host)
    host.resize(640, 480)
    btn = QPushButton("Open", host)
    btn.setGeometry(20, 20, 80, 30)
    host.show()
    pop = StudioPopover(host, anchor=btn)
    _track(pop)
    pop.set_items([PopoverItem(title="One")])
    pop.popup_beside(btn)
    assert pop._geo_anim.state() != QPropertyAnimation.State.Running
    assert pop._op_anim.duration() <= 100

    # Toast: no slide animation
    toast = ToastBanner(host)
    toast.show_toast("Hi", duration_ms=2000)
    assert toast._slide_anim.state() != QPropertyAnimation.State.Running

    # Dialog open: no movement animation; opacity fade <= 100 ms
    d2 = QDialog()
    _track(d2)
    d2.resize(300, 200)
    d2.show()
    pos_before = d2.pos()
    motion.animate_dialog_open(d2)
    assert d2.pos() == pos_before
    op_anim = getattr(d2, "_dialog_open_op_anim", None)
    if op_anim is not None:
        assert op_anim.duration() <= 100

    # ShimmerLabel disabled under reduced motion
    lbl = motion.ShimmerLabel("AI is working…", host)
    lbl.set_shimmering(True)
    assert not lbl.is_shimmer_running()


def test_theme_switch_suppresses_motion(teacher_win, monkeypatch) -> None:
    from ui import motion

    seen: list[bool] = []
    orig_apply = teacher_win.theme_manager.apply

    def spy_apply(*a, **k):
        seen.append(motion.is_motion_suppressed())
        assert motion.duration_for("dur-base") == 0
        return orig_apply(*a, **k)

    monkeypatch.setattr(teacher_win.theme_manager, "apply", spy_apply)
    teacher_win._apply_all_settings_and_theme()
    assert seen == [True]
    assert not motion.is_motion_suppressed()


def test_must_not_animate_instant_actions(teacher_win) -> None:
    from ui.widgets.command_palette import CommandPaletteDialog

    def running_anims(root: QWidget) -> list[QPropertyAnimation]:
        return [
            a
            for a in root.findChildren(QPropertyAnimation)
            if a.state() == QPropertyAnimation.State.Running
        ]

    # Command palette open creates no animation
    pal = CommandPaletteDialog(parent=teacher_win)
    _track(pal)
    pal.open_mode("")
    assert running_anims(pal) == []
    pal.close()

    # Code editor insert creates no animation
    ed = teacher_win.workbench.editor
    ed.setPlainText("int main() { return 0; }\n")
    assert running_anims(ed) == []

    # Console append creates no animation
    con = teacher_win.bottom_panel.console
    con.output.appendPlainText("hello world")
    assert running_anims(con) == []

    # Projector canvas keeps reduced motion permanently on
    smw = teacher_win.stage_mode_window
    assert getattr(smw.canvas, "_reduced_motion", True) is True

    # Presenter timer uses tabular numerals / monospace-safe setup and has no animation
    pw = teacher_win.presenter.view
    assert running_anims(pw.top_bar) == []
    assert pw.lbl_elapsed.property("tabularDigits") is True


def test_motion_recipes_icon_swap_success_check_shake_skeleton_shimmer_wizard_stagger(app, tmp_path: Path) -> None:
    from ui import motion
    from ui.home_view import HomeView
    from ui.panes.bottom_panel import BottomPanel
    from core.recents import RecentEntry

    host = QWidget()
    _track(host)
    lay = QVBoxLayout(host)
    host.resize(600, 400)
    host.show()

    # Icon swap
    btn = QPushButton("Run", host)
    lay.addWidget(btn)
    motion.animate_icon_swap(btn, "square", role="error", size=16)
    swap_anim = getattr(btn, "_icon_swap_anim", None)
    assert swap_anim is not None
    assert swap_anim.duration() == motion.token_ms("dur-fast")

    # Success check badge
    badge = motion.SuccessCheckBadge(host)
    lay.addWidget(badge)
    badge.play()
    assert badge._anim.loopCount() == 1
    assert badge._anim.duration() == motion.token_ms("dur-base")

    # Shake once on Problems badge (never moves layout pos)
    from theme.tokens import ThemeTokens

    bp = BottomPanel(ThemeTokens.load(REPO_ROOT / "design" / "design_tokens.json"), parent=host)
    lay.addWidget(bp)
    orig_pos = bp.lbl_problems_badge.pos()
    motion.shake_widget_once(bp.lbl_problems_badge)
    shake_anim = getattr(bp.lbl_problems_badge, "_shake_anim", None)
    assert shake_anim is not None
    assert shake_anim.duration() == motion.token_ms("shake")
    assert shake_anim.loopCount() == 1
    assert bp.lbl_problems_badge.pos() == orig_pos

    # Skeleton -> reveal
    content = QLabel("Ready content", host)
    skel = motion.SkeletonRevealWidget(host, rows=3)
    lay.addWidget(skel)
    assert skel.is_loading()
    skel.reveal(content)
    assert not skel.is_loading()

    # Shimmer label
    shimmer = motion.ShimmerLabel("AI is working…", host)
    lay.addWidget(shimmer)
    shimmer.set_shimmering(True)
    assert shimmer.is_shimmer_running()
    shimmer.set_shimmering(False)
    assert not shimmer.is_shimmer_running()

    # Directional stack slide (wizard)
    stack = QStackedWidget(host)
    stack.addWidget(QLabel("Step 1", stack))
    stack.addWidget(QLabel("Step 2", stack))
    lay.addWidget(stack)
    motion.animate_stack_slide(stack, 1, direction=1)
    assert stack.currentIndex() == 1

    # Welcome screen row stagger: 30 ms step capped at 300 ms, first view only
    hv = HomeView(ThemeTokens.load(REPO_ROOT / "design" / "design_tokens.json"), parent=host)
    entries = [
        RecentEntry(path=str(tmp_path / f"p{i}"), name=f"Project {i}", last_opened_utc="2026-12-20T10:00:00Z")
        for i in range(16)  # the first one is shown large, above the list
    ]
    hv.set_recents(entries)
    hv.show()
    QApplication.processEvents()
    delays = hv.last_stagger_delays_ms()
    assert len(delays) == 15
    assert delays[0] == 0
    assert delays[1] == 30
    assert max(delays) == 300
    assert hv._welcome_stagger_done is True
    # Subsequent rebuild does NOT re-stagger
    hv.set_recents(entries[:5])
    assert hv.last_stagger_delays_ms() == []

def test_ribbon_more_button_opens_animated_popover(teacher_win) -> None:
    from ui import motion
    from ui.widgets.shared_chrome import StudioPopover

    page = teacher_win.ribbon_chrome.pages["home"]
    teacher_win.resize(1024, 700)
    page.fit(force=True)
    QApplication.processEvents()
    page._more_menu.clear()
    page._more_menu.addAction("Overflow Action")
    pop = page.show_more_popover()
    try:
        assert isinstance(pop, StudioPopover)
        assert pop._geo_anim.duration() == motion.token_ms("dur-fast")
        assert pop._geo_anim.startValue().width() < pop._geo_anim.endValue().width()
    finally:
        pop.close_popover(restore_focus=False, animate=False)


def test_pulse_and_stack_slide_safe_when_triggered_twice(app) -> None:
    """Reusing QVariantAnimation must replace old on_value slot so deleted overlays are never called."""
    from ui import motion

    host = QWidget()
    _track(host)
    host.resize(300, 120)
    chip = QLabel("OK", host)
    chip.setGeometry(10, 10, 80, 28)
    host.show()
    QApplication.processEvents()

    motion.pulse_widget_once(chip)
    anim = chip._motion_anims["pulse_once"]
    anim.setCurrentTime(anim.duration())
    QTest.qWait(anim.duration() + 40)
    QApplication.processEvents()

    # Second pulse must NOT hit the deleted first _PulseOverlay
    motion.pulse_widget_once(chip)
    anim2 = chip._motion_anims["pulse_once"]
    assert anim2 is anim
    anim2.setCurrentTime(anim2.duration() // 2)
    QApplication.processEvents()
    anim2.stop()


def test_app_dialog_motion_filter_animates_dialogs_but_skips_command_palette(app) -> None:
    from ui import motion
    from ui.widgets.command_palette import CommandPaletteDialog

    motion.install_app_motion(app)

    dlg = QDialog()
    _track(dlg)
    dlg.resize(320, 200)
    dlg.show()
    op_anim = getattr(dlg, "_dialog_open_op_anim", None)
    assert isinstance(op_anim, QPropertyAnimation)
    assert op_anim.duration() == motion.token_ms("dur-base")
    dlg.close()

    pal = CommandPaletteDialog()
    _track(pal)
    assert pal.property("instantOpen") is True
    pal.open_mode("")
    assert getattr(pal, "_dialog_open_op_anim", None) is None
    assert getattr(pal, "_dialog_open_pos_anim", None) is None
    pal.close()


def test_crossfade_widget_and_workspace_workbench_transitions(teacher_win) -> None:
    from ui import motion
    from contracts.enums import WorkbenchMode

    w = QWidget()
    _track(w)
    w.resize(240, 140)
    w.show()
    QApplication.processEvents()

    motion.crossfade_widget(w, token="t-fast")
    anim = w._motion_anims["crossfade"]
    assert anim.duration() == motion.token_ms("t-fast")
    # Re-trigger rapidly (must safely replace previous overlay)
    motion.crossfade_widget(w, token="t-fast")
    assert w._motion_anims["crossfade"] is anim
    anim.setCurrentTime(anim.duration())
    QTest.qWait(anim.duration() + 40)
    QApplication.processEvents()

    # Reduced motion skips crossfade
    motion.set_reduced_motion_provider(lambda: True)
    prev_ov = getattr(w, "_crossfade_overlay", None)
    motion.crossfade_widget(w, token="t-fast")
    assert getattr(w, "_crossfade_overlay", None) is prev_ov
    motion.set_reduced_motion_provider(lambda: False)

    # Switching workbench modes runs cleanly
    wb = teacher_win.workbench
    wb.set_mode(WorkbenchMode.NOTES)
    wb.set_mode(WorkbenchMode.BOARD)
    wb.set_mode(WorkbenchMode.IMAGE)
    wb.set_mode(WorkbenchMode.CODE)
    QApplication.processEvents()


def test_presenter_drawer_and_end_bar_animate_smoothly(app) -> None:
    from ui import motion
    from ui.presenter_drawer import COLLAPSED_W, EXPANDED_W, SlideDrawer
    from ui.presenter_window import PresenterWindow

    drawer = SlideDrawer()
    _track(drawer)
    drawer.resize(COLLAPSED_W, 400)
    drawer.show()
    QApplication.processEvents()

    drawer.set_expanded(True)
    assert drawer.expanded is True
    anim = drawer._width_anim
    assert anim.duration() == motion.token_ms("dur-base")
    assert anim.endValue() == EXPANDED_W
    anim_id = id(anim)

    # Interrupt mid-flight and collapse shorter
    anim.setCurrentTime(anim.duration() // 2)
    drawer.set_expanded(False)
    assert id(drawer._width_anim) == anim_id
    assert drawer._width_anim.duration() == motion.exit_ms(motion.token_ms("dur-base"))
    assert drawer._width_anim.endValue() == COLLAPSED_W

    # Reduced motion is instant
    motion.set_reduced_motion_provider(lambda: True)
    drawer.set_expanded(True)
    assert drawer.width() == EXPANDED_W
    motion.set_reduced_motion_provider(lambda: False)

    # PresenterWindow end bar switches cleanly
    pw = PresenterWindow()
    _track(pw)
    pw.resize(1000, 620)
    pw.show()
    QApplication.processEvents()
    pw.ask_end()
    assert pw.asking_end is True
    pw.keep_presenting()
    assert pw.asking_end is False


def test_visible_problems_button_shakes_and_ribbon_buttons_have_press_feedback(teacher_win) -> None:
    from ui import motion
    from ui.widgets.ribbon import RibbonButton

    btn_p = teacher_win.btn_problems
    assert hasattr(btn_p, "set_shake_offset")
    orig_pos = btn_p.pos()
    motion.shake_widget_once(btn_p)
    assert btn_p._shake_anim.duration() == motion.token_ms("shake")
    assert btn_p._shake_anim.loopCount() == 1
    assert btn_p.pos() == orig_pos

    # RibbonButton and CommandRow primary buttons have press feedback installed
    row = teacher_win.ribbon_chrome.command_row
    for b in (row.btn_file, row.btn_run, row.btn_present, row.btn_help):
        assert hasattr(b, "_press_feedback_filter"), b.objectName()
    rib_btns = teacher_win.ribbon_chrome.findChildren(RibbonButton)
    assert rib_btns and all(hasattr(b, "_press_feedback_filter") for b in rib_btns[:10])

    # Ribbon overlay animated exit is shorter than open
    rc = teacher_win.ribbon_chrome
    rc.set_display("classic", "tabs_only")
    teacher_win.show()
    QApplication.processEvents()
    rc.open_overlay()
    open_dur = rc._anim.duration()
    assert open_dur == motion.token_ms("dur-fast")
    rc.close_overlay(animate=True)
    assert rc._anim.duration() == motion.exit_ms(open_dur)
    rc.close_overlay(animate=False)


def test_ai_studio_page_shimmer_and_bottom_panel_toggle_motion(app, tmp_path: Path) -> None:
    from theme.tokens import ThemeTokens
    from ui import motion
    from ui.panes.bottom_panel import BottomPanel
    from ui.widgets.shared_chrome import ThumbnailCard

    # AIStudioPage uses ShimmerLabel
    from ui.ai_studio_page import AIStudioPage

    from unittest.mock import MagicMock

    svc = MagicMock()
    svc.state.chats = []
    svc.state.extra = {}
    svc.state.built_files = {}
    svc.state.plan = None
    svc.state.validation = None
    page = AIStudioPage(svc)
    _track(page)
    assert isinstance(page.lbl_status, motion.ShimmerLabel)
    page.lbl_status.set_shimmering(True)
    assert page.lbl_status.is_shimmer_running()
    motion.set_reduced_motion_provider(lambda: True)
    page.lbl_status.set_shimmering(True)
    assert not page.lbl_status.is_shimmer_running()
    motion.set_reduced_motion_provider(lambda: False)

    # BottomPanel chevron icon swaps on collapse
    bp = BottomPanel(ThemeTokens.load(REPO_ROOT / "design" / "design_tokens.json"))
    _track(bp)
    bp.show()
    QApplication.processEvents()
    bp.set_collapsed(True)
    assert hasattr(bp.btn_toggle, "_icon_swap_anim")
    bp.set_collapsed(False)

    # ThumbnailCard hover lift animates -2 px on enter and stays 0 on touch/reduced
    card = ThumbnailCard("Blank", "Empty lesson")
    _track(card)
    card.show()
    QApplication.processEvents()
    ev = QEnterEvent(QPointF(10.0, 10.0), QPointF(10.0, 10.0), QPointF(10.0, 10.0))
    card.enterEvent(ev)
    assert card._hover_anim.endValue() == pytest.approx(-2.0)
    card.leaveEvent(QEvent(QEvent.Type.Leave))
    assert card._hover_anim.endValue() == pytest.approx(0.0)
    motion.set_touch_mode_provider(lambda: True)
    card.enterEvent(ev)
    assert card._hover_lift == pytest.approx(0.0)
    motion.set_touch_mode_provider(lambda: False)

