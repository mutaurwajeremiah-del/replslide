"""P1-5: math typesetting pipeline (Qt-free) + the offline mathtext adapter."""
from __future__ import annotations

from pathlib import Path

import pytest

from application.math_notes import CachedRenderer, RenderedMath, has_math, math_key, render_math_markdown
from infrastructure.rendering.mathtext_renderer import MathtextRenderer

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _fake(source: str, *, display: bool, color: str, size_px: int) -> RenderedMath:
    if "\\bad" in source:
        return RenderedMath(None, "Unknown symbol: \\bad")
    return RenderedMath(PNG, "", 10, 5)


def test_inline_and_display_become_images_with_source_alt_text() -> None:
    md, res, errs = render_math_markdown("Area $\\pi r^2$ and\n$$\n\\sum_i x_i\n$$\nCost $5$.", _fake)
    assert errs == []
    assert len(res) == 2 and {r.display for r in res} == {False, True}
    assert 'alt="\\pi r^2" title="\\pi r^2"' in md
    assert 'alt="\\sum_i x_i"' in md
    assert "$5$" in md  # plain numbers are left alone
    assert all(r.url.startswith("pwmath://") for r in res)


def test_errors_keep_source_copyable() -> None:
    md, res, errs = render_math_markdown("Bad $\\bad{x}$ here and\n$$\\bad$$", _fake)
    assert res == []
    assert "`\\bad{x}` *(LaTeX error: Unknown symbol: \\bad)*" in md
    assert "```latex\n\\bad\n```" in md and "*LaTeX error:" in md
    assert len(errs) == 2


def test_html_in_source_is_escaped_and_renderer_crash_is_contained() -> None:
    md, _res, _ = render_math_markdown("$a<b$", _fake)
    assert 'alt="a&lt;b"' in md

    def boom(*_a, **_k):
        raise RuntimeError("kaput")

    md2, res2, errs2 = render_math_markdown("$x$", boom)
    assert res2 == [] and "kaput" in md2 and errs2


def test_cache_and_keys() -> None:
    calls = []

    def counting(source, *, display, color, size_px):
        calls.append(source)
        return RenderedMath(PNG)

    cached = CachedRenderer(counting, max_items=2)
    for _ in range(3):
        cached("x", display=False, color="#000", size_px=16)
    assert calls == ["x"]
    assert math_key("x", False, "#000", 16) != math_key("x", True, "#000", 16)
    assert has_math("a $x$ b") and not has_math("costs $5 and $6")


def test_mathtext_renderer_offline(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    r = MathtextRenderer(cache_dir=tmp_path / "mpl")
    ok = r(r"\frac{a}{b} + \sqrt{x} + \sum_{i=1}^{n} i^2", display=True, color="#336699", size_px=16)
    assert ok.png is not None and ok.png.startswith(b"\x89PNG") and ok.width > 0 and ok.height > 0
    bad = r(r"\frac{a}{", display=False, color="#000000", size_px=16)
    assert bad.png is None and bad.error and "Exception" not in bad.error.split(":")[0]


def test_mathtext_renderer_reports_missing_library(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import builtins

    real_import = builtins.__import__

    def no_mpl(name, *args, **kwargs):
        if name.startswith("matplotlib"):
            raise ImportError("no matplotlib")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_mpl)
    r = MathtextRenderer(cache_dir=tmp_path)
    res = r("x", display=False, color="#000", size_px=16)
    assert res.png is None and "not installed" in res.error


def test_a_formula_has_no_paper_of_its_own(tmp_path) -> None:
    """Dark theme: light letters on a white box could not be read (2.9.0)."""
    pytest.importorskip("matplotlib")
    from PySide6.QtGui import QImage

    from infrastructure.rendering.mathtext_renderer import MathtextRenderer

    out = MathtextRenderer(cache_dir=tmp_path)("O(n^2)", display=False, color="#eeeeee", size_px=16)
    img = QImage.fromData(out.png)
    assert img.pixelColor(0, 0).alpha() == 0
    inked = [img.pixelColor(x, y) for x in range(img.width()) for y in range(img.height())
             if img.pixelColor(x, y).alpha() > 200]
    assert inked and all(c.red() > 200 for c in inked), "the letters keep the theme's colour"
