"""Render a .pptx to PNG through desktop PowerPoint and inspect the pictures (pptx-visual-qa).

Rendering opens the deck read-only in a hidden PowerPoint window on its own COM thread and
exports each slide (``Slide.Export``). An already-running PowerPoint is reused and left open;
one started here is closed again. Inspection reads the PNGs with Qt's QImage (no extra
dependency) and reports, per slide:

* ``QA_RENDER_BLANK`` – nothing but background;
* ``QA_RENDER_EDGE`` – drawn pixels inside the edge band on a side where the deck's other slides
  have none (a side every slide touches is treated as design, e.g. a full-width bar);
* ``QA_RENDER_SPARSE`` / ``QA_RENDER_CROWDED`` – very little or almost all of the slide drawn.
"""
from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)


class RenderUnavailable(RuntimeError):
    """PowerPoint (or pywin32) is not available, so slides cannot be rendered here."""


def render_with_powerpoint(pptx: Path, out_dir: Path, width: int = 1280, timeout_s: float = 180.0) -> List[Path]:
    """Export every slide of ``pptx`` to ``out_dir/slide-NN.png``; returns the files in order."""
    try:
        import pythoncom  # noqa: F401
        import win32com.client  # noqa: F401
    except ImportError as exc:
        raise RenderUnavailable("PowerPoint automation (pywin32) is not installed") from exc
    pptx = Path(pptx).resolve()
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("slide-*.png"):
        old.unlink()
    result: "queue.Queue[Any]" = queue.Queue()

    def work() -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        app = pres = None
        started_here = False
        try:
            try:
                app = win32com.client.GetActiveObject("PowerPoint.Application")
            except Exception:
                app = win32com.client.DispatchEx("PowerPoint.Application")
                started_here = True
            pres = app.Presentations.Open(str(pptx), True, False, False)  # ReadOnly, Untitled=False, WithWindow=False
            sw, sh = float(pres.PageSetup.SlideWidth), float(pres.PageSetup.SlideHeight)
            height = int(round(width * sh / sw)) if sw else int(width * 9 / 16)
            files = []
            for i in range(1, int(pres.Slides.Count) + 1):
                dest = out_dir / f"slide-{i:02d}.png"
                pres.Slides(i).Export(str(dest), "PNG", int(width), height)
                files.append(dest)
            result.put(files)
        except Exception as exc:  # COM errors are reported, not raised across threads
            result.put(exc)
        finally:
            try:
                if pres is not None:
                    pres.Close()
            except Exception:
                pass
            try:
                if started_here and app is not None and int(app.Presentations.Count) == 0:
                    app.Quit()
            except Exception:
                pass
            pythoncom.CoUninitialize()

    t = threading.Thread(target=work, name="pw-slide-render", daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        raise RenderUnavailable(f"PowerPoint did not finish rendering within {int(timeout_s)} s")
    got = result.get_nowait()
    if isinstance(got, Exception):
        raise RenderUnavailable(f"PowerPoint could not render the deck: {got}")
    return list(got)


@dataclass
class SlidePixels:
    index: int
    ink_share: float
    edges: Dict[str, bool] = field(default_factory=dict)  # top/bottom/left/right -> drawn pixels in band
    size: tuple = (0, 0)


def measure_png(path: Path, index: int, edge_px: int = 6, step: int = 2, tolerance: int = 24) -> SlidePixels:
    """Share of non-background pixels and which edge bands hold drawn pixels."""
    from PySide6.QtGui import QImage

    img = QImage(str(path))
    if img.isNull():
        raise ValueError(f"cannot read {path}")
    w, h = img.width(), img.height()
    # background: the most common colour on a ring just inside the slide border. Corners alone
    # mislead when a theme bar runs across the top, and a whole-slide count misleads when big
    # panels (code, tables) cover more than half the slide.
    key = lambda c: (c.red() // 8, c.green() // 8, c.blue() // 8)  # noqa: E731
    counts: Dict[tuple, int] = {}
    sample: Dict[tuple, Any] = {}
    inset = 2
    ring = [(x, inset) for x in range(0, w, 4)] + [(x, h - 1 - inset) for x in range(0, w, 4)]
    ring += [(inset, y) for y in range(0, h, 4)] + [(w - 1 - inset, y) for y in range(0, h, 4)]
    for x, y in ring:
        c = img.pixelColor(x, y)
        k = key(c)
        counts[k] = counts.get(k, 0) + 1
        sample.setdefault(k, c)
    bg = sample[max(counts, key=counts.__getitem__)]
    br, bgc, bb = bg.red(), bg.green(), bg.blue()
    scale = max(1, round(w / 1280))
    band = max(1, edge_px * scale)
    drawn = total = 0
    edges = {"top": False, "bottom": False, "left": False, "right": False}
    for y in range(0, h, step):
        for x in range(0, w, step):
            c = img.pixelColor(x, y)
            on = abs(c.red() - br) + abs(c.green() - bgc) + abs(c.blue() - bb) > tolerance
            total += 1
            if not on:
                continue
            drawn += 1
            # corners count for neither side, so a full-width bar is only "top", not "left"
            mid_x = band <= x < w - band
            mid_y = band <= y < h - band
            if y < band and mid_x:
                edges["top"] = True
            if y >= h - band and mid_x:
                edges["bottom"] = True
            if x < band and mid_y:
                edges["left"] = True
            if x >= w - band and mid_y:
                edges["right"] = True
    return SlidePixels(index=index, ink_share=drawn / total if total else 0.0, edges=edges, size=(w, h))


def inspect_renders(
    files: Sequence[Path],
    *,
    edge_px: int = 6,
    min_ink: float = 0.01,
    max_ink: float = 0.85,
    measure: Optional[Callable[[Path, int, int], SlidePixels]] = None,
) -> List[Dict[str, Any]]:
    """Findings (dicts with slide, code, severity, message) for a set of rendered slides."""
    measure = measure or (lambda p, i, e: measure_png(p, i, edge_px=e))
    pix = [measure(Path(f), i, edge_px) for i, f in enumerate(files, start=1)]
    findings: List[Dict[str, Any]] = []
    if not pix:
        return [{"slide": 0, "code": "QA_RENDER_NONE", "severity": "error", "message": "no slides were rendered"}]
    # a side touched on every slide is the theme's design (bar, footer), not clipping
    drawn = [p for p in pix if p.ink_share > 0.0005]
    design_sides = {s for s in ("top", "bottom", "left", "right") if all(p.edges.get(s) for p in drawn)} if len(drawn) > 1 else set()
    for p in pix:
        if p.ink_share <= 0.0005:
            findings.append({"slide": p.index, "code": "QA_RENDER_BLANK", "severity": "error", "message": "the slide renders blank"})
            continue
        sides = [s for s, on in p.edges.items() if on and s not in design_sides]
        if sides:
            findings.append({"slide": p.index, "code": "QA_RENDER_EDGE", "severity": "warning",
                             "message": f"content reaches the {' and '.join(sides)} edge (text or a shape may be cut off)"})
        if p.ink_share < min_ink:
            findings.append({"slide": p.index, "code": "QA_RENDER_SPARSE", "severity": "warning",
                             "message": f"only {p.ink_share:.1%} of the slide is used; it may look empty"})
        elif p.ink_share > max_ink:
            findings.append({"slide": p.index, "code": "QA_RENDER_CROWDED", "severity": "warning",
                             "message": f"{p.ink_share:.0%} of the slide is covered; it may be too dense to read"})
    return findings
