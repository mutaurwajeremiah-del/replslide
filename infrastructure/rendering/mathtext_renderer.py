"""Offline LaTeX renderer for the Notes preview (P1-5), built on matplotlib's mathtext.

matplotlib is used only as a library: no pyplot, no GUI backend, no network. Its font
cache is pointed at the app's cache folder so nothing is written to the user's home.
If matplotlib isn't installed the renderer reports that, and the Notes preview falls
back to showing formulas as code.
"""
from __future__ import annotations

import io
import logging
import os
from pathlib import Path
from typing import Optional

from application.math_notes import RenderedMath

logger = logging.getLogger(__name__)

_MISSING = "math renderer not installed (pip install matplotlib)"


class MathtextRenderer:
    def __init__(self, *, cache_dir: Optional[Path] = None, dpi: int = 120) -> None:
        self._cache_dir = cache_dir
        self._dpi = dpi
        self._mpl = None
        self._import_error = ""

    def _load(self):
        if self._mpl is not None or self._import_error:
            return self._mpl
        if self._cache_dir is not None:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            os.environ.setdefault("MPLCONFIGDIR", str(self._cache_dir))
        try:
            import matplotlib  # noqa: F401
            from matplotlib import mathtext  # noqa: F401
            from matplotlib.font_manager import FontProperties  # noqa: F401
        except Exception as exc:  # ImportError or a broken install
            self._import_error = _MISSING
            logger.info("Math typesetting unavailable: %s", exc)
            return None
        import matplotlib

        self._mpl = matplotlib
        return matplotlib

    @property
    def available(self) -> bool:
        return self._load() is not None

    def __call__(self, source: str, *, display: bool, color: str, size_px: int) -> RenderedMath:
        mpl = self._load()
        if mpl is None:
            return RenderedMath(None, self._import_error or _MISSING)
        from matplotlib.font_manager import FontProperties
        from matplotlib.mathtext import math_to_image

        size_pt = max(6.0, size_px * (1.25 if display else 1.0) * 72.0 / 96.0)
        buf = io.BytesIO()
        try:
            with mpl.rc_context({"mathtext.fontset": "dejavusans", "text.color": color or "#000000",
                                 "savefig.transparent": True}):  # letters only: the page may be dark
                math_to_image(
                    f"${source}$",
                    buf,
                    prop=FontProperties(size=size_pt),
                    dpi=self._dpi,
                    format="png",
                    color=color or "#000000",
                )
        except Exception as exc:
            first = str(exc).strip().splitlines()
            return RenderedMath(None, _tidy(first))
        png = buf.getvalue()
        w, h = _png_size(png)
        return RenderedMath(png, "", w, h)


def _tidy(lines: list[str]) -> str:
    """matplotlib parse errors are multi-line with a caret; keep the useful line."""
    for line in reversed(lines):
        line = line.strip()
        if line and set(line) - {"^", " "} and not line.startswith("$"):
            for prefix in ("ParseSyntaxException: ", "ParseFatalException: ", "ParseException: ", "ValueError: "):
                if line.startswith(prefix):
                    line = line[len(prefix):]
            return line[:160]
    return "invalid LaTeX"


def _png_size(png: bytes) -> tuple[int, int]:
    if len(png) >= 24 and png[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    return 0, 0
