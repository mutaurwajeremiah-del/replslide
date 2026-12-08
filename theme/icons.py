from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer


def recolor_svg(svg_text: str, color: str) -> str:
    """Replace every case-insensitive currentColor marker in SVG source."""
    return re.sub(r"currentColor", lambda _match: color, svg_text, flags=re.IGNORECASE)


class IconProvider:
    """Render and cache recoloured SVG icons, returning a placeholder for bad names or files."""

    def __init__(self, icon_dir: Path) -> None:
        self._icon_dir = Path(icon_dir)
        self._cache: dict[tuple[str, str, int, float], QPixmap] = {}

    def _valid_name(self, name: str) -> bool:
        candidate = Path(name)
        return bool(name) and candidate.name == name and name not in {".", ".."} and "/" not in name and "\\" not in name

    def _placeholder(self, color: str, size: int, dpr: float) -> QPixmap:
        physical = max(1, round(max(1, size) * max(0.1, dpr)))
        pixmap = QPixmap(physical, physical)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        pen = QPen(QColor(color))
        pen.setWidthF(1.5 * max(0.1, dpr))
        painter.setPen(pen)
        margin = max(1.0, physical * 0.2)
        painter.drawRoundedRect(margin, margin, physical - 2 * margin, physical - 2 * margin, margin / 2, margin / 2)
        painter.end()
        pixmap.setDevicePixelRatio(max(0.1, dpr))
        return pixmap

    def pixmap(self, name: str, color: str, size: int, dpr: float = 1.0) -> QPixmap:
        """Render one SVG at the requested device scale and cache the resulting pixmap."""
        density = round(max(0.1, float(dpr)), 2)
        key = (name, color, int(size), density)
        if key in self._cache:
            return self._cache[key]
        pixmap: Optional[QPixmap] = None
        if self._valid_name(name):
            path = self._icon_dir / f"{name}.svg"
            try:
                source = path.read_text(encoding="utf-8")
                renderer = QSvgRenderer(recolor_svg(source, color).encode("utf-8"))
                if renderer.isValid():
                    physical = max(1, round(max(1, size) * density))
                    pixmap = QPixmap(physical, physical)
                    pixmap.fill(Qt.GlobalColor.transparent)
                    painter = QPainter(pixmap)
                    renderer.render(painter, QRectF(0.0, 0.0, float(physical), float(physical)))
                    painter.end()
                    pixmap.setDevicePixelRatio(density)
            except (OSError, UnicodeError, ValueError):
                pixmap = None
        if pixmap is None:
            pixmap = self._placeholder(color, size, density)
        self._cache[key] = pixmap
        return pixmap

    def icon(self, name: str, color: str, size: int = 18) -> QIcon:
        """Return a two-resolution icon; missing or rejected names get a neutral outline."""
        icon = QIcon()
        icon.addPixmap(self.pixmap(name, color, size, 1.0))
        icon.addPixmap(self.pixmap(name, color, size, 2.0))
        return icon
