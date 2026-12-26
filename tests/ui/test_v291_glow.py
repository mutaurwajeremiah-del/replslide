"""v2.9.1: filled panels, and the soft light behind them that follows the slide."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget

from theme.tokens import ThemeTokens, contrast_ratio
from ui import motion
from ui.widgets import glow
from ui.widgets.glow import SlideLight, install_backdrop, install_panel

W, H = 1366, 736


@pytest.fixture(scope="module")
def tokens() -> ThemeTokens:
    return ThemeTokens.load(Path("design/design_tokens.json"))


@pytest.fixture
def still():
    """No fades, so each picture is the finished one."""
    motion.set_reduced_motion_provider(lambda: True)
    yield
    motion.set_reduced_motion_provider(lambda: False)


def _slide(tmp_path, rgb, name="s.png") -> str:
    img = QImage(320, 180, QImage.Format.Format_RGB32)
    img.fill(QColor(*rgb))
    path = tmp_path / name
    assert img.save(str(path))
    return str(path)


def _window(colors) -> tuple[QWidget, QWidget, SlideLight]:
    light = SlideLight()
    light.set_colors(colors)
    back = QWidget()
    back.resize(W, H)
    install_backdrop(back, light)
    panel = QWidget(back)
    panel.setGeometry(764, 52, 594, 518)
    install_panel(panel, light, radius=22)
    back.show()
    QApplication.processEvents()
    return back, panel, light


def _picture(w: QWidget) -> QImage:
    """The widget, one picture point per window point whatever the screen's scaling is."""
    img = w.grab().toImage()
    img.setDevicePixelRatio(1.0)
    return img.scaled(w.size())


def _pixel(w: QWidget, x: int, y: int) -> QColor:
    return _picture(w).pixelColor(x, y)


def test_off_paints_flat_panels_and_no_gradient_at_all(app, tokens, tmp_path, monkeypatch, still) -> None:
    colors = tokens.colors("dark")
    back, panel, light = _window(colors)
    light.set_slide(_slide(tmp_path, (34, 68, 219)))
    light.set_enabled(False)
    monkeypatch.setattr(glow, "_paint_lights", lambda *_a, **_k: pytest.fail("a gradient was painted with the glow off"))
    img = _picture(back)
    assert img.pixelColor(1, 1).name().upper() == colors["chrome-bg"]
    assert img.pixelColor(764 + 300, 52 + 200).name().upper() == colors["bg"]
    back.close()


def test_a_blue_slide_lights_the_panels_blue_and_a_green_one_green(app, tokens, tmp_path, still) -> None:
    back, panel, light = _window(tokens.colors("dark"))
    flat = QColor(tokens.colors("dark")["bg"])
    light.set_slide(_slide(tmp_path, (34, 68, 219)))
    blue = _pixel(back, 764 + 290, 52 + 250)
    light.set_slide(_slide(tmp_path, (18, 150, 105), "g.png"))
    green = _pixel(back, 764 + 290, 52 + 250)
    assert blue.blue() - blue.red() >= 15 and blue.blue() > blue.green()
    assert green.green() - flat.green() > green.blue() - flat.blue() >= 0 and green.green() - green.red() >= 10
    assert blue.lightness() < 80 and green.lightness() < 80  # black stays dominant
    back.close()


def test_a_white_slide_gives_a_faint_neutral_light(app, tokens, tmp_path, still) -> None:
    colors = tokens.colors("dark")
    back, panel, light = _window(colors)
    light.set_slide(_slide(tmp_path, (255, 255, 255)))
    seen, flat = _pixel(back, 764 + 290, 52 + 250), QColor(colors["bg"])
    assert 0 < seen.lightness() - flat.lightness() <= 14
    assert abs(seen.red() - seen.blue()) <= 8
    back.close()


