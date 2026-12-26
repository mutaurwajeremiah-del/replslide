from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

from contracts.errors import ValidationError
from theme.qss import build_qss, chrome_icon_dir
from theme.tokens import ACCENT_NAMES, DEFAULT_ACCENT, ThemeTokens


def build_palette(tokens: ThemeTokens, mode: str, *, accent: str = DEFAULT_ACCENT) -> QPalette:
    """Build the standard Qt palette from the selected token mode."""
    colors = tokens.colors(mode, accent=accent)
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: "bg",
        QPalette.ColorRole.WindowText: "text",
        QPalette.ColorRole.Base: "ed-bg",
        QPalette.ColorRole.AlternateBase: "surface-sunken",
        QPalette.ColorRole.Text: "text",
        QPalette.ColorRole.Button: "surface",
        QPalette.ColorRole.ButtonText: "text",
        QPalette.ColorRole.Highlight: "accent",
        QPalette.ColorRole.HighlightedText: "on-accent",
        QPalette.ColorRole.PlaceholderText: "text-muted",
        QPalette.ColorRole.ToolTipBase: "surface",
        QPalette.ColorRole.ToolTipText: "text",
        QPalette.ColorRole.Link: "accent",
    }
    for role, key in roles.items():
        if key in colors:
            palette.setColor(role, QColor(colors[key]))
    return palette


def _stylesheet(
    tokens: ThemeTokens, mode: str, *, touch: bool, include_colors: bool, accent: str = DEFAULT_ACCENT
) -> str:
    colors = tokens.colors(mode, accent=accent)
    height_name = "toolbar" if touch else "control_height"
    height = tokens.size(height_name)
    register_bundled_fonts()
    ui_family = pick_font(tokens.stack("ui_stack"))
    try:
        body_px = max(12, min(16, tokens.font_px("body") + (2 if touch else 0)))
    except (ValidationError, KeyError, TypeError, ValueError):
        body_px = 14 + (2 if touch else 0)
    declarations = [
        f"QPushButton, QToolButton, QLineEdit {{ min-height: {height}px; }}",
        f"QMenuBar {{ min-height: {tokens.size('menu_bar')}px; }}",
        f"QStatusBar {{ min-height: {tokens.size('status_bar')}px; }}",
        "QStatusBar QToolButton { min-height: 22px; padding: 1px 8px; }",
    ]
    if include_colors:
        def _rad(key: str, fallback: int) -> int:
            try:
                return tokens.radius(key)
            except (ValidationError, KeyError, TypeError, ValueError):
                return fallback

        sizes = {
            "control": height,
            "radius": height // 2,  # a pill: half the height, whatever the height is
            "radius_sm": _rad("r-sm", 10),
            "radius_md": height // 2,
            "radius_large": _rad("r-lg", tokens.radius("dialog")),
            "radius_xl": _rad("r-xl", 22),
            "radius_popover": _rad("popover", 20),
            "tab": tokens.size("toolbar") if touch else tokens.size("tab_bar"),
        }
        declarations.append(
            build_qss(
                colors,
                sizes,
                touch=touch,
                icon_dir=chrome_icon_dir(colors, f"{mode}-{accent}"),
                font_family=ui_family,
                body_px=body_px,
            )
        )
    return "\n".join(declarations)


def build_stylesheet(
    tokens: ThemeTokens, mode: str, *, touch: bool = False, projector: bool = False, accent: str = DEFAULT_ACCENT
) -> str:
    """Return token-backed QSS for common controls; projector sizing is exposed by tokens.projector()."""
    del projector
    return _stylesheet(tokens, mode, touch=touch, include_colors=True, accent=accent)


_BUNDLED_FONTS_LOADED = False


