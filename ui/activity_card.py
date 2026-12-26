"""Full-screen question card on the projector, for polls and Pause & Predict.

The question is at the top, the answers are rows with a letter, and the results are long bars.

It is laid over the projector window, so whatever was there is untouched underneath. The text is
as large as fits: sizes are shares of the projector's height, made smaller only when the question
or the options need the room. Showing the card never takes the keyboard from the laptop.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QTextLayout, QTextOption
from PySide6.QtWidgets import QLabel, QLayout, QSizePolicy, QVBoxLayout, QWidget

from domain.polls import PollResults
from ui import chrome
from ui.foreground import come_forward
from ui.chart_style import gradient_pair, horizontal_bar_gradient, is_dark_surface, token_color
from ui.file_colors import palette_gradient_hex

_SMALLEST = 0.3  # of the wanted size; text never gets smaller than this
_BLUE, _GREEN = 6, 2  # chart colours: an answer, and the right one
RIGHT_ANSWER = "Right answer"


def answered(total: int, joined: int) -> str:
    """How many have answered. Raised hands can make that more than the phones that joined."""
    if joined >= max(1, total):
        return f"{total} of {joined} answered"
    return f"{total} answered" if total else ""


def set_text_px(label: QWidget, px: int, bold: bool = False, extra: str = "") -> None:
    """The size goes in the label's own stylesheet: the app's stylesheet wins over setFont()."""
    label.setStyleSheet(f"font-size: {max(12, int(px))}px; font-weight: {600 if bold else 400}; {extra}")
    label.ensurePolished()


def projector_target(window) -> Optional[tuple[QRect, Optional[QWidget]]]:
    """Where a card goes: over the open projector, else the screen it would use. None when that
    is the screen the lecturer is working on, where a card would only be in the way."""
    stage = window.stage_mode_window
    if stage.isVisible():
        return stage.geometry(), stage
    s = window.controller.settings
    rect = window.display_manager.select_stage_geometry(
        preferred_name=str(s.get("presentation.stage_display") or "primary"),
        stage_on_external=bool(s.get("display.stage_on_external")),
    )
    own = window.screen()
    return None if own is not None and own.geometry().intersects(rect) else (rect, None)


@dataclass(frozen=True)
class BarRow:
    label_text: str
    label_rect: QRectF
    count_text: str
    count_rect: QRectF
    track: QRectF
    bar_rect: QRectF
    chip_rect: Optional[QRectF] = None  # only beside the right answer


@dataclass(frozen=True)
class AnswerRow:
    letter: str
    text: str
    rect: QRectF


class AnswerRows(QWidget):
    """The answers to choose from: one rounded row each, with the letter in a circle."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._options: tuple[tuple[str, str], ...] = ()
        self._px, self._pad, self._gap = 24, 8, 8
        self.setAccessibleName("Answers")

    def set_options(self, options: Sequence[tuple[str, str]]) -> None:
        self._options = tuple(options)
        self.setAccessibleDescription("\n".join(f"{a}: {o}" for a, o in self._options))
        self.update()

    def set_scale(self, px: int, pad: int, gap: int) -> None:
        self._px, self._pad, self._gap = max(12, px), pad, gap
        self.update()

    def font_now(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(self._px)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _text_left(self) -> float:
        return self._px * 2.2

    def _laid_out(self, text: str, width: float) -> tuple[QTextLayout, float]:
        layout = QTextLayout(text.replace("\n", "\u2028"), self.font_now())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        y = 0.0
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(20.0, width - self._text_left() - self._px * 0.4))
            line.setPosition(QPointF(0, y))
            y += line.height()
        layout.endLayout()
        return layout, y

    def _heights(self, width: float) -> list[float]:
        return [max(self._laid_out(text, width)[1], self._px * 1.25) + 2 * self._pad for _a, text in self._options]

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return int(sum(self._heights(width)) + self._gap * max(0, len(self._options) - 1) + 1)

    def rows(self) -> list[AnswerRow]:
        out, y, w = [], 0.0, float(self.width())
        for (letter, text), h in zip(self._options, self._heights(w)):
            out.append(AnswerRow(letter, text, QRectF(0, y, w, h)))
            y += h + self._gap
        return out

    def paintEvent(self, _e) -> None:  # noqa: N802
        colors = chrome.current_colors()
        fallback = self.palette().color(self.palette().ColorRole.WindowText)
        ink = token_color(colors, "text", fallback)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for row in self.rows():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(token_color(colors, "surface", fallback))
            corner = min(self._px * 0.6, row.rect.height() / 2)
            p.drawRoundedRect(row.rect, corner, corner)
            side = self._px * 1.25
            disc = QRectF(self._px * 0.4, row.rect.center().y() - side / 2, side, side)
            p.setBrush(token_color(colors, "accent-subtle", fallback))
            p.drawEllipse(disc)
            font = self.font_now()
            font.setPixelSize(max(10, int(self._px * 0.78)))
            p.setFont(font)
            p.setPen(token_color(colors, "accent", fallback))
            p.drawText(disc, Qt.AlignmentFlag.AlignCenter, row.letter)
            layout, height = self._laid_out(row.text, row.rect.width())
            p.setPen(ink)
            layout.draw(p, QPointF(self._text_left(), row.rect.center().y() - height / 2))
        p.end()