def test_the_light_runs_on_from_one_panel_to_the_next(app, tokens, tmp_path, still) -> None:
    """Drawn in window coordinates: both sides of a gap have the same light."""
    light = SlideLight()
    light.set_colors(tokens.colors("dark"))
    light.set_slide(_slide(tmp_path, (34, 68, 219)))
    back = QWidget()
    back.resize(W, H)
    row = QHBoxLayout(back)
    row.setContentsMargins(8, 8, 8, 8)
    row.setSpacing(8)
    panels = [QWidget(back) for _ in range(3)]
    for p in panels:
        install_panel(p, light, radius=22)
        row.addWidget(p, 1)
    back.show()
    QApplication.processEvents()
    img = _picture(back)
    for left, right in zip(panels, panels[1:]):
        a = img.pixelColor(left.geometry().right() - 1, H // 2)
        b = img.pixelColor(right.geometry().left() + 1, H // 2)
        assert max(abs(a.red() - b.red()), abs(a.green() - b.green()), abs(a.blue() - b.blue())) <= 4
    back.close()


def test_panels_have_round_corners(app, tokens, still) -> None:
    colors = tokens.colors("dark")
    back, panel, light = _window(colors)
    light.set_enabled(False)
    img = _picture(back)
    assert img.pixelColor(764, 52).name().upper() == colors["chrome-bg"]
    assert img.pixelColor(764 + 22, 52 + 22).name().upper() == colors["bg"]
    back.close()


@pytest.mark.parametrize("mode", ["dark", "light"])
@pytest.mark.parametrize("rgb", [(34, 68, 219), (18, 150, 105), (255, 208, 40), (230, 40, 40), (200, 60, 220), (40, 220, 230), (255, 255, 255)])
def test_text_stays_readable_at_the_brightest_point(app, tokens, tmp_path, mode, rgb, still) -> None:
    colors = tokens.colors(mode)
    back, panel, light = _window(colors)
    light.set_slide(_slide(tmp_path, rgb))
    img = _picture(back)
    worst = {"text": 99.0, "text-muted": 99.0}
    spots = [panel.geometry().topLeft() + QPoint(x, y) for x in range(24, 580, 24) for y in range(24, 500, 24)]
    spots += [QPoint(x, y) for x in range(16, W - 16, 24) for y in (12, 25, 40, H - 24, H - 14, H - 6)]  # command row, status bar
    for spot in spots:
        under = img.pixelColor(spot).name()
        for key in worst:
            worst[key] = min(worst[key], contrast_ratio(colors[key], under))
    back.close()
    assert worst["text"] >= 7 and worst["text-muted"] >= 4.5, worst


def test_changing_slide_fades_and_can_be_interrupted(app, tokens, tmp_path) -> None:
    light = SlideLight()
    light.set_colors(tokens.colors("dark"))
    motion.set_reduced_motion_provider(lambda: False)
    light.set_slide(_slide(tmp_path, (34, 68, 219)))
    light.set_slide(_slide(tmp_path, (18, 150, 105), "g.png"))
    assert light.fading and 250 <= light.fade_ms() <= 350
    light.set_slide(_slide(tmp_path, (220, 40, 40), "r.png"))
    light.finish()
    assert not light.fading and light.colour.red() > light.colour.blue()


def test_nothing_moves_with_reduced_motion(app, tokens, tmp_path, still) -> None:
    light = SlideLight()
    light.set_slide(_slide(tmp_path, (34, 68, 219)))
    light.set_slide(_slide(tmp_path, (18, 150, 105), "g.png"))
    assert not light.fading and light.colour.green() > light.colour.blue()


def test_the_colour_of_a_slide_is_worked_out_once(app, tmp_path, monkeypatch, still) -> None:
    calls = []
    real = glow.main_colour
    monkeypatch.setattr(glow, "main_colour", lambda px: calls.append(1) or real(px))
    light = SlideLight()
    a, b = _slide(tmp_path, (34, 68, 219)), _slide(tmp_path, (18, 150, 105), "g.png")
    for path in (a, b, a, a, b):
        light.set_slide(path)
    assert len(calls) == 2


def test_nothing_is_repainted_while_nothing_changes(app, tokens, tmp_path, monkeypatch, still) -> None:
    back, panel, light = _window(tokens.colors("dark"))
    path = _slide(tmp_path, (34, 68, 219))
    light.set_slide(path)
    back.grab()
    renders = []
    real = glow._paint_lights
    monkeypatch.setattr(glow, "_paint_lights", lambda *a, **k: renders.append(1) or real(*a, **k))
    changed = []
    light.changed.connect(lambda: changed.append(1))
    light.set_slide(path)
    back.grab()
    back.grab()
    assert renders == [] and changed == []
    back.close()


def test_high_contrast_and_battery_saver_switch_it_off(app) -> None:
    assert glow.glow_allowed(wanted=True, high_contrast=False, battery_saver=False)
    for off in ({"wanted": False}, {"high_contrast": True}, {"battery_saver": True}):
        assert not glow.glow_allowed(**{"wanted": True, "high_contrast": False, "battery_saver": False, **off})


# -- in the real window ------------------------------------------------------------------------


def test_the_setting_turns_the_light_on_and_off_at_once(shared_win) -> None:
    settings = shared_win.controller.settings
    assert shared_win.slide_light.enabled
    try:
        settings.set("appearance.background_glow", False)
        shared_win._apply_all_settings_and_theme()
        assert not shared_win.slide_light.enabled
    finally:
        settings.set("appearance.background_glow", True)
        shared_win._apply_all_settings_and_theme()
    assert shared_win.slide_light.enabled


def test_the_light_follows_the_slide_on_screen(shared_win, tmp_path, monkeypatch) -> None:
    from dataclasses import replace

    from contracts.view_states import SlideSummary

    state = shared_win.controller.presentation.view_state()
    path = _slide(tmp_path, (34, 68, 219))
    slides = tuple(replace(s, thumbnail_path=path) for s in state.slides) or (
        SlideSummary(index=1, title="One", thumbnail_path=path),)
    shared_win._on_presentation_state(replace(state, slides=slides, slide_index=slides[0].index))
    shared_win.slide_light.finish()
    colour = shared_win.slide_light.colour
    assert colour.blue() > colour.red() + 60
    shared_win._on_presentation_state(state)


def test_windows_battery_saver_is_read(monkeypatch) -> None:
    from ui import display_manager

    assert display_manager.battery_saver_on() in (True, False)


def test_projector_windows_are_never_lit(shared_win) -> None:
    import inspect

    from ui import projector_code, projector_mirror, projector_output, stage_mode

    for module in (projector_code, projector_mirror, projector_output, stage_mode):
        assert "SlideLight" not in inspect.getsource(module) and "install_panel" not in inspect.getsource(module)


def test_home_has_one_light_and_the_workspace_has_two(shared_win) -> None:
    from ui.widgets.glow import BACKDROP, ONE_CORNER

    was = shared_win.pages.currentIndex()
    shared_win.pages.setCurrentIndex(0)
    assert shared_win.backdrop.lights == ONE_CORNER and len(ONE_CORNER) == 1
    shared_win.pages.setCurrentIndex(1)
    assert shared_win.backdrop.lights == BACKDROP
    shared_win.pages.setCurrentIndex(was)
