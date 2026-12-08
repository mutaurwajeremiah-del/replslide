from __future__ import annotations

import re
import time
from pathlib import Path

from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QWidget

from contracts.enums import AnnotationTool, TargetPane
from contracts.testing import FakeClock, FakeScheduler
from domain.annotations import Mark, SpotlightConfig
from theme.tokens import ThemeTokens
from ui.display_manager import DisplayManager
from ui.overlays.annotation_overlay import AnnotationOverlay
from ui.overlays.stage_overlay_window import StageOverlayWindow


def _colors() -> dict[str, str]:
    tokens = ThemeTokens.load(Path("design/design_tokens.json"))
    return {
        "red": tokens.annotation("red"),
        "green": tokens.annotation("green"),
        "highlight": tokens.annotation("highlight"),
    }


def test_spotlight_renders_clear_cutout_dim_surround_and_bright_marks(app) -> None:
    tokens = ThemeTokens.load(Path("design/design_tokens.json"))
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    overlay = AnnotationOverlay(TargetPane.STAGE, clock, scheduler, _colors())
    overlay.set_spotlight_tokens(tokens.spotlight())
    overlay.set_reduced_motion(True)
    overlay.resize(400, 300)
    overlay.configure_spotlight(
        SpotlightConfig(radius_pct=20, dim_pct=70, feather_px=0, ring=True)
    )
    overlay.set_spotlight_active(True, initial_point=(200.0, 150.0), pointer_inside=True)

    # Render over a bright white backing QImage to verify alpha cutout vs dim surround
    canvas = QImage(400, 300, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(QColor(255, 255, 255))
    painter = QPainter(canvas)
    overlay.render(painter, QPoint(0, 0))
    painter.end()

    centre_px = canvas.pixelColor(200, 150)
    corner_px = canvas.pixelColor(10, 10)
    # Inside hard-edge cutout must stay completely undimmed (bright white ~255)
    assert centre_px.red() >= 250 and centre_px.green() >= 250 and centre_px.blue() >= 250
    # Outside cutout must be dimmed by ~70% black (255 * 0.30 ~= 76)
    assert 55 <= corner_px.red() <= 95

    # Drawn mark outside cutout remains bright on top of dim layer (A-16)
    overlay._store.add(
        Mark(
            id="outside-circle",
            tool=AnnotationTool.RED_CIRCLE,
            pane=TargetPane.STAGE,
            points=(),
            bounds=(10.0, 10.0, 40.0, 40.0),
            color="red",
            width=6.0,
            created=clock.monotonic(),
            expires=None,
            halo=False,
        )
    )
    canvas2 = QImage(400, 300, QImage.Format.Format_ARGB32_Premultiplied)
    canvas2.fill(QColor(255, 255, 255))
    p2 = QPainter(canvas2)
    overlay.render(p2, QPoint(0, 0))
    p2.end()
    # Top edge of circle at (30, 10) must be bright red, not dimmed dark
    ring_top = canvas2.pixelColor(30, 10)
    overlay.close()
    assert ring_top.red() > 180 and ring_top.green() < 80


def test_spotlight_1920x1080_frame_render_budget_under_16ms(app) -> None:
    tokens = ThemeTokens.load(Path("design/design_tokens.json"))
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    overlay = AnnotationOverlay(TargetPane.STAGE, clock, scheduler, _colors())
    overlay.set_spotlight_tokens(tokens.spotlight())
    overlay.set_reduced_motion(True)
    overlay.resize(1920, 1080)
    overlay.set_spotlight_active(True, initial_point=(960.0, 540.0), pointer_inside=True)

    surface = QImage(1920, 1080, QImage.Format.Format_ARGB32_Premultiplied)
    # Warm up sprite cache once
    p_warm = QPainter(surface)
    overlay.render(p_warm, QPoint(0, 0))
    p_warm.end()

    # Measure 10 consecutive pointer moves + dirty-rect renders
    t0 = time.perf_counter()
    for i in range(10):
        old_b = overlay._current_spotlight_bounds()
        overlay.spotlight_machine.pointer_move(500.0 + i * 35.0, 400.0 + i * 15.0, inside=True)
        new_b = overlay._current_spotlight_bounds()
        p = QPainter(surface)
        if old_b is not None and new_b is not None:
            x0 = int(min(old_b[0], new_b[0]))
            y0 = int(min(old_b[1], new_b[1]))
            x1 = int(max(old_b[0] + old_b[2], new_b[0] + new_b[2]))
            y1 = int(max(old_b[1] + old_b[3], new_b[1] + new_b[3]))
            p.setClipRect(x0, y0, x1 - x0, y1 - y0)
        overlay._paint_spotlight(p)
        p.end()
    avg_ms = ((time.perf_counter() - t0) / 10.0) * 1000.0
    overlay.close()
    assert avg_ms < 16.0


def test_stage_overlay_window_and_display_manager(app) -> None:
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    host = QWidget()
    host.resize(320, 180)
    host.show()

    stage_win = StageOverlayWindow(clock, scheduler, _colors(), host)
    stage_win.attach_widget(host)
    assert stage_win.is_click_through

    stage_win.overlay.set_reduced_motion(True)
    stage_win.overlay.set_spotlight_active(True, initial_point=(160.0, 90.0), pointer_inside=True)
    stage_win.sync_geometry_and_styles()
    assert stage_win.isVisible()
    assert stage_win.width() == 320 and stage_win.height() == 180

    stage_win.detach()
    assert not stage_win.isVisible()
    stage_win.close()
    host.close()

    dm = DisplayManager()
    descs = dm.descriptors()
    assert len(descs) >= 1
    rect = dm.select_stage_geometry()
    assert rect.width() > 0 and rect.height() > 0


def test_overlay_and_display_sources_contain_no_hex_literals() -> None:
    for rel in (
        "ui/overlays/annotation_overlay.py",
        "ui/overlays/stage_overlay_window.py",
        "ui/display_manager.py",
    ):
        source = Path(rel).read_text(encoding="utf-8")
        assert re.search(r"#[0-9A-Fa-f]{3,8}", source) is None, rel