class ResultBars(QWidget):
    """Results for the back row: each option and its count on a line, the bar under it."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.results: Optional[PollResults] = None
        self.right: Optional[int] = None  # the row whose answer turned out to be right

    def chip_font(self, font: QFont) -> QFont:
        small = QFont(font)
        small.setPixelSize(max(12, int(font.pixelSize() * 0.5)))
        return small

    def layout_rows(self) -> tuple[QFont, list[BarRow]]:
        font = QFont(self.font())
        r = self.results
        if r is None or not r.revealed or not r.counts:
            return font, []
        n, w = len(r.counts), float(self.width())
        row_h = min(self.height() / n, self.window().height() * 0.24)
        font.setPixelSize(max(12, int(min(row_h * 0.46, self.window().height() * 0.085))))
        font.setWeight(QFont.Weight.DemiBold)
        fm = QFontMetricsF(font)
        bar_h, line_h = row_h * 0.22, fm.height()
        votes = sum(c for _l, c in r.counts)
        out = []
        for i, (label, count) in enumerate(r.counts):
            y = i * row_h
            pct = round(100 * count / votes) if votes else 0
            text = f"{count} ({pct}%)"
            cw = fm.horizontalAdvance(text) + 4
            chip_w = 0.0
            if i == self.right:
                chip_w = QFontMetricsF(self.chip_font(font)).horizontalAdvance(RIGHT_ANSWER) + font.pixelSize() * 0.6
            label_rect = QRectF(0, y, max(20.0, w - cw - 24 - (chip_w + font.pixelSize() * 0.5 if chip_w else 0)), line_h)
            shown = fm.elidedText(label, Qt.TextElideMode.ElideRight, label_rect.width())
            chip = None
            if chip_w:
                chip_h = font.pixelSize() * 0.75
                chip = QRectF(fm.horizontalAdvance(shown) + font.pixelSize() * 0.35, y + (line_h - chip_h) / 2, chip_w, chip_h)
            track = QRectF(0, y + line_h + row_h * 0.04, w, bar_h)
            bar = QRectF(track)
            share = count / votes if votes else 0.0
            bar.setWidth(max(bar_h, w * share) if share else 0.0)  # never shorter than its round ends
            out.append(BarRow(shown, label_rect, text, QRectF(w - cw, y, cw, line_h), track, bar, chip))
        return font, out

    def paintEvent(self, _e) -> None:  # noqa: N802
        font, rows = self.layout_rows()
        if not rows:
            return
        colors = chrome.current_colors()
        fg = token_color(colors, "text", self.palette().color(self.palette().ColorRole.Text))
        surface = token_color(colors, "surface", self.palette().color(self.backgroundRole()))
        accent = token_color(colors, "accent", self.palette().color(self.palette().ColorRole.Highlight))
        dark = is_dark_surface(colors, surface)
        track = token_color(colors, "chart-track", surface.lighter(130) if dark else surface.darker(108))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        muted = token_color(colors, "text-muted", fg)
        for i, row in enumerate(rows):
            p.setFont(font)
            p.setPen(fg)
            p.drawText(row.label_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, row.label_text)
            p.setPen(muted)
            p.drawText(row.count_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, row.count_text)
            p.setPen(Qt.PenStyle.NoPen)
            if row.chip_rect is not None:
                p.setBrush(token_color(colors, "success-bg", track))
                p.drawRoundedRect(row.chip_rect, row.chip_rect.height() / 2, row.chip_rect.height() / 2)
                p.setFont(self.chip_font(font))
                p.setPen(token_color(colors, "success", fg))
                p.drawText(row.chip_rect, Qt.AlignmentFlag.AlignCenter, RIGHT_ANSWER)
                p.setPen(Qt.PenStyle.NoPen)
            rad = row.track.height() / 2
            p.setBrush(track)
            p.drawRoundedRect(row.track, rad, rad)
            if row.bar_rect.width() > 0.5:
                start_hex, end_hex = palette_gradient_hex(_GREEN if i == self.right else _BLUE, colors)
                start = QColor(start_hex) if start_hex else accent
                end = QColor(end_hex) if end_hex else start
                if not start.isValid():
                    start, end = gradient_pair(accent, colors)
                p.setBrush(horizontal_bar_gradient(row.bar_rect, start, end, dark=dark))
                p.drawRoundedRect(row.bar_rect, rad, rad)
        p.end()


class ShowWatch(QObject):
    """Calls ``fn`` when the watched window is shown or hidden."""

    def __init__(self, fn: Callable[[], None]) -> None:
        super().__init__()
        self._fn = fn
        self._watched: Optional[QWidget] = None

    def presenter_view(self, window) -> Optional[QWidget]:
        """The Presenter View when it is on screen, else None; from now on it is watched."""
        view = getattr(getattr(window, "presenter", None), "view", None)
        if view is None or not hasattr(view, "host_activity"):
            return None
        if self._watched is not view:
            self._watched = view
            view.installEventFilter(self)
        return view if view.isVisible() else None

    def eventFilter(self, _obj, ev) -> bool:  # noqa: N802
        if ev.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            self._fn()
        return False


class ActivityCardWindow(QWidget):
    #: Clicked or Esc pressed on the card itself.
    dismissed = Signal()

    def __init__(self, title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName("activityCard")
        self.setWindowTitle(title)
        self._follow: Optional[QWidget] = None
        lay = self._lay = QVBoxLayout(self)
        lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)  # a smaller projector may follow a larger one
        self.lbl_question = QLabel("", self)
        self.lbl_question.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.lbl_question)
        self.lbl_count = QLabel("", self)
        self.lbl_count.setObjectName("activityMuted")
        lay.addWidget(self.lbl_count)
        lay.addStretch(1)
        self.options = AnswerRows(self)
        lay.addWidget(self.options)
        self.bars = ResultBars(self)
        self.bars.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay.addWidget(self.bars, 100)
        lay.addStretch(1)
        self.lbl_match = QLabel("", self)
        lay.addWidget(self.lbl_match)
        self.lbl_hint = QLabel("", self)
        self.lbl_hint.setObjectName("activityMuted")
        lay.addWidget(self.lbl_hint)
        for label in (self.lbl_question, self.lbl_match, self.lbl_hint):
            label.setWordWrap(True)

    # -- content
    def set_content(self, question: str, options: Sequence[tuple[str, str]], *, hint: str,
                    results: Optional[PollResults] = None, note: str = "", count: str = "",
                    right: Optional[int] = None) -> None:
        shown = results is not None
        self.lbl_question.setText(question)
        self.lbl_count.setText(count)
        self.lbl_count.setVisible(shown and bool(count))
        self.options.set_options(options)
        self.options.setVisible(bool(options) and not shown)
        self.bars.results, self.bars.right = results, right
        self.bars.setVisible(shown)
        self.bars.update()
        self.lbl_match.setText(note)
        self.lbl_match.setVisible(bool(note))
        self.lbl_hint.setText("      ".join(part for part in (hint, count) if part))
        self.lbl_hint.setVisible(bool(hint) and not shown)
        self._fit()

    def apply_colors(self, colors: dict) -> None:
        bg = colors.get("bg", "black")
        fg = colors.get("text", "white")
        muted = colors.get("text-muted", fg)
        self.setStyleSheet(
            f"QWidget#activityCard {{ background: {bg}; }}"
            f" QLabel {{ color: {fg}; background: transparent; }}"
            f" QLabel#activityMuted {{ color: {muted}; }}"
        )
        self.setAutoFillBackground(True)
        self._fit()

    # -- size
    def _fit(self) -> None:
        """The largest text with which every word is on the page."""
        h, w = max(240, self.height()), max(320, self.width())
        side, edge = int(w * 0.045), int(h * 0.05)
        self._lay.setContentsMargins(side, edge, side, edge)
        self._lay.setSpacing(int(h * 0.022))
        labels = [(self.lbl_question, 0.095, True), (self.lbl_count, 0.042, False),
                  (self.lbl_match, 0.06, True), (self.lbl_hint, 0.042, False)]
        labels = [row for row in labels if not row[0].isHidden()]
        for label, _s, _b in labels:
            label.setMinimumHeight(0)  # heightForWidth() counts the last fit's minimum
        answers = not self.options.isHidden()
        parts = len(labels) + 2 + (not self.bars.isHidden()) + answers
        room = h - 2 * edge - parts * self._lay.spacing()
        if not self.bars.isHidden():
            room -= int(h * 0.42)  # the bars need their share
        # The rows give up their own padding before any word gets smaller.
        tries = [(1.0, int(h * 0.02), int(h * 0.022))] if answers else []
        scale = 1.0
        while scale > _SMALLEST:
            tries.append((scale, int(h * 0.004), int(h * 0.008)))
            scale -= 0.05
        for scale, pad, gap in tries:
            for label, share, bold in labels:
                set_text_px(label, h * share * scale, bold)
            need = sum(label.heightForWidth(w - 2 * side) if label.wordWrap() else label.sizeHint().height()
                       for label, _s, _b in labels)
            if answers:
                self.options.set_scale(int(h * 0.085 * scale), pad, gap)
                need += self.options.heightForWidth(w - 2 * side)
            if need <= room:
                break
        for label, _s, _b in labels:
            if label.wordWrap():
                label.setMinimumHeight(label.heightForWidth(w - 2 * side))
        if answers:
            self.options.setFixedHeight(self.options.heightForWidth(w - 2 * side))

    # -- placement
    def show_on(self, rect: QRect, follow: Optional[QWidget] = None) -> None:
        if self._follow is not None and self._follow is not follow:
            self._follow.removeEventFilter(self)
        self._follow = follow
        if follow is not None:
            follow.installEventFilter(self)
        self.setGeometry(rect)
        self._fit()
        self.show()
        self.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self._follow and self.isVisible() and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self.setGeometry(self._follow.geometry())
        return False

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.dismissed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class CardHost(QObject):
    """Shows one activity's card on the projector and takes it off again. The card goes where the
    projector goes: off when it is unplugged, back when it returns, in front when its view opens."""

    def __init__(self, window, card: ActivityCardWindow) -> None:
        super().__init__(card)
        self._w, self.card = window, card
        self._wanted = False
        window.stage_mode_window.installEventFilter(self)
        window.display_manager.screens_changed.connect(self._later)

    def _later(self) -> None:
        QTimer.singleShot(0, self, self._replace)

    def _replace(self) -> None:
        if self._wanted:
            self.show()

    def eventFilter(self, _obj, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            self._later()
        return False

    def show(self) -> bool:
        self._wanted = True
        target = projector_target(self._w)
        if target is None:
            self.card.hide()
            return False
        rect, follow = target
        fresh = not self.card.isVisible()
        if fresh:
            self.card.apply_colors(chrome.current_colors())
        if fresh or self.card._follow is not follow or self.card.geometry() != rect:
            self.card.show_on(rect, follow)
        if fresh:
            own = self._w.screen()
            if own is not None and not own.geometry().intersects(rect):
                view = getattr(getattr(self._w, "presenter", None), "view", None)
                come_forward(view if view is not None and view.isVisible() else self._w)
        return True

    def hide(self) -> None:
        self._wanted = False
        self.card.hide()
