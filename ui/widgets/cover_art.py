"""Draws the covers that ``application.lesson_cover`` chose (v2.9.1).

Everything is drawn on a 256 x 144 sheet and scaled, so a small card and the large cover on Home are
the same picture. White at different strengths plus one bright colour is all a cover uses; what
varies between two lessons on one topic (bar heights, dots, which box is lit) follows the lesson's seed.
"""
from __future__ import annotations

import math
import random
import re
from typing import Callable, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QApplication

from application.lesson_cover import CoverPlan
from ui import chrome

SHEET_W, SHEET_H = 256.0, 144.0
_SIDE = 16.0
_KEYWORDS = frozenset(
    "def return for while if else elif import from class in not and or int float double char void static const struct "
    "include define public private new function let var True False None null break continue using namespace std".split()
)


class _Ink:
    """The brushes of one cover: white at any strength, and the bright colour."""

    def __init__(self, p: QPainter, ink: QColor, bright: QColor, dark: QColor, rnd: random.Random, title: str) -> None:
        self.p, self.white, self.bright, self.dark, self.rnd, self.title = p, ink, bright, dark, rnd, title

    def shade(self, strength: float) -> QColor:
        """The cover's own colour, very dark: for words on white or on the bright colour."""
        c = QColor(self.dark)
        c.setAlphaF(strength)
        return c

    def tone(self, strength: float, *, lit: bool = False) -> QColor:
        c = QColor(self.bright if lit else self.white)
        c.setAlphaF(strength)
        return c

    def fill(self, strength: float = 1.0, *, lit: bool = False) -> None:
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(self.tone(strength, lit=lit))

    def line(self, width: float, strength: float = 1.0, *, lit: bool = False, dashed: bool = False) -> None:
        pen = QPen(self.tone(strength, lit=lit), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        if dashed:
            pen.setDashPattern([2.0, 3.0])
        self.p.setPen(pen)
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def box(self, x: float, y: float, w: float, h: float, r: float = 4.0) -> None:
        self.p.drawRoundedRect(QRectF(x, y, w, h), r, r)

    def dot(self, x: float, y: float, r: float) -> None:
        self.p.drawEllipse(QPointF(x, y), r, r)

    def text(self, box: QRectF, words: str, px: float, strength: float = 1.0, *, lit: bool = False, mono: bool = False, left: bool = False,
             dark: bool = False) -> None:
        f = _font(px, mono=mono)
        self.p.setFont(f)
        self.p.setPen(self.shade(strength) if dark else self.tone(strength, lit=lit))
        flags = Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignHCenter)
        self.p.drawText(box, int(flags), words)

    def arrow(self, a: QPointF, b: QPointF, head: float = 4.0) -> None:
        """With the pen that is set now."""
        self.p.drawLine(a, b)
        angle = math.atan2(b.y() - a.y(), b.x() - a.x())
        for turn in (2.6, -2.6):
            self.p.drawLine(b, QPointF(b.x() + head * math.cos(angle + turn), b.y() + head * math.sin(angle + turn)))

    def curve(self, points: Sequence[tuple[float, float]]) -> None:
        self.p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))


