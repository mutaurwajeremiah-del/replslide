from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Sequence, Tuple

from contracts.errors import ValidationError


# The accents a teacher can choose in Settings > Appearance, in the order they are shown.
ACCENT_NAMES: Tuple[str, ...] = ("blue", "purple", "green", "amber", "coral", "ivory")
DEFAULT_ACCENT = ACCENT_NAMES[0]


@dataclass(frozen=True)
class ContrastIssue:
    """One token pair that does not meet its required contrast ratio."""

    foreground: str
    background: str
    ratio: float
    required: float
    mode: str


def _invalid_tokens(key: str, detail: Optional[str] = None) -> ValidationError:
    message = f"The design tokens are missing or invalid at '{key}'."
    return ValidationError("TOKENS_INVALID", message, detail=detail)


def _mapping(value: object, key: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise _invalid_tokens(key, "Expected an object.")
    return value


def _parse_hex(value: str) -> tuple[float, float, float]:
    if not isinstance(value, str) or not value.startswith("#"):
        raise ValidationError("BAD_COLOR", "A colour must use hexadecimal notation.")
    digits = value[1:]
    if len(digits) == 3:
        digits = "".join(character * 2 for character in digits)
    if len(digits) not in {6, 8}:
        raise ValidationError("BAD_COLOR", "A colour must have 3, 6, or 8 hexadecimal digits.")
    try:
        channels = [int(digits[index : index + 2], 16) / 255.0 for index in (0, 2, 4)]
    except ValueError as exc:
        raise ValidationError("BAD_COLOR", "A colour contains an invalid hexadecimal digit.", detail=str(exc), cause=exc) from exc
    return channels[0], channels[1], channels[2]


def _luminance(color: str) -> float:
    channels = _parse_hex(color)
    linear = tuple(channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4 for channel in channels)
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Return the WCAG 2.x contrast ratio for two RGB or RGBA hex colours."""
    foreground = _luminance(fg_hex)
    background = _luminance(bg_hex)
    lighter, darker = max(foreground, background), min(foreground, background)
    return (lighter + 0.05) / (darker + 0.05)


class ThemeTokens:
    """Validated, Qt-free access to a versioned design-token mapping."""

    def __init__(self, data: Mapping) -> None:
        """Copy token data and check the required groups before use."""
        if not isinstance(data, Mapping):
            raise _invalid_tokens("root", "Expected an object.")
        self._data = copy.deepcopy(dict(data))
        for key in ("version", "color", "annotation", "typography", "size_px"):
            if key not in self._data:
                raise _invalid_tokens(key)
        colors = _mapping(self._data["color"], "color")
        for mode in ("light", "dark"):
            _mapping(colors.get(mode), f"color.{mode}")
        _mapping(self._data["annotation"], "annotation")
        _mapping(self._data["typography"], "typography")
        _mapping(self._data["size_px"], "size_px")

    @classmethod
    def load(cls, path: Path) -> ThemeTokens:
        """Read and validate a JSON token file without importing Qt."""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValidationError(
                "TOKENS_INVALID",
                f"The design token file '{path.name}' could not be read.",
                detail=str(exc),
                cause=exc,
            ) from exc
        try:
            return cls(raw)
        except ValidationError:
            raise
        except (TypeError, ValueError) as exc:
            raise _invalid_tokens("root", str(exc)) from exc

    @property
    def version(self) -> str:
        """Return the token-set version string."""
        return str(self._data["version"])

    def colors(self, mode: str, *, accent: str = DEFAULT_ACCENT) -> dict[str, str]:
        """Return a fresh colour dictionary for light or dark mode, with the chosen accent laid over it."""
        if mode not in {"light", "dark"}:
            raise ValidationError("UNKNOWN_THEME_MODE", "Choose light or dark theme colours.")
        source = _mapping(self._data["color"], "color").get(mode)
        mapping = _mapping(source, f"color.{mode}")
        colors = {str(name): str(value) for name, value in mapping.items()}
        chosen = self._data.get("accent")
        chosen = chosen.get(accent) if isinstance(chosen, Mapping) else None
        overlay = chosen.get(mode) if isinstance(chosen, Mapping) else None
        if isinstance(overlay, Mapping):  # an unknown accent keeps the theme's own
            colors.update({str(name): str(value) for name, value in overlay.items()})
        return colors

    def color(self, mode: str, name: str) -> str:
        """Return one named colour or raise a stable token error."""
        colors = self.colors(mode)
        if name not in colors:
            raise ValidationError("UNKNOWN_TOKEN", f"The colour token '{name}' is not available.")
        return colors[name]

    def size(self, name: str) -> int:
        """Return an integer from the top-level size_px group."""
        return self._integer(self._data.get("size_px"), name, f"size_px.{name}")

    def font_px(self, name: str) -> int:
        """Return an integer from typography.size_px."""
        typography = _mapping(self._data.get("typography"), "typography")
        return self._integer(typography.get("size_px"), name, f"typography.size_px.{name}")

    def stack(self, name: str) -> Tuple[str, ...]:
        """Return a fresh tuple for a named typography font stack."""
        if name not in {"ui_stack", "display_stack", "code_stack"}:
            raise ValidationError("UNKNOWN_TOKEN", f"The font stack '{name}' is not available.")
        typography = _mapping(self._data.get("typography"), "typography")
        value = typography.get(name)
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
            raise _invalid_tokens(f"typography.{name}")
        return tuple(str(family) for family in value)

    def annotation(self, name: str):
        """Return a copied value from annotation tokens."""
        values = _mapping(self._data.get("annotation"), "annotation")
        if name not in values:
            raise ValidationError("UNKNOWN_TOKEN", f"The annotation token '{name}' is not available.")
        return copy.deepcopy(values[name])

    def spotlight(self) -> dict[str, object]:
        """Return Spotlight token defaults (with fallback defaults when omitted in synthetic tests)."""
        defaults: dict[str, object] = {
            "dim_rgb": "#000000",
            "dim_alpha_default": 0.75,
            "dim_alpha_min": 0.30,
            "dim_alpha_max": 0.90,
            "radius_pct_default": 14,
            "radius_pct_min": 5,
            "radius_pct_max": 35,
            "radius_presets_pct": {"S": 8, "M": 14, "L": 22, "XL": 30},
            "feather_px_default": 200,
            "feather_px_min": 0,
            "feather_px_max": 240,
            "ring_color": "#FFFFFF",
            "ring_alpha": 0.55,
            "ring_width_px": 2,
            "fade_ms": 150,
            "linger_ms_touch": 1500,
        }
        values = _mapping(self._data.get("annotation"), "annotation")
        raw = values.get("spotlight")
        if isinstance(raw, Mapping):
            merged = copy.deepcopy(defaults)
            merged.update(copy.deepcopy(dict(raw)))
            return merged
        return defaults

    def radius(self, name: str) -> int:
        """Return an integer from radius_px."""
        return self._integer(self._data.get("radius_px"), name, f"radius_px.{name}")

    def motion_ms(self, name: str) -> int:
        """Return an integer from motion_ms."""
        return self._integer(self._data.get("motion_ms"), name, f"motion_ms.{name}")

    def effective_motion_ms(self, name: str, *, reduced_motion: bool = False) -> int:
        """Return 0 when reduced_motion is active, otherwise the named motion_ms duration."""
        if reduced_motion:
            return 0
        return self.motion_ms(name)

    def press_scale(self) -> float:
        """Return the icon press-feedback scale factor (default 0.92)."""
        mapping = self._data.get("motion_ms")
        if isinstance(mapping, Mapping) and isinstance(mapping.get("press-scale-pct"), int):
            return max(0.5, min(1.0, mapping["press-scale-pct"] / 100.0))
        return 0.92

    def validate_contrast(self) -> list[ContrastIssue]:
        """Check text and key interface colours against the frozen contrast targets."""
        issues: list[ContrastIssue] = []
        for mode in ("light", "dark"):
            values = self.colors(mode)
            checks = (
                ("text", "bg", 4.5),
                ("text", "surface", 4.5),
                ("text", "ed-bg", 4.5),
                ("text-muted", "surface", 4.5),
                ("accent", "surface", 3.0),
                ("border-strong", "surface", 3.0),
                ("text", "chrome-bg", 4.5),
                ("text", "surface-elevated", 4.5),
                ("text-muted", "surface-elevated", 4.5),
                ("accent", "surface-elevated", 3.0),
                ("on-accent", "accent", 4.5),
                ("on-accent", "accent-hover", 4.5),
                ("accent", "chrome-bg", 4.5),
                # Rows and tabs that are hovered, pressed or selected are grey and carry plain text.
                ("text", "surface-active", 4.5),
                ("text", "accent-subtle", 4.5),
            )
            for foreground, background, required in checks:
                if foreground not in values or background not in values:
                    continue
                ratio = contrast_ratio(values[foreground], values[background])
                if ratio < required:
                    issues.append(ContrastIssue(foreground, background, ratio, required, mode))
        return issues

    def covers(self) -> dict[str, object]:
        """Fill colours for a lesson without a slide picture, and the ink on them."""
        return copy.deepcopy(dict(_mapping(self._data.get("covers"), "covers")))

    def projector(self) -> dict[str, int]:
        """Return projector code and console sizes for display callers."""
        return {
            "code": self.font_px("projector_code"),
            "console": self.font_px("projector_console"),
        }

    @staticmethod
    def _integer(group: object, name: str, full_name: str) -> int:
        mapping = _mapping(group, full_name.rsplit(".", 1)[0])
        value = mapping.get(name)
        if isinstance(value, bool) or not isinstance(value, int):
            if value is None:
                raise ValidationError("UNKNOWN_TOKEN", f"The size token '{name}' is not available.")
            raise _invalid_tokens(full_name, "Expected an integer.")
        return value
