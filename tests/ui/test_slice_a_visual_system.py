"""Slice A verification: v2.0 design tokens, WCAG AA contrast, reduced-motion timing,
squircle surfaces, StudioPopover single- vs double-click-outside rules, ThumbnailCard,
RibbonCardShell, ToolTabRegistry, and screen-clamped dialogs.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QWidget

from theme.tokens import ThemeTokens
from ui.widgets.shared_chrome import (
    PopoverItem,
    RibbonCardShell,
    SquircleFrame,
    StudioPopover,
    ThumbnailCard,
    ToolTabRegistry,
    clamp_dialog_to_screen,
    motion_duration,
    set_reduced_motion_provider,
    squircle_path,
)


def _tokens() -> ThemeTokens:
    return ThemeTokens.load(Path("design/design_tokens.json"))


def test_v2_tokens_radii_typography_motion_and_wcag_contrast() -> None:
    tokens = _tokens()
    assert tokens.validate_contrast() == []

    assert tokens.radius("r-sm") == 10
    assert tokens.radius("r-md") == 16
    assert tokens.radius("r-lg") == 18
    assert tokens.radius("r-xl") == 22

    assert tokens.font_px("caption") == 11
    assert tokens.font_px("label") == 12
    assert tokens.font_px("body") == 13
    assert tokens.font_px("title") == 16
    assert tokens.font_px("heading") == 20
    assert tokens.font_px("greeting") == 24

    assert tokens.motion_ms("t-fast") == 120
    assert tokens.motion_ms("t-med") == 180
    assert tokens.motion_ms("t-slow") == 220
    assert tokens.motion_ms("rail-hover-delay") == 2000
    assert tokens.effective_motion_ms("t-slow", reduced_motion=False) == 220
    assert tokens.effective_motion_ms("t-slow", reduced_motion=True) == 0
    assert tokens.press_scale() == 0.97


def test_reduced_motion_makes_motion_duration_instant() -> None:
    try:
        set_reduced_motion_provider(lambda: False)
        assert motion_duration(180) == 180
        set_reduced_motion_provider(lambda: True)
        assert motion_duration(180) == 0
    finally:
        set_reduced_motion_provider(lambda: False)


def test_squircle_surface_and_selective_corners(app) -> None:
    full = squircle_path(QRectF(0, 0, 200, 120), 16.0, corners=(True, True, True, True))
    left_only = squircle_path(QRectF(0, 0, 200, 120), 16.0, corners=(True, False, False, True))
    assert not full.isEmpty()
    assert not left_only.isEmpty()

    frame = SquircleFrame(radius=16, corners=(True, False, False, True), studio_gradient=True)
    frame.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    frame.resize(320, 180)
    frame.show()
    QApplication.processEvents()
    pix = frame.grab()
    assert not pix.isNull()
    frame.close()


def test_studio_popover_keyboard_and_double_click_outside_rule(app) -> None:
    host = QWidget()
    host.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    host.setGeometry(100, 100, 600, 400)
    anchor = QPushButton("Readiness", host)
    anchor.setGeometry(10, 120, 40, 40)
    host.show()

    triggered: list[str] = []
    pop = StudioPopover(host, anchor=anchor, close_on_double_outside_click=True)
    pop.set_items(
        [
            PopoverItem("Re-check", on_trigger=lambda: triggered.append("recheck"), shortcut="F5"),
            PopoverItem("Disabled action", enabled=False, disabled_reason="Open a project first."),
            PopoverItem("Details", on_trigger=lambda: triggered.append("details")),
        ]
    )
    pop.popup_beside(anchor, side="right")
    QApplication.processEvents()
    assert pop.isVisible()
    assert pop.row_widgets[1].toolTip() == "Open a project first."

    # Single click outside MUST NOT close a double-click-outside popover (Section 2.2).
    outside_pt = QPoint(host.mapToGlobal(QPoint(550, 350)))
    assert pop.handle_outside_mouse_event(QEvent.Type.MouseButtonPress, outside_pt) is False
    assert pop.isVisible()

    # Double-click outside MUST close it.
    assert pop.handle_outside_mouse_event(QEvent.Type.MouseButtonDblClick, outside_pt) is True
    assert not pop.isVisible()

    # Re-open and drive via keyboard: Down -> Enter triggers first item and closes.
    pop.popup_beside(anchor, side="right")
    QApplication.processEvents()
    QApplication.sendEvent(pop, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier))
    QApplication.sendEvent(pop, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert triggered == ["recheck"]
    assert not pop.isVisible()
    host.close()


def test_thumbnail_cards_ribbon_shell_tool_tabs_and_dialog_clamp(app) -> None:
    motifs = (
        "blank",
        "import",
        "live_coding",
        "python_lesson",
        "algorithm_race",
        "visualise",
        "chalk_talk",
        "lab_practical",
        "interactive_class",
        "debugging",
        "more",
    )
    for motif in motifs:
        card = ThumbnailCard("Template", "Short description", motif=motif, badge="C")
        card.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        card.show()
        assert not card.grab().isNull()
        card.close()

    ribbon = RibbonCardShell()
    assert ribbon.height() == 92
    ribbon.set_layout_mode("single")
    assert ribbon.height() == 40
    ribbon.set_layout_mode("classic")
    assert ribbon.height() == 92

    reg = ToolTabRegistry()
    spec = reg.register_or_activate("benchmark", "Benchmark", "bar-chart", lambda: QLabel("Bench"))
    assert ToolTabRegistry.is_tool_key(ToolTabRegistry.make_key("benchmark"))
    assert reg.get("benchmark") is spec
    assert len(reg.open_specs()) == 1
    reg.close("benchmark")
    assert reg.open_specs() == []
    # Re-opening preserves widget instance unless destroyed
    spec2 = reg.register_or_activate("benchmark", "Benchmark", "bar-chart", lambda: QLabel("Other"))
    assert spec2.widget is spec.widget

    dlg = QDialog()
    dlg.setMinimumSize(900, 900)
    geom = clamp_dialog_to_screen(dlg, size_tier="M", preferred_height=2000)
    screen = QApplication.primaryScreen()
    assert geom.height() <= int(screen.availableGeometry().height() * 0.90)
    dlg.close()
