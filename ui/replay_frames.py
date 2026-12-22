"""Pictures of a recorded session at any moment, for the replay video (R3-5).

Each picture shows the slide's name (and its image when the deck is open), the file being
edited with the changed line marked, and the last thing that happened. Drawing uses QImage
only, so the export thread can do it while the window stays responsive."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Dict, Optional, Sequence, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter

from domain.session_timeline import Delta, Marker, Session, Snap, apply_delta, fmt_t
from ui import chrome
from ui.chart_style import token_color


@dataclass(frozen=True)
class ReplayScene:
    file: str = ""
    text: str = ""
    line: int = -1  # the line just changed (from 0); -1 before any edit
    slide: str = ""
    note: str = ""


class ReplayFrames:
    """``frames(t, width, height, include_ink) -> BGRA bytes``. Times normally only go forward."""

    def __init__(self, session: Session, files: Sequence[str], *, title: str = "Lecture replay",
                 colors: Optional[dict] = None, slide_picture: Callable[[str], str] = lambda _label: "") -> None:
        keep = set(files)
        self._events = [e for e in session.events if isinstance(e, Marker) or getattr(e, "file", None) in keep]
        self._total = session.duration
        self._title = title
        first = next((e.file for e in self._events if isinstance(e, Delta)), None)
        self._first_file = first or (files[0] if files else "")
        # Everything that needs the GUI thread is read here, before the export thread starts.
        self._ui_font, self._code_font = QFont(QGuiApplication.font()), QFont(chrome.monospace_font())
        c, pal = colors or chrome.current_colors(), QGuiApplication.palette()
        self._bg = token_color(c, "ed-bg", pal.base().color())
        self._bar = token_color(c, "surface", pal.window().color())
        self._fg = token_color(c, "text", pal.text().color())
        self._muted = token_color(c, "text-muted", self._fg)
        self._accent = token_color(c, "accent", pal.highlight().color())
        self._pictures: Dict[str, QImage] = {}
        for e in self._events:
            if isinstance(e, Marker) and e.kind == "slide" and e.label not in self._pictures:
                path = slide_picture(e.label)
                self._pictures[e.label] = QImage(path) if path else QImage()
        self._last: Tuple[object, bytes] = (None, b"")
        self._rewind()

    # ------------------------------------------------------------------ what was on screen
    def _rewind(self) -> None:
        self._i, self._t = 0, 0.0
        self._texts: Dict[str, str] = {}
        self._scene = ReplayScene(file=self._first_file)

    def scene_at(self, t: float) -> ReplayScene:
        if t < self._t:
            self._rewind()
        self._t = t
        while self._i < len(self._events) and self._events[self._i].t <= t:
            self._apply(self._events[self._i])
            self._i += 1
        return self._scene

    def _apply(self, e: object) -> None:
        s = self._scene
        if isinstance(e, Marker):
            if e.kind == "slide":
                self._scene = replace(s, slide=e.label, note="")
            elif e.kind not in ("pause", "resume"):
                self._scene = replace(s, note=f"Ran: {e.label}" if e.kind == "run" else e.label)
            return
        line = -1
        if isinstance(e, Snap):
            self._texts[e.file] = e.text
            if e.t <= 0.0 and e.file != s.file:
                return  # open in the background when recording started
        elif isinstance(e, Delta):
            try:
                self._texts[e.file] = apply_delta(self._texts.get(e.file, ""), e.pos, e.removed, e.inserted)
            except ValueError:
                return  # damaged event: keep the last good text
            line = self._texts[e.file].count("\n", 0, e.pos + len(e.inserted.rstrip("\n")))
        self._scene = replace(s, file=e.file, text=self._texts[e.file], line=line)

    # ------------------------------------------------------------------ drawing
    def __call__(self, t: float, width: int, height: int, _include_ink: bool = True) -> bytes:
        scene = self.scene_at(t)
        key = (scene, int(t), width, height)  # the clock changes once a second
        if self._last[0] != key:
            self._last = (key, self._draw(scene, t, width, height))
        return self._last[1]

    def _draw(self, s: ReplayScene, t: float, w: int, h: int) -> bytes:
        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(self._bg)
        u = h / 720.0
        p = QPainter(img)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        left = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        right = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)

        def write(rect: QRectF, text: str, px: float, color, align: int = left, bold: bool = False) -> None:
            f = QFont(self._ui_font)
            f.setPixelSize(max(6, int(px * u)))
            f.setBold(bold)
            p.setFont(f)
            p.setPen(color)
            p.drawText(rect, align, QFontMetricsF(f).elidedText(text, Qt.TextElideMode.ElideRight, rect.width()))

        head, foot, pad = 56 * u, 40 * u, 20 * u
        p.fillRect(QRectF(0, 0, w, head), self._bar)
        p.fillRect(QRectF(0, h - foot, w, foot), self._bar)
        p.fillRect(QRectF(0, h - 3 * u, w * (t / self._total if self._total else 0), 3 * u), self._accent)
        write(QRectF(pad, 0, w - 2 * pad - 170 * u, head), s.slide or self._title, 24, self._fg, bold=True)
        write(QRectF(w - pad - 160 * u, 0, 160 * u, head), f"{fmt_t(t)} / {fmt_t(self._total)}", 18, self._muted, right)
        write(QRectF(pad, h - foot, w - 2 * pad, foot - 3 * u), s.note, 18, self._muted)

        code = QRectF(0, head, w, h - head - foot)
        pic = self._pictures.get(s.slide)
        if pic is not None and not pic.isNull():
            pw = w * 0.4
            ph = pw * pic.height() / pic.width()
            p.drawImage(QRectF(w - pw - pad, head + pad, pw, ph), pic)
            code.setWidth(w - pw - 2 * pad)
        write(QRectF(pad, head, code.width() - 2 * pad, 36 * u), s.file, 16, self._muted)
        self._draw_code(p, s, code.adjusted(0, 38 * u, 0, -6 * u), u)
        p.end()
        return bytes(img.constBits())

    def _draw_code(self, p: QPainter, s: ReplayScene, area: QRectF, u: float) -> None:
        f = QFont(self._code_font)
        f.setPixelSize(max(6, int(20 * u)))
        fm = QFontMetricsF(f)
        row = fm.lineSpacing() * 1.15
        rows = max(1, int(area.height() // row))
        lines = s.text.expandtabs(4).split("\n")
        top = max(0, min(s.line - int(rows * 0.6), len(lines) - rows))  # keep the change in view
        gutter = 64 * u
        p.save()
        p.setClipRect(area)
        p.setFont(f)
        mark = QColor(self._accent)
        mark.setAlpha(45)
        for n, text in enumerate(lines[top:top + rows]):
            y = area.top() + n * row
            if top + n == s.line:
                p.fillRect(QRectF(0, y, area.width(), row), mark)
            base = y + (row - fm.height()) / 2 + fm.ascent()
            number = str(top + n + 1)
            p.setPen(self._muted)
            p.drawText(int(gutter - 16 * u - fm.horizontalAdvance(number)), int(base), number)
            p.setPen(self._fg)
            p.drawText(int(gutter), int(base), text[:400])
        p.restore()
