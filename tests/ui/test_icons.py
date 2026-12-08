from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QPixmap
from theme.icons import IconProvider, recolor_svg


def test_recolor_svg_is_case_insensitive() -> None:
    assert recolor_svg('<svg fill="currentColor" stroke="CURRENTcolor"/>', "#123456") == '<svg fill="#123456" stroke="#123456"/>'


def test_icon_cache_placeholder_and_path_traversal(tmp_path: Path) -> None:
    provider = IconProvider(tmp_path)
    first = provider.pixmap("missing", "#334455", 18)
    second = provider.pixmap("missing", "#334455", 18)
    assert first is second
    assert not first.isNull()
    assert not provider.pixmap("../outside", "#334455", 18).isNull()


def test_svg_is_rendered(tmp_path: Path) -> None:
    (tmp_path / "check.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><path stroke="currentColor" d="M1 1L9 9"/></svg>', encoding="utf-8")
    rendered = IconProvider(tmp_path).pixmap("check", "#123456", 18, 2.0)
    assert rendered.size() == QPixmap(36, 36).size()
