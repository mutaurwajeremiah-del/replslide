"""Render a .pptx to PNG through desktop PowerPoint and inspect the pictures (pptx-visual-qa).

Rendering opens the deck read-only in a hidden PowerPoint window on its own COM thread and
exports each slide (``Slide.Export``). An already-running PowerPoint is reused and left open;
one started here is closed again. Inspection reads the PNGs with a small standard-library decoder (no extra
dependency) and reports, per slide:

* ``QA_RENDER_BLANK`` – nothing but background;
* ``QA_RENDER_EDGE`` – drawn pixels inside the edge band on a side where the deck's other slides
  have none (a side every slide touches is treated as design, e.g. a full-width bar);
* ``QA_RENDER_SPARSE`` / ``QA_RENDER_CROWDED`` – very little or almost all of the slide drawn.
"""
from __future__ import annotations

import logging
import struct
import zlib
import queue
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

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


def _read_png(path: Path) -> Tuple[int, int, int, bytes]:
    """Decode an 8-bit, non-interlaced PNG with the standard library: (width, height, bytes per pixel, pixels).

    Enough for what PowerPoint's Slide.Export writes (8-bit palette) and for RGB, RGBA and grey; anything
    else raises ValueError. Kept here so the infrastructure layer needs no Qt.
    """
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"cannot read {path}: not a PNG")
    pos, idat = 8, bytearray()
    w = h = 0
    bpp = 0
    palette = b""
    ctype = 0
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            w, h, depth, ctype, _comp, _filt, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or interlace != 0 or ctype not in (0, 2, 3, 4, 6):
                raise ValueError(f"cannot read {path}: PNG type {ctype}/{depth}-bit/interlace {interlace} not supported")
            bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
        elif kind == b"PLTE":
            palette = bytes(body)
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    if not w or not h:
        raise ValueError(f"cannot read {path}: no image header")
    raw = zlib.decompress(bytes(idat))
    stride = w * bpp
    out = bytearray(h * stride)
    prev = bytearray(stride)
    for y in range(h):
        base = y * (stride + 1)
        ftype = raw[base]
        line = bytearray(raw[base + 1 : base + 1 + stride])
        if ftype == 1:  # Sub
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif ftype == 2:  # Up
            line = bytearray((a + b) & 255 for a, b in zip(line, prev))
        elif ftype == 3:  # Average
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif ftype == 4:  # Paeth
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else (b if pb <= pc else c))) & 255
        elif ftype != 0:
            raise ValueError(f"cannot read {path}: bad PNG filter {ftype}")
        out[y * stride : (y + 1) * stride] = line
        prev = line
    if ctype == 3:  # palette (what PowerPoint's Slide.Export writes): expand to RGB
        if not palette:
            raise ValueError(f"cannot read {path}: palette PNG without a palette")
        rgb = bytearray(len(out) * 3)
        for i, idx in enumerate(out):
            rgb[i * 3 : i * 3 + 3] = palette[idx * 3 : idx * 3 + 3]
        return w, h, 3, bytes(rgb)
    return w, h, bpp, bytes(out)


def measure_png(path: Path, index: int, edge_px: int = 6, step: int = 2, tolerance: int = 24) -> SlidePixels:
    """Share of non-background pixels and which edge bands hold drawn pixels."""
    w, h, bpp, px = _read_png(path)

    def rgb(x: int, y: int) -> Tuple[int, int, int]:
        o = (y * w + x) * bpp
        if bpp < 3:  # greyscale (with or without alpha)
            return px[o], px[o], px[o]
        return px[o], px[o + 1], px[o + 2]

    # background: the most common colour on a ring just inside the slide border. Corners alone
    # mislead when a theme bar runs across the top, and a whole-slide count misleads when big
    # panels (code, tables) cover more than half the slide.
    counts: Dict[tuple, int] = {}
    sample: Dict[tuple, Tuple[int, int, int]] = {}
    inset = 2
    ring = [(x, inset) for x in range(0, w, 4)] + [(x, h - 1 - inset) for x in range(0, w, 4)]
    ring += [(inset, y) for y in range(0, h, 4)] + [(w - 1 - inset, y) for y in range(0, h, 4)]
    for x, y in ring:
        c = rgb(x, y)
        k = (c[0] // 8, c[1] // 8, c[2] // 8)
        counts[k] = counts.get(k, 0) + 1
        sample.setdefault(k, c)
    br, bgc, bb = sample[max(counts, key=counts.__getitem__)]
    scale = max(1, round(w / 1280))
    band = max(1, edge_px * scale)
    drawn = total = 0
    edges = {"top": False, "bottom": False, "left": False, "right": False}
    for y in range(0, h, step):
        for x in range(0, w, step):
            r, g, b = rgb(x, y)
            on = abs(r - br) + abs(g - bgc) + abs(b - bb) > tolerance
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