def _font(px: float, *, mono: bool = False, weight: QFont.Weight = QFont.Weight.DemiBold) -> QFont:
    f = chrome.monospace_font() if mono else QFont(QApplication.font())
    f.setPixelSize(max(1, round(px)))
    f.setWeight(QFont.Weight.Normal if mono else weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def paint(p: QPainter, rect: QRectF, plan: CoverPlan, fill: QColor, ink: QColor, bright: QColor) -> None:
    """The whole cover inside ``rect`` (the caller clips the round corners)."""
    p.save()
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.translate(rect.topLeft())
    p.scale(rect.width() / SHEET_W, rect.height() / SHEET_H)
    sheet = QRectF(0, 0, SHEET_W, SHEET_H)
    ground = QLinearGradient(0, 0, SHEET_W, SHEET_H)
    ground.setColorAt(0.0, fill.lighter(112))
    ground.setColorAt(1.0, fill.darker(122))
    p.fillRect(sheet, ground)
    light = QRadialGradient(SHEET_W * 0.86, SHEET_H * 0.05, SHEET_W * 0.6)
    soft = QColor(ink)
    soft.setAlphaF(0.13)
    light.setColorAt(0.0, soft)
    soft = QColor(ink)
    soft.setAlphaF(0.0)
    light.setColorAt(1.0, soft)
    p.fillRect(sheet, QBrush(light))
    pen = _Ink(p, ink, bright, fill.darker(330), random.Random(plan.seed), plan.title)
    top = _title(pen, plan.title)
    room = QRectF(_SIDE, top + 9, SHEET_W - 2 * _SIDE, SHEET_H - top - 9 - 14)
    if plan.style == "topic" and plan.topic in MOTIFS:
        MOTIFS[plan.topic](pen, room)
    elif plan.style == "code":
        _code(pen, room, plan.lines)
    elif plan.style == "notes":
        _notes(pen, room, plan.lines)
    elif plan.style == "slides":
        _slides(pen, room)
    else:
        _shapes(pen, room)
    p.restore()


def _title(k: _Ink, title: str) -> float:
    """At most two lines, smaller for a long title. Returns where the words end."""
    room = SHEET_W - 2 * _SIDE
    for px in (15, 13, 12):
        font = _font(px)
        lines = _wrap(QFontMetricsF(font), title, room)
        if len(lines) <= 2:
            break
    fm = QFontMetricsF(font)
    if len(lines) > 2:
        lines = [lines[0], fm.elidedText(" ".join(lines[1:]), Qt.TextElideMode.ElideRight, room)]
    k.p.setFont(font)
    k.p.setPen(k.tone(1.0))
    step = px * 1.18
    for i, line in enumerate(lines):
        k.p.drawText(QPointF(_SIDE, 14 + px * 0.86 + i * step), fm.elidedText(line, Qt.TextElideMode.ElideRight, room + 1))
    return 14 + step * len(lines)


def _wrap(fm: QFontMetricsF, text: str, width: float) -> list[str]:
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if not lines[-1] or fm.horizontalAdvance(longer) <= width:
            lines[-1] = longer
        else:
            lines.append(word)
    return lines


# -- one picture for each topic ----------------------------------------------

def _sorting(k: _Ink, r: QRectF) -> None:
    n, gap = 9, 6.0
    w = (r.width() - gap * (n - 1)) / n
    heights = [0.2 + 0.8 * i / (n - 1) for i in range(n)]
    done = 3
    rest = heights[: n - done]
    k.rnd.shuffle(rest)
    for i, h in enumerate(rest + heights[n - done:]):
        k.fill(1.0 if i >= n - done else 0.36, lit=i == n - done)
        k.box(r.left() + i * (w + gap), r.bottom() - h * r.height(), w, h * r.height(), 3.5)


def _searching(k: _Ink, r: QRectF) -> None:
    n, gap = 9, 4.0
    w = (r.width() - gap * (n - 1)) / n
    y = r.center().y() - w / 2 - 5
    found = k.rnd.randint(4, 6)
    value = k.rnd.randint(2, 5)
    for i in range(n):
        inside = found - 2 <= i <= found + 2
        k.fill(1.0 if i == found else (0.42 if inside else 0.16), lit=i == found)
        k.box(r.left() + i * (w + gap), y, w, w, 5)
        k.text(QRectF(r.left() + i * (w + gap), y, w, w), str(value), 9.5, 0.95 if inside else 0.5, dark=i == found)
        value += k.rnd.randint(2, 9)
    x0, x1 = r.left() + (found - 2) * (w + gap), r.left() + (found + 2) * (w + gap) + w
    k.line(1.6, 0.8)
    k.curve([(x0 + 1, y + w + 5), (x0 + 1, y + w + 10), (x1 - 1, y + w + 10), (x1 - 1, y + w + 5)])
    mid = r.left() + found * (w + gap) + w / 2
    k.line(2.0, lit=True)
    k.arrow(QPointF(mid, y - 14), QPointF(mid, y - 4))


def _hashing(k: _Ink, r: QRectF) -> None:
    n, gap = 8, 6.0
    w = min((r.width() - gap * (n - 1)) / n, (r.height() - 10) / 2.4)
    step = (r.width() - w) / (n - 1)
    filled = set(k.rnd.sample(range(n), 5))
    chained = k.rnd.choice(sorted(filled - {0, n - 1}) or [3])
    second = k.rnd.choice(sorted(filled - {chained}))
    for i in range(n):
        x = r.left() + i * step
        k.fill(0.9 if i in filled else 0.22)
        k.box(x, r.top() + 2, w, w, 5)
        if i in (chained, second):
            y = r.top() + 2 + w
            k.line(1.6, 0.7)
            k.p.drawLine(QPointF(x + w / 2, y + 2), QPointF(x + w / 2, y + 8))
            k.fill(1.0 if i == chained else 0.45, lit=i == chained)
            k.box(x, y + 10, w, w, 5)


def _nodes(k: _Ink, spots: Sequence[tuple[float, float, float, float, bool]]) -> None:
    for x, y, size, strength, lit in spots:
        k.fill(strength, lit=lit)
        k.dot(x, y, size)


def _tree(k: _Ink, r: QRectF) -> None:
    levels = 4
    spot: dict[tuple[int, int], tuple[float, float]] = {}
    for d in range(levels):
        for i in range(2 ** d):
            spot[d, i] = (r.left() + r.width() * (2 * i + 1) / 2 ** (d + 1), r.top() + 7 + d * (r.height() - 13) / (levels - 1))
    missing = set(k.rnd.sample(range(8), 3))
    path, i = [(0, 0)], 0
    for d in range(1, levels):
        options = [j for j in (2 * i, 2 * i + 1) if d < levels - 1 or j not in missing]
        if not options:
            break
        i = k.rnd.choice(options)
        path.append((d, i))
    for (d, i), (x, y) in spot.items():
        if d and not (d == levels - 1 and i in missing):
            up = spot[d - 1, i // 2]
            on = (d, i) in path
            k.line(2.0 if on else 1.4, 1.0 if on else 0.38, lit=on)
            k.p.drawLine(QPointF(*up), QPointF(x, y))
    for (d, i), (x, y) in spot.items():
        if not (d == levels - 1 and i in missing):
            on = (d, i) in path
            _nodes(k, [(x, y, (7.5, 6.5, 5.5, 4.5)[d], 1.0, on)])


def _graph(k: _Ink, r: QRectF) -> None:
    base = [(0.03, 0.55), (0.2, 0.12), (0.24, 0.88), (0.45, 0.45), (0.6, 0.95), (0.68, 0.1), (0.84, 0.6), (0.98, 0.2)]
    pts = [(r.left() + 6 + (x + k.rnd.uniform(-0.03, 0.03)) * (r.width() - 12), r.top() + 6 + y * (r.height() - 12)) for x, y in base]
    edges = [(0, 1), (0, 2), (1, 3), (2, 3), (2, 4), (3, 4), (3, 5), (4, 6), (5, 6), (5, 7), (6, 7), (1, 5)]
    path = k.rnd.choice(([0, 1, 3, 5, 7], [0, 2, 3, 5, 6, 7], [0, 2, 4, 6, 7]))
    steps = {tuple(sorted(e)) for e in zip(path, path[1:])}
    for a, b in edges:
        on = (a, b) in steps
        k.line(2.4 if on else 1.3, 1.0 if on else 0.36, lit=on)
        k.p.drawLine(QPointF(*pts[a]), QPointF(*pts[b]))
    _nodes(k, [(x, y, 6.5 if i in path else 5.0, 1.0, i in (path[0], path[-1])) for i, (x, y) in enumerate(pts)])


def _linked(k: _Ink, r: QRectF) -> None:
    n, h = 4, min(38.0, r.height() * 0.6)
    w, gap = 44.0, (r.width() - 4 * 44.0) / 3.4
    y = r.center().y() - h / 2
    for i in range(n):
        x = r.left() + i * (w + gap)
        k.fill(1.0 if i == 0 else 0.3, lit=i == 0)
        k.box(x, y, w, h, 7)
        k.fill(0.95)
        k.dot(x + w - 10, y + h / 2, 3.4)
        k.text(QRectF(x + 2, y, w - 18, h), str(k.rnd.randint(2, 99)), 12, 0.95, dark=i == 0)
        k.line(1.8, 0.9)
        if i < n - 1:
            k.arrow(QPointF(x + w - 10, y + h / 2), QPointF(x + w + gap - 3, y + h / 2))
        else:
            k.p.drawLine(QPointF(x + w - 10, y + h / 2), QPointF(x + w + 7, y + h / 2))
            k.p.drawLine(QPointF(x + w + 7, y + h / 2 - 6), QPointF(x + w + 7, y + h / 2 + 6))


def _stack(k: _Ink, r: QRectF) -> None:
    w, n = 78.0, 4
    h = (r.height() - 8) / (n + 0.6)
    for i in range(n):
        lit = i == n - 1
        k.fill(1.0 if lit else 0.24 + 0.16 * i, lit=lit)
        k.box(r.left() + (8 if lit else 0), r.bottom() - (i + 1) * h - (6 if lit else 0) + 2, w, h - 3, 4)
    x0, size, y = r.left() + w + 40, 22.0, r.center().y() - 11
    count = 4
    step = (r.right() - x0 - size) / (count - 1)
    k.line(1.3, 0.35, dashed=True)
    k.p.drawLine(QPointF(x0 - 12, y - 7), QPointF(r.right(), y - 7))
    k.p.drawLine(QPointF(x0 - 12, y + size + 7), QPointF(r.right(), y + size + 7))
    for i in range(count):
        k.fill(1.0 if i == count - 1 else 0.3 + 0.17 * i, lit=i == count - 1)
        k.box(x0 + i * step, y, size, size, 6)


def _recursion(k: _Ink, r: QRectF) -> None:
    """Half, then half of what is left, turning inward."""
    box, gap, steps = QRectF(r), 3.0, 8
    for i in range(steps):
        x, y, w, h = box.left(), box.top(), box.width(), box.height()
        half_w, half_h = (w - gap) / 2, (h - gap) / 2
        part, box = (
            (QRectF(x, y, half_w, h), QRectF(x + half_w + gap, y, half_w, h)),
            (QRectF(x, y, w, half_h), QRectF(x, y + half_h + gap, w, half_h)),
            (QRectF(x + half_w + gap, y, half_w, h), QRectF(x, y, half_w, h)),
            (QRectF(x, y + half_h + gap, w, half_h), QRectF(x, y, w, half_h)),
        )[i % 4]
        gap = max(1.2, gap * 0.82)
        k.fill(0.15 + 0.12 * i)
        round_by = min(7.0, part.width() / 4, part.height() / 4)
        k.p.drawRoundedRect(part, round_by, round_by)
    k.fill(1.0, lit=True)
    k.p.drawRoundedRect(box.adjusted(-0.6, -0.6, 0.6, 0.6), 1, 1)


def _axes(k: _Ink, r: QRectF) -> None:
    k.line(1.6, 0.5)
    k.curve([(r.left() + 2, r.top()), (r.left() + 2, r.bottom() - 2), (r.right(), r.bottom() - 2)])


def _growth(k: _Ink, r: QRectF) -> None:
    _axes(k, r)
    shapes: list[tuple[Callable[[float], float], bool]] = [
        (lambda t: 0.1, False), (lambda t: 0.12 + 0.2 * math.log2(1 + 7 * t) / 3, False), (lambda t: 0.62 * t, False),
        (lambda t: t * math.log2(1 + 5 * t) / 1.9, False), (lambda t: 5.2 * t * t, True),
    ]
    for i, (f, lit) in enumerate(shapes):
        pts = []
        for s in range(61):
            t = s / 60
            v = f(t)
            if v > 1.0:
                break
            pts.append((r.left() + 6 + t * (r.width() - 8), r.bottom() - 5 - v * (r.height() - 8)))
        k.line(2.8 if lit else 2.0, 1.0 if lit else 0.34 + 0.14 * i, lit=lit)
        k.curve(pts)


def _random(k: _Ink, r: QRectF) -> None:
    radius = r.height() / 2
    c = QPointF(r.center().x() + r.width() * 0.16, r.center().y())
    k.fill(0.1)
    k.dot(c.x(), c.y(), radius)
    k.line(1.8, 0.85)
    k.dot(c.x(), c.y(), radius - 0.9)
    for _ in range(120):
        x, y = k.rnd.uniform(r.left(), r.right()), k.rnd.uniform(r.top() + 1, r.bottom() - 1)
        away = math.hypot(x - c.x(), y - c.y())
        if abs(away - radius) < 3:
            continue
        k.fill(1.0 if away < radius else 0.42, lit=away < radius)
        k.dot(x, y, 1.7)


def _bell(k: _Ink, r: QRectF) -> None:
    def height(t: float) -> float:
        return math.exp(-((t - 0.5) ** 2) / 0.032)

    n = 25
    w = r.width() / n
    for i in range(n):
        t = (i + 0.5) / n
        h = max(0.03, height(t) * k.rnd.uniform(0.82, 1.0)) * (r.height() - 6)
        inside = abs(t - 0.5) < 0.13
        k.fill(1.0 if inside else 0.28, lit=inside)
        k.box(r.left() + i * w + 0.9, r.bottom() - h, w - 1.8, h, 1.6)
    k.line(2.2, 0.95)
    k.curve([(r.left() + s / 80 * r.width(), r.bottom() - 2 - height(s / 80) * (r.height() - 5)) for s in range(81)])


def _hill(t: float) -> float:
    return 0.18 + 0.72 * (0.5 - 0.5 * math.cos(math.pi * min(1.0, t * 1.25))) - 0.12 * max(0.0, t - 0.8) * 5


def _area(k: _Ink, r: QRectF) -> None:
    n = 14
    a, b = 0.14, 0.9
    w = (b - a) * r.width() / n
    for i in range(n):
        t = a + (i + 0.5) * (b - a) / n
        h = _hill(t) * (r.height() - 4)
        k.fill(0.95 if i % 2 == 0 else 0.72, lit=True)
        k.box(r.left() + a * r.width() + i * w + 0.5, r.bottom() - 2 - h, w - 1, h, 1.2)
    _axes(k, r)
    k.line(2.6, 1.0)
    k.curve([(r.left() + 4 + s / 60 * (r.width() - 6), r.bottom() - 2 - _hill(s / 60) * (r.height() - 4)) for s in range(61)])


def _curve(k: _Ink, r: QRectF) -> None:
    _axes(k, r)

    def at(t: float) -> QPointF:
        v = 0.08 + 0.86 / (1 + math.exp(-8 * (t - 0.45)))
        return QPointF(r.left() + 6 + t * (r.width() - 8), r.bottom() - 4 - v * (r.height() - 6))

    t0 = k.rnd.uniform(0.42, 0.56)
    spot = at(t0)
    k.line(1.3, 0.5, dashed=True)
    k.p.drawLine(spot, QPointF(spot.x(), r.bottom() - 3))
    k.p.drawLine(spot, QPointF(r.left() + 3, spot.y()))
    a, b = at(t0 - 0.02), at(t0 + 0.02)
    slope = (b.y() - a.y()) / (b.x() - a.x())
    k.line(2.8, 1.0)
    k.curve([(at(s / 80).x(), at(s / 80).y()) for s in range(81)])
    k.line(1.8, 0.95, lit=True)
    reach = 46.0
    k.p.drawLine(QPointF(spot.x() - reach, spot.y() - slope * reach), QPointF(spot.x() + reach, spot.y() + slope * reach))
    k.fill(1.0, lit=True)
    k.dot(spot.x(), spot.y(), 5.5)
    k.fill(1.0)
    k.dot(spot.x(), spot.y(), 2.2)


def _matrix(k: _Ink, r: QRectF) -> None:
    rows, gap = 4, 4.0
    cell = (r.height() - 6 - gap * (rows - 1)) / rows
    row, col = k.rnd.randrange(rows), k.rnd.randrange(4)
    space = 18.0
    cell_w = min(cell, ((r.width() - 2 * space) / 3 - 14 - 3 * gap) / 4)
    wide = 4 * cell_w + 3 * gap
    space = (r.width() - 3 * (wide + 14)) / 2
    for m in range(3):
        x0, y0 = r.left() + 7 + m * (wide + 14 + space), r.top() + 3
        for i in range(rows):
            for j in range(4):
                on = (m == 0 and i == row) or (m == 1 and j == col) or (m == 2 and (i, j) == (row, col))
                k.fill(1.0 if on else k.rnd.choice((0.22, 0.32, 0.42)), lit=on)
                k.box(x0 + j * (cell_w + gap), y0 + i * (cell + gap), cell_w, cell, 2.5)
        k.line(1.7, 0.85)
        left, right, top, bottom = x0 - 6, x0 + wide + 6, r.top(), r.bottom()
        k.curve([(left + 4, top), (left, top), (left, bottom), (left + 4, bottom)])
        k.curve([(right - 4, top), (right, top), (right, bottom), (right - 4, bottom)])
        if m < 2:
            mark = x0 + wide + 7 + space / 2
            if m == 0:
                k.fill(1.0)
                k.dot(mark, r.center().y(), 2.4)
            else:
                k.p.drawLine(QPointF(mark - 4, r.center().y() - 2.5), QPointF(mark + 4, r.center().y() - 2.5))
                k.p.drawLine(QPointF(mark - 4, r.center().y() + 2.5), QPointF(mark + 4, r.center().y() + 2.5))


def _wave(k: _Ink, r: QRectF) -> None:
    mid, tall = r.center().y(), r.height() / 2 - 3
    k.line(1.3, 0.4)
    k.p.drawLine(QPointF(r.left(), mid), QPointF(r.right(), mid))
    shift = k.rnd.uniform(0, math.pi)
    for width, strength, lit, size, phase in ((2.0, 0.3, False, 0.55, 2.2), (2.2, 0.55, False, 0.8, 1.1), (3.0, 1.0, True, 1.0, 0.0)):
        k.line(width, strength, lit=lit)
        k.curve([(r.left() + s / 120 * r.width(), mid - tall * size * math.sin(s / 120 * 4.4 * math.pi + phase + shift)) for s in range(121)])


def _geometry(k: _Ink, r: QRectF) -> None:
    radius = r.height() / 2 - 1
    c = QPointF(r.left() + r.width() * 0.66, r.center().y())
    k.fill(0.1)
    k.dot(c.x(), c.y(), radius)
    k.line(1.6, 0.6)
    k.dot(c.x(), c.y(), radius)
    angle = k.rnd.uniform(0.95, 1.2)
    a, b = QPointF(c.x() - radius, c.y()), QPointF(c.x() + radius, c.y())
    top = QPointF(c.x() + radius * math.cos(angle * 1.45), c.y() - radius * math.sin(angle * 1.45))
    k.p.setBrush(k.tone(0.24))
    k.p.setPen(QPen(k.tone(1.0), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    k.p.drawPolygon(QPolygonF([a, b, top]))
    turn = math.atan2(top.y() - a.y(), top.x() - a.x())
    k.line(2.6, lit=True)
    k.p.drawArc(QRectF(a.x() - 18, a.y() - 18, 36, 36), 0, round(-math.degrees(turn) * 16))
    side = min(26.0, r.height() * 0.42)
    x = r.left() + 2
    k.fill(0.32)
    k.box(x, r.bottom() - side, side, side, 3)
    k.fill(1.0, lit=True)
    k.p.drawPolygon(QPolygonF([QPointF(x + side + 10, r.bottom()), QPointF(x + side + 10 + side * 1.1, r.bottom()), QPointF(x + side + 10, r.bottom() - side)]))
    k.fill(0.6)
    k.dot(x + side / 2, r.bottom() - side * 1.55, side * 0.36)
    _nodes(k, [(a.x(), a.y(), 3.4, 1.0, False), (b.x(), b.y(), 3.4, 1.0, False), (top.x(), top.y(), 4.2, 1.0, True)])


def _sets(k: _Ink, r: QRectF) -> None:
    radius = r.height() / 2
    cx, cy = r.center().x() + 8, r.center().y()
    left, right = QPainterPath(), QPainterPath()
    left.addEllipse(QPointF(cx - radius * 0.62, cy), radius, radius)
    right.addEllipse(QPointF(cx + radius * 0.62, cy), radius, radius)
    k.fill(0.34)
    k.p.drawPath(left.subtracted(right))
    k.fill(0.18)
    k.p.drawPath(right.subtracted(left))
    k.fill(1.0, lit=True)
    k.p.drawPath(left.intersected(right))
    k.line(1.8, 0.9)
    k.p.drawPath(left)
    k.p.drawPath(right)
    for sign, count in ((-1, 5), (1, 4)):
        for _ in range(count):
            k.fill(0.9)
            k.dot(cx + sign * radius * k.rnd.uniform(0.75, 1.3), cy + radius * k.rnd.uniform(-0.55, 0.55), 2.4)


def _bits(k: _Ink, r: QRectF) -> None:
    cols, rows = 16, 4
    w, h = r.width() / cols, r.height() / rows
    row = k.rnd.randrange(1, 3)
    for i in range(rows):
        for j in range(cols):
            one = k.rnd.random() < 0.5
            on = i == row and 4 <= j < 12
            if on:
                k.fill(0.95 if one else 0.4, lit=one)
                k.box(r.left() + j * w + 1, r.top() + i * h + 1, w - 2, h - 2, 3)
            else:
                k.text(QRectF(r.left() + j * w, r.top() + i * h, w, h), "1" if one else "0", 11, 0.62 if one else 0.26, mono=True)


def _database(k: _Ink, r: QRectF) -> None:
    w, rows = 88.0, 4
    h = r.height() / rows
    a, b = k.rnd.randint(1, 3), k.rnd.randint(1, 3)
    for x, hit in ((r.left(), a), (r.right() - w, b)):
        for i in range(rows):
            on = i == hit
            k.fill(0.92 if i == 0 or on else 0.2, lit=on)
            k.box(x, r.top() + i * h + 1, w, h - 3, 3.5)
            if i and not on:
                for part, length in ((8, 14), (30, 22), (60, k.rnd.randint(10, 20))):
                    k.fill(0.6)
                    k.box(x + part, r.top() + i * h + h / 2 - 1.5, length, 2.4, 1.2)
    y1, y2 = r.top() + (a + 0.5) * h - 0.5, r.top() + (b + 0.5) * h - 0.5
    x1, x2 = r.left() + w, r.right() - w
    path = QPainterPath(QPointF(x1 + 2, y1))
    path.cubicTo(QPointF((x1 + x2) / 2, y1), QPointF((x1 + x2) / 2, y2), QPointF(x2 - 2, y2))
    k.line(2.4, lit=True)
    k.p.drawPath(path)


def _classes(k: _Ink, r: QRectF) -> None:
    w, h = 62.0, r.height() * 0.4
    top = QRectF(r.center().x() - w / 2, r.top(), w, h)
    lit = k.rnd.randrange(3)
    joint = r.top() + r.height() * 0.5
    spots = [r.left(), r.center().x() - w / 2, r.right() - w]
    k.line(1.6, 0.6)
    k.p.drawLine(QPointF(top.center().x(), top.bottom()), QPointF(top.center().x(), joint))
    k.p.drawLine(QPointF(spots[0] + w / 2, joint), QPointF(spots[2] + w / 2, joint))
    for x in spots:
        k.p.drawLine(QPointF(x + w / 2, joint), QPointF(x + w / 2, r.bottom() - h))
    for i, box in enumerate([top] + [QRectF(x, r.bottom() - h, w, h) for x in spots]):
        on = i == lit + 1
        k.fill(1.0 if on or i == 0 else 0.34, lit=on)
        k.p.drawRoundedRect(box, 5, 5)
        k.p.setBrush(k.shade(0.45) if i == 0 or on else k.tone(0.7))
        k.box(box.left() + 8, box.top() + 6, w * 0.46, 3.2, 1.6)
        k.box(box.left() + 8, box.top() + 13, w * 0.66, 2.4, 1.2)


def _lanes(k: _Ink, r: QRectF) -> None:
    rows = 4
    h = r.height() / rows
    lit = k.rnd.randrange(rows)
    for i in range(rows):
        y = r.top() + i * h + 2
        k.fill(0.1)
        k.box(r.left(), y, r.width(), h - 4, (h - 4) / 2)
        x = r.left() + k.rnd.uniform(0, 26)
        first = True
        while x < r.right() - 20:
            w = min(k.rnd.uniform(26, 64), r.right() - x)
            on = i == lit and first
            k.fill(1.0 if on else k.rnd.choice((0.4, 0.6, 0.85)), lit=on)
            k.box(x, y, w, h - 4, (h - 4) / 2)
            x += w + k.rnd.uniform(8, 26)
            first = False
    now = r.left() + r.width() * 0.62
    k.line(1.8, 1.0)
    k.p.drawLine(QPointF(now, r.top() - 1), QPointF(now, r.bottom()))


def _loop(k: _Ink, r: QRectF) -> None:
    track = QRectF(r.left() + 26, r.top() + 7, r.width() - 52, r.height() - 14)
    k.line(2.4, 0.45)
    k.p.drawRoundedRect(track, track.height() / 2, track.height() / 2)
    k.line(2.8, lit=True)
    x = track.center().x()
    k.p.drawLine(QPointF(x - 26, track.top()), QPointF(x + 20, track.top()))
    k.arrow(QPointF(x + 10, track.top()), QPointF(x + 24, track.top()), 6)
    k.line(2.4, 0.9)
    k.arrow(QPointF(x + 10, track.bottom()), QPointF(x - 14, track.bottom()), 6)
    y, s = track.center().y(), 13.0
    k.fill(1.0, lit=True)
    k.p.drawPolygon(QPolygonF([QPointF(track.left(), y - s), QPointF(track.left() + s, y), QPointF(track.left(), y + s), QPointF(track.left() - s, y)]))
    k.fill(1.0)
    k.box(track.right() - 22, y - 10, 44, 20, 6)
    count = 5
    for i in range(count):
        k.fill(1.0 if i < 3 else 0.3)
        k.dot(x + (i - (count - 1) / 2) * 15, y, 3.6)


def _letters(k: _Ink, r: QRectF) -> None:
    words = re.findall(r"[A-Za-z]+", k.title)
    word = max(words, key=len, default="Letters").upper()[:9]
    n, gap = len(word), 5.0
    size = min((r.width() - gap * (n - 1)) / n, r.height() * 0.62)
    x0, y = r.left(), r.center().y() - size / 2
    lit = k.rnd.randrange(n)
    for i, letter in enumerate(word):
        up = -5 if i == lit else 0
        k.fill(1.0 if i == lit else 0.24, lit=i == lit)
        k.box(x0 + i * (size + gap), y + up, size, size, 5)
        k.text(QRectF(x0 + i * (size + gap), y + up, size, size), letter, size * 0.56, dark=i == lit)


def _array(k: _Ink, r: QRectF) -> None:
    n = 7
    size = min(r.width() / n, r.height() - 16)
    w = r.width() / n
    y = r.top() + (r.height() - size - 13) / 2
    lit = k.rnd.randrange(1, n - 1)
    for i in range(n):
        x = r.left() + i * w
        k.fill(1.0 if i == lit else 0.2 + 0.08 * (i % 2), lit=i == lit)
        k.p.drawRect(QRectF(x, y, w, size)) if 0 < i < n - 1 else k.box(x, y, w, size, 5)
        k.text(QRectF(x, y, w, size), str(k.rnd.randint(1, 99)), 13, dark=i == lit)
        k.text(QRectF(x, y + size + 2, w, 11), str(i), 9, 1.0 if i == lit else 0.6, lit=i == lit)


def _machine(k: _Ink, r: QRectF) -> None:
    w, h = 84.0, min(46.0, r.height() - 4)
    box = QRectF(r.center().x() - w / 2, r.center().y() - h / 2, w, h)
    k.line(2.0, 0.6)
    for i in (-1, 0, 1):
        y = box.center().y() + i * h * 0.32
        k.arrow(QPointF(r.left() + 16, y), QPointF(box.left() - 5, y))
    k.line(2.6, lit=True)
    k.arrow(QPointF(box.right() + 5, box.center().y()), QPointF(r.right() - 20, box.center().y()), 6)
    for i, strength in ((-1, 0.4), (0, 0.65), (1, 0.9)):
        k.fill(strength)
        k.dot(r.left() + 7, box.center().y() + i * h * 0.32, 6)
    k.fill(0.95)
    k.p.drawRoundedRect(box, 11, 11)
    k.text(box, "f(x)", 17, dark=True)
    k.fill(1.0, lit=True)
    k.dot(r.right() - 8, box.center().y(), 8)


def _neurons(k: _Ink, r: QRectF) -> None:
    sizes = (3, 5, 5, 4, 2)
    layers = [[(r.left() + 6 + d * (r.width() - 12) / (len(sizes) - 1), r.top() + r.height() * (i + 0.5) / n) for i in range(n)] for d, n in enumerate(sizes)]
    path = [k.rnd.randrange(n) for n in sizes]
    for d in range(len(layers) - 1):
        for i, a in enumerate(layers[d]):
            for j, b in enumerate(layers[d + 1]):
                if (i, j) != (path[d], path[d + 1]):
                    k.line(0.9, 0.24)
                    k.p.drawLine(QPointF(*a), QPointF(*b))
    k.line(2.4, lit=True)
    k.curve([layers[d][i] for d, i in enumerate(path)])
    for d, layer in enumerate(layers):
        _nodes(k, [(x, y, 4.8, 1.0, i == path[d]) for i, (x, y) in enumerate(layer)])


def _network(k: _Ink, r: QRectF) -> None:
    c = r.center()
    spots = [(0.06, 0.2), (0.1, 0.84), (0.3, 0.5), (0.72, 0.5), (0.92, 0.16), (0.95, 0.82)]
    lit = k.rnd.randrange(len(spots))
    for i, (x, y) in enumerate(spots):
        at = QPointF(r.left() + 8 + x * (r.width() - 16), r.top() + 4 + y * (r.height() - 8))
        k.line(2.4 if i == lit else 1.4, 1.0 if i == lit else 0.42, lit=i == lit, dashed=i != lit)
        k.p.drawLine(c, at)
    for i, (x, y) in enumerate(spots):
        at = QPointF(r.left() + 8 + x * (r.width() - 16), r.top() + 4 + y * (r.height() - 8))
        k.fill(1.0 if i == lit else 0.75, lit=i == lit)
        k.box(at.x() - 11, at.y() - 7.5, 22, 13, 3)
        k.box(at.x() - 7, at.y() + 7, 14, 2, 1)
    k.fill(1.0)
    k.dot(c.x(), c.y(), 13)
    k.line(2.0, 0.35)
    k.dot(c.x(), c.y(), 19)


def _grid(k: _Ink, r: QRectF) -> None:
    cols, rows, gap = 13, 5, 3.0
    w, h = (r.width() - gap * (cols - 1)) / cols, (r.height() - gap * (rows - 1)) / rows
    path, i, j = {(0, 0)}, 0, 0
    while (i, j) != (rows - 1, cols - 1):
        down = i < rows - 1 and (j == cols - 1 or k.rnd.random() < (rows - 1 - i) / (rows + cols - 2 - i - j))
        i, j = (i + 1, j) if down else (i, j + 1)
        path.add((i, j))
    for i in range(rows):
        for j in range(cols):
            on = (i, j) in path
            k.fill(1.0 if on else 0.1 + 0.4 * (i + j) / (rows + cols), lit=on)
            k.box(r.left() + j * (w + gap), r.top() + i * (h + gap), w, h, 2.6)


def _orbit(k: _Ink, r: QRectF) -> None:
    def at(t: float) -> QPointF:
        return QPointF(r.left() + 6 + t * (r.width() - 12), r.bottom() - 4 - 4 * t * (1 - t) * (r.height() - 12))

    k.line(1.6, 0.5)
    k.p.drawLine(QPointF(r.left(), r.bottom() - 1), QPointF(r.right(), r.bottom() - 1))
    k.line(1.8, 0.55, dashed=True)
    k.curve([(at(s / 60).x(), at(s / 60).y()) for s in range(61)])
    t = k.rnd.uniform(0.24, 0.36)
    for i in range(5):
        spot = at(t * i / 4)
        k.fill(0.18 + 0.14 * i)
        k.dot(spot.x(), spot.y(), 4 + i * 0.5)
    ball = at(t)
    k.line(2.2, 1.0)
    k.arrow(ball, QPointF(ball.x() + 38, ball.y()), 5)
    k.arrow(ball, QPointF(ball.x(), min(r.bottom() - 6, ball.y() + 26)), 5)
    k.fill(1.0, lit=True)
    k.dot(ball.x(), ball.y(), 8)


def _molecule(k: _Ink, r: QRectF) -> None:
    size = r.height() * 0.3
    centers = [(r.center().x() + (i - 1) * size * math.sqrt(3), r.center().y() + 3) for i in range(3)]
    lit = k.rnd.randrange(6)
    for n, (cx, cy) in enumerate(centers):
        ring = [(cx + size * math.sin(math.pi / 3 * i), cy - size * math.cos(math.pi / 3 * i)) for i in range(6)]
        k.line(2.2, 0.8)
        k.p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in ring]))
        k.line(1.4, 0.4)
        k.dot(cx, cy, size * 0.5)
        _nodes(k, [(x, y, 4.0, 1.0, n == 1 and i == lit) for i, (x, y) in enumerate(ring)])
    for x, sign in ((centers[0][0] - size * 0.87, -1), (centers[2][0] + size * 0.87, 1)):
        k.line(2.2, 0.8)
        k.p.drawLine(QPointF(x, centers[0][1] - size * 0.5), QPointF(x + sign * 22, centers[0][1] - size * 0.95))
        k.fill(0.95, lit=sign > 0)
        k.dot(x + sign * 24, centers[0][1] - size, 6)


MOTIFS: dict[str, Callable[[_Ink, QRectF], None]] = {
    "sorting": _sorting, "searching": _searching, "hashing": _hashing, "tree": _tree, "graph": _graph, "linked": _linked,
    "stack": _stack, "recursion": _recursion, "growth": _growth, "random": _random, "bell": _bell, "area": _area,
    "curve": _curve, "matrix": _matrix, "wave": _wave, "geometry": _geometry, "sets": _sets, "bits": _bits,
    "database": _database, "classes": _classes, "lanes": _lanes, "loop": _loop, "letters": _letters, "array": _array,
    "machine": _machine, "neurons": _neurons, "network": _network, "grid": _grid, "orbit": _orbit, "molecule": _molecule,
}


# -- lessons whose topic is not clear ----------------------------------------

def _code(k: _Ink, r: QRectF, lines: Sequence[str]) -> None:
    """The lesson's own code in a small editor that runs off the corner of the cover."""
    pane = QRectF(r.left() + 10, r.top(), SHEET_W, SHEET_H)
    k.p.setPen(Qt.PenStyle.NoPen)
    k.p.setBrush(k.shade(0.72))
    k.p.drawRoundedRect(pane, 9, 9)
    for i in range(3):
        k.fill(1.0 if i == 0 else 0.4, lit=i == 0)
        k.dot(pane.left() + 11 + i * 8, pane.top() + 9, 2.2)
    font = _font(8, mono=True)
    fm = QFontMetricsF(font)
    k.p.setFont(font)
    y = pane.top() + 24
    for line in lines:
        if y > SHEET_H + 8:
            break
        x = pane.left() + 11 + fm.horizontalAdvance(" ") * (len(line) - len(line.lstrip()))
        for piece in re.findall(r"\s+|\"[^\"]*\"?|'[^']*'?|#.*|//.*|/\*.*|\w+|.", line.lstrip()):
            if piece.startswith(("//", "/*")) or (piece.startswith("#") and not piece.startswith(("#include", "#define"))):
                k.p.setPen(k.tone(0.45))
            elif piece in _KEYWORDS or piece.startswith("#"):
                k.p.setPen(k.tone(1.0, lit=True))
            elif piece[:1] in "\"'":
                k.p.setPen(k.tone(0.7))
            else:
                k.p.setPen(k.tone(0.95))
            k.p.drawText(QPointF(x, y), piece)
            x += fm.horizontalAdvance(piece)
        y += 11.5


def _notes(k: _Ink, r: QRectF, points: Sequence[str]) -> None:
    """The lesson's own headings, as a page that runs off the bottom."""
    pane = QRectF(r.left() + 10, r.top(), r.width() - 10, SHEET_H)
    k.fill(0.13)
    k.p.drawRoundedRect(pane, 9, 9)
    fm = QFontMetricsF(_font(10))
    for i, words in enumerate(points[:5]):
        y = pane.top() + 9 + i * 18
        k.fill(1.0 if i == 0 else 0.5, lit=i == 0)
        k.dot(pane.left() + 14, y + 8, 3.0)
        room = QRectF(pane.left() + 25, y, pane.width() - 36, 16)
        k.text(room, fm.elidedText(words, Qt.TextElideMode.ElideRight, room.width()), 10, 0.95 - 0.12 * i, left=True)


def _slides(k: _Ink, r: QRectF) -> None:
    h = r.height() * 0.86
    w = h * 16 / 9
    for i, strength in enumerate((0.16, 0.3, 0.95)):
        x, y = r.right() - w - (2 - i) * 26, r.top() + (2 - i) * -1 + i * 3.5
        k.fill(strength)
        k.box(x, y, w, h, 7)
    x, y = r.right() - w, r.top() + 7
    k.fill(1.0, lit=True)
    k.box(x + 10, y + 10, w * 0.42, 5, 2.5)
    k.p.setBrush(k.shade(0.4))
    for i, part in enumerate((0.72, 0.6, 0.66)):
        k.box(x + 10, y + 22 + i * 9, w * part, 3, 1.5)


def _shapes(k: _Ink, r: QRectF) -> None:
    """Quarter circles, dots and tiles: a different pattern for every lesson."""
    size = r.height() / 2 - 2
    cols = max(1, int((r.width() + 4) // (size + 4)))
    gap = (r.width() - cols * size) / max(1, cols - 1)
    lit = {k.rnd.randrange(2 * cols) for _ in range(2)}
    for n in range(2 * cols):
        cell = QRectF(r.left() + (n % cols) * (size + gap), r.top() + (n // cols) * (size + 4), size, size)
        k.fill(1.0 if n in lit else k.rnd.choice((0.16, 0.28, 0.5, 0.85)), lit=n in lit)
        kind = k.rnd.randrange(5)
        if kind == 0:
            k.p.drawEllipse(cell)
        elif kind == 1:
            k.p.drawRoundedRect(cell, 5, 5)
        elif kind == 2:
            corner = k.rnd.choice((cell.topLeft(), cell.topRight(), cell.bottomLeft(), cell.bottomRight()))
            k.p.save()
            k.p.setClipRect(cell)
            k.p.drawEllipse(corner, size, size)
            k.p.restore()
        elif kind == 3:
            k.p.drawChord(QRectF(cell.left(), cell.top(), size, size * 2), 0, 180 * 16)
        else:
            k.dot(cell.center().x(), cell.center().y(), size * 0.24)
