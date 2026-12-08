from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from theme.palette import ThemeManager, build_palette, build_stylesheet, pick_font
from theme.tokens import ThemeTokens


def _tokens() -> ThemeTokens:
    return ThemeTokens.load(Path("design/design_tokens.json"))


def test_palette_maps_roles_for_both_modes(app) -> None:
    for mode in ("light", "dark"):
        palette = build_palette(_tokens(), mode)
        assert palette.color(QPalette.ColorRole.Window) == QColor(_tokens().color(mode, "bg"))
        assert palette.color(QPalette.ColorRole.Highlight) == QColor(_tokens().color(mode, "accent"))


def test_stylesheet_colors_come_from_tokens() -> None:
    tokens = _tokens()
    stylesheet = build_stylesheet(tokens, "light")
    values = set(tokens.colors("light").values())
    assert all(color.upper() in {value.upper() for value in values} for color in re.findall(r"#[0-9A-Fa-f]{6}", stylesheet))
    assert f"min-height: {_tokens().size('toolbar')}px" in build_stylesheet(tokens, "light", touch=True)


def test_system_mode_and_high_contrast_use_platform_palette(app) -> None:
    tokens = _tokens()
    manager = ThemeManager(app, tokens, high_contrast=lambda: True, system_dark=lambda: True)
    assert manager.apply("system") == "dark"
    assert app.palette() == app.style().standardPalette()
    assert "#" not in app.styleSheet()


def test_pick_font_uses_last_family_fallback() -> None:
    assert pick_font(("Missing One", "Missing Two"), available=lambda: ["Other"]) == "Missing Two"


def test_palette_source_has_no_literal_color() -> None:
    source = Path("theme/palette.py").read_text(encoding="utf-8")
    assert re.search(r"#[0-9A-Fa-f]{3,8}", source) is None
