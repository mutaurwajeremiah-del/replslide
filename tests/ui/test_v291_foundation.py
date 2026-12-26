"""v2.9.1 foundation: graphite colours, six accents, pill shapes, and grey selected rows."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from contracts.settings_schema import SETTINGS_BY_KEY
from theme.palette import ThemeManager, build_stylesheet
from theme.tokens import ACCENT_NAMES, ThemeTokens, contrast_ratio

MODES = ("dark", "light")


@pytest.fixture(scope="module")
def tokens() -> ThemeTokens:
    return ThemeTokens.load(Path("design/design_tokens.json"))


DRAWN_DARK = {
    "chrome-bg": "#17181A", "bg": "#1F2023", "surface": "#26272B", "surface-sunken": "#17181A",
    "surface-elevated": "#323439", "surface-hover": "#35373B", "surface-active": "#3D3F44", "control": "#2B2C30",
    "border": "#3B3D41", "border-strong": "#8A8C90", "text": "#F2F0E9", "text-muted": "#B0B0AC",
    "text-disabled": "#8A8C90", "accent": "#6B98FF", "accent-subtle": "#37393D", "accent-tint": "#31394D",
    "on-accent": "#1B1C1F", "success": "#7FD6A4", "warning": "#F2B866", "error": "#FF7A6B",
    "success-bg": "#2E3D38", "warning-bg": "#41382F", "error-bg": "#432E2F", "stage-letterbox": "#101113",
    "ed-bg": "#1A1B1E", "ed-gutter-bg": "#1A1B1E", "ed-text": "#F2F0E9", "ed-comment": "#8A8C90",
    "ed-keyword": "#8FB4FF", "ed-string": "#A9D58A", "ed-number": "#F2B866", "ed-function": "#8ADCE6",
    "ed-control": "#C9A6FF",
}


def test_the_dark_colours_are_the_drawn_ones(tokens) -> None:
    colors = tokens.colors("dark")
    assert {k: colors.get(k) for k in DRAWN_DARK} == DRAWN_DARK


def test_light_and_dark_name_the_same_colours(tokens) -> None:
    assert set(tokens.colors("light")) == set(tokens.colors("dark"))


def test_the_light_greys_are_neutral_not_blue(tokens) -> None:
    colors = tokens.colors("light")
    for key in ("chrome-bg", "bg", "surface-sunken", "surface-hover", "surface-active", "border", "accent-subtle"):
        value = colors[key]
        red, blue = int(value[1:3], 16), int(value[5:7], 16)
        assert red >= blue, f"{key} {value} leans blue"


# -- accent -----------------------------------------------------------------------------------


def test_the_accent_setting_offers_six_colours_and_starts_blue() -> None:
    spec = SETTINGS_BY_KEY["appearance.accent"]
    assert spec.default == "blue"
    assert tuple(spec.choices) == ACCENT_NAMES == ("blue", "purple", "green", "amber", "coral", "ivory")


def test_the_drawn_accents_are_used_in_the_dark_theme(tokens) -> None:
    drawn = ("#6B98FF", "#B48CFF", "#4FC98E", "#F2B866", "#FF8A7A", "#F2F0E9")
    assert tuple(tokens.colors("dark", accent=name)["accent"] for name in ACCENT_NAMES) == drawn


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("name", ACCENT_NAMES)
def test_every_accent_is_readable(tokens, mode: str, name: str) -> None:
    c = tokens.colors(mode, accent=name)
    for foreground, background, least in (
        ("on-accent", "accent", 4.5), ("on-accent", "accent-hover", 4.5),
        ("text", "accent-tint", 4.5), ("text-muted", "accent-tint", 4.5),
        ("accent", "chrome-bg", 4.5), ("accent", "bg", 4.5), ("accent", "surface", 4.5),
        ("accent", "accent-tint", 3.0), ("accent", "surface-elevated", 3.0),
        ("accent", "accent-subtle", 3.0), ("accent", "surface-active", 3.0),  # small icons on grey rows
    ):
        ratio = contrast_ratio(c[foreground], c[background])
        assert ratio >= least, f"{mode} {name}: {foreground} on {background} is {ratio:.2f}"


@pytest.mark.parametrize("mode", MODES)
def test_text_is_readable_on_every_surface(tokens, mode: str) -> None:
    c = tokens.colors(mode)
    for background in ("chrome-bg", "bg", "surface", "surface-sunken", "surface-elevated", "surface-hover",
                       "surface-active", "accent-subtle", "control"):
        for foreground in ("text", "text-muted"):
            assert contrast_ratio(c[foreground], c[background]) >= 4.5, (mode, foreground, background)
    for state in ("success", "warning", "error"):
        for background in (f"{state}-bg", "chrome-bg", "bg", "surface"):
            assert contrast_ratio(c[state], c[background]) >= 4.5, (mode, state, background)


def test_changing_the_accent_changes_the_app_at_once_and_leaves_selected_rows_grey(app, tokens) -> None:
    manager = ThemeManager(app, tokens)
    manager.apply("dark")
    blue = manager.colors()
    seen: list[str] = []
    manager.theme_changed.connect(seen.append)
    manager.apply("dark", accent="green")
    green = manager.colors()
    try:
        assert green["accent"] == "#4FC98E" and seen == ["dark"]
        assert green["accent"] in app.styleSheet() and blue["accent"] not in app.styleSheet()
        assert green["accent-subtle"] == blue["accent-subtle"]
    finally:
        manager.apply("dark", accent="blue")


# -- shapes -----------------------------------------------------------------------------------


def test_the_shapes_are_the_drawn_ones(tokens) -> None:
    assert (tokens.radius("panel"), tokens.radius("popover"), tokens.radius("dialog"), tokens.radius("card")) == (22, 20, 26, 18)
    assert (tokens.size("panel_gap"), tokens.size("command_row"), tokens.size("status_bar")) == (8, 50, 28)
    assert (tokens.size("control_height"), tokens.size("control_height_touch"), tokens.size("splitter_hit")) == (32, 42, 10)


def _rules(sheet: str) -> list[tuple[str, dict[str, str]]]:
    sheet = re.sub(r"/\*.*?\*/", "", sheet, flags=re.S)
    out = []
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", sheet):
        pairs = (part.split(":", 1) for part in body.split(";") if ":" in part)
        out.append((" ".join(selector.split()), {k.strip(): v.strip() for k, v in pairs}))
    return out


def _declared(rules, selector: str, prop: str) -> str:
    found = [decl[prop] for sel, decl in rules if prop in decl and selector in [s.strip() for s in sel.split(",")]]
    assert found, f"{selector} never sets {prop}"
    return found[-1]


@pytest.mark.parametrize("selector", ["QPushButton", "QLineEdit", "QComboBox", "QSpinBox"])
def test_buttons_and_fields_are_pills(tokens, selector: str) -> None:
    rules = _rules(build_stylesheet(tokens, "dark"))
    height = int(_declared(rules, selector, "min-height").removesuffix("px"))
    radius = int(_declared(rules, selector, "border-radius").removesuffix("px"))
    # Qt adds the border to the height, and squares a corner whose radius is over half the box.
    assert height + 2 == tokens.size("control_height")
    assert radius == tokens.size("control_height") // 2


@pytest.mark.parametrize("mode", MODES)
def test_no_style_puts_accent_text_on_a_selected_or_hovered_row(tokens, mode: str) -> None:
    c = tokens.colors(mode)
    grey = {c["accent-subtle"], c["surface-active"], c["surface-hover"]}
    bad = [sel for sel, d in _rules(build_stylesheet(tokens, mode))
           if d.get("color") == c["accent"] and d.get("background") in grey]
    assert bad == []


def test_selected_rows_tabs_and_menu_items_carry_no_accent(tokens) -> None:
    c = tokens.colors("dark")
    for sel, decl in _rules(build_stylesheet(tokens, "dark")):
        if re.search(r"::(item|tab):selected|#ribbonTab:checked|#modeTabButton:checked|#segmented QToolButton:checked", sel) and "focus" not in sel:
            if "#matchList" in sel:
                continue  # the chosen match of a formula is a chosen card, drawn in the accent (Math Ink)
            assert not any(c["accent"] in value for value in decl.values()), sel


# -- small parts ------------------------------------------------------------------------------


def test_a_checked_icon_is_text_coloured_not_accent() -> None:
    from ui import chrome

    assert chrome._ROLES["muted"][1] == "text" and chrome._ROLES["text"][1] == "text"


def test_painted_controls_fall_back_to_the_drawn_dark_colours(tokens) -> None:
    from ui.studio_art import _FALLBACK_RGB
    from ui.widgets.shared_chrome import token_qcolor

    dark = tokens.colors("dark")
    for key in ("chrome-bg", "bg", "surface", "surface-elevated", "border", "text", "text-muted", "accent", "accent-subtle"):
        assert token_qcolor(key, {}).name().upper() == dark[key], key
    for key, rgb in _FALLBACK_RGB.items():
        assert "#%02X%02X%02X" % rgb == dark[key], key


def test_menus_and_lists_that_pop_up_can_have_round_corners(app) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QComboBox, QMenu

    from ui.motion import install_app_motion

    install_app_motion(app)
    menu = QMenu()
    menu.addAction("Open")
    menu.ensurePolished()
    combo = QComboBox()
    combo.addItems(["C", "Python"])
    popup = combo.view().window()
    popup.ensurePolished()
    for window in (menu, popup):
        assert window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert window.windowFlags() & Qt.WindowType.NoDropShadowWindowHint
