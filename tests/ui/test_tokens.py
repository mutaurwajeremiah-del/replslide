from __future__ import annotations

import json

import pytest

from contracts.errors import ValidationError
from theme.tokens import ThemeTokens, contrast_ratio


def test_contrast_ratio_known_pairs() -> None:
    assert contrast_ratio("#000", "#fff") == pytest.approx(21.0)
    assert contrast_ratio("#336699", "#336699") == pytest.approx(1.0)


def test_load_shipped_tokens_and_copy_colors() -> None:
    tokens = ThemeTokens.load(__import__("pathlib").Path("design/design_tokens.json"))
    assert tokens.version
    colors = tokens.colors("light")
    colors["bg"] = "changed"
    assert tokens.color("light", "bg") != "changed"


def test_missing_top_level_key_names_it() -> None:
    with pytest.raises(ValidationError, match="size_px"):
        ThemeTokens({"version": "x", "color": {"light": {}, "dark": {}}, "annotation": {}, "typography": {}})


def test_contrast_validation_reports_synthetic_failures() -> None:
    palette = {"text": "#777777", "bg": "#888888", "surface": "#888888", "ed-bg": "#888888", "text-muted": "#777777", "accent": "#888888", "border-strong": "#888888"}
    tokens = ThemeTokens({"version": "test", "color": {"light": palette, "dark": palette}, "annotation": {}, "typography": {"size_px": {}}, "size_px": {}})
    assert len(tokens.validate_contrast()) == 12