def register_bundled_fonts() -> list[str]:
    """Register the OFL fonts shipped in resources/fonts once per process; return new families."""
    global _BUNDLED_FONTS_LOADED
    if _BUNDLED_FONTS_LOADED:
        return []
    _BUNDLED_FONTS_LOADED = True
    import sys
    from pathlib import Path

    roots = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    roots.append(Path(__file__).resolve().parents[1])
    families: list[str] = []
    for root in roots:
        folder = root / "resources" / "fonts"
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() not in {".ttf", ".otf"}:
                continue
            font_id = QFontDatabase.addApplicationFont(str(path))
            if font_id >= 0:
                families.extend(QFontDatabase.applicationFontFamilies(font_id))
        break
    return families


def pick_font(families: tuple[str, ...], *, available: Optional[Callable[[], list[str]]] = None) -> str:
    """Pick the first installed font in a stack, falling back to the stack's final entry."""
    installed = available() if available is not None else QFontDatabase.families()
    by_casefold = {name.casefold(): name for name in installed}
    for family in families:
        if family.casefold() in by_casefold:
            return by_casefold[family.casefold()]
    return families[-1] if families else ""


class ThemeManager(QObject):
    """Apply a token theme to an application and announce its effective mode."""

    theme_changed = Signal(str)

    def __init__(
        self,
        app: QApplication,
        tokens: ThemeTokens,
        *,
        high_contrast: Callable[[], bool] = lambda: False,
        system_dark: Callable[[], bool] = lambda: False,
    ) -> None:
        super().__init__()
        self._app = app
        self._tokens = tokens
        self._high_contrast = high_contrast
        self._system_dark = system_dark
        self._mode = "light"
        self._accent = DEFAULT_ACCENT

    def apply(
        self, preference: str = "system", *, touch: bool = False, projector: bool = False, accent: Optional[str] = None
    ) -> str:
        """Apply Fusion, the selected palette, token sizing and the matching UI font."""
        if preference not in {"system", "light", "dark"}:
            raise ValueError("preference must be system, light, or dark")
        self._mode = ("dark" if self._system_dark() else "light") if preference == "system" else preference
        if accent is not None:
            self._accent = accent if accent in ACCENT_NAMES else DEFAULT_ACCENT
        # Re-applying an unchanged style, font, palette or stylesheet still repolishes every
        # widget (seconds on a full window), so each is set only when it actually changes.
        # (Once a stylesheet is set, style().name() reports the wrapper's empty name, so the
        # applied style is remembered here instead.)
        if getattr(self._app, "_replslide_style", None) != "fusion":
            self._app.setStyle("Fusion")
            self._app._replslide_style = "fusion"
        register_bundled_fonts()
        font = QFont(pick_font(self._tokens.stack("ui_stack")))
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        try:
            body_px = max(12, min(16, self._tokens.font_px("body") + (2 if touch else 0)))
        except (ValidationError, KeyError, TypeError, ValueError):
            body_px = 14 + (2 if touch else 0)
        font.setPixelSize(body_px)
        if self._app.font() != font:
            self._app.setFont(font)
        if self._high_contrast():
            palette = self._app.style().standardPalette()
            qss = _stylesheet(self._tokens, self._mode, touch=touch, include_colors=False)
        else:
            palette = build_palette(self._tokens, self._mode, accent=self._accent)
            qss = build_stylesheet(self._tokens, self._mode, touch=touch, projector=projector, accent=self._accent)
        if self._app.palette() != palette:
            self._app.setPalette(palette)
        if self._app.styleSheet() != qss:
            # Cleared first: swapping one full sheet for another restyles every widget in place,
            # which took five times as long (6 s against 1 s on a slow laptop).
            self._app.setStyleSheet("")
            self._app.setStyleSheet(qss)
        self.theme_changed.emit(self._mode)
        return self._mode

    @property
    def mode(self) -> str:
        """Return the last effective mode."""
        return self._mode

    def colors(self) -> dict[str, str]:
        """Return a fresh colour mapping for custom widgets."""
        return self._tokens.colors(self._mode, accent=self._accent)

    def annotation_colors(self) -> dict[str, str]:
        """Return the annotation colour tokens independent of the UI mode."""
        return {key: str(self._tokens.annotation(key)) for key in ("red", "green", "highlight", "alt_blue", "alt_magenta")}
