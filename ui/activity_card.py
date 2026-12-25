"""Full-screen question card on the projector, for polls and Pause & Predict.

It is laid over the projector window, so whatever was there is untouched underneath. The text is
as large as fits: sizes are shares of the projector's height, made smaller only when the question
or the options need the room. Showing the card never takes the keyboard from the laptop.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import escape
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QLabel, QLayout, QSizePolicy, QVBoxLayout, QWidget

from domain.polls import PollResults
from ui import chrome
from ui.foreground import come_forward
from ui.chart_style import gradient_pair, horizontal_bar_gradient, is_dark_surface, rounded_right_bar_path, token_color
from ui.file_colors import palette_gradient_hex

_SMALLEST = 0.3  # of the wanted size; text never gets smaller than this


def set_text_px(label: QWidget, px: int, bold: bool = False) -> None:
    """The size goes in the label's own stylesheet: the app's stylesheet wins over setFont()."""
    label.setStyleSheet(f"font-size: {max(12, int(px))}px; font-weight: {700 if bold else 400};")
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


class ResultBars(QWidget):
    """Results for the back row: each option and its count on a line, the bar under it."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.results: Optional[PollResults] = None

    def layout_rows(self) -> tuple[QFont, list[BarRow]]:
        font = QFont(self.font())
        r = self.results
        if r is None or not r.revealed or not r.counts:
            return font, []
        n, w = len(r.counts), float(self.width())
        row_h = min(self.height() / n, self.window().height() * 0.24)
        font.setPixelSize(max(12, int(min(row_h * 0.46, self.window().height() * 0.085))))
        fm = QFontMetricsF(font)
        bar_h, line_h = row_h * 0.3, fm.height()
        votes, top = sum(c for _l, c in r.counts), max(1, max(c for _l, c in r.counts))
        out = []
        for i, (label, count) in enumerate(r.counts):
            y = i * row_h
            pct = round(100 * count / votes) if votes else 0
            text = f"{count} ({pct}%)"
            cw = fm.horizontalAdvance(text) + 4
            label_rect = QRectF(0, y, max(20.0, w - cw - 24), line_h)
            track = QRectF(0, y + line_h + row_h * 0.02, w, bar_h)
            bar = QRectF(track)
            bar.setWidth(w * count / top)
            out.append(BarRow(fm.elidedText(label, Qt.TextElideMode.ElideRight, label_rect.width()), label_rect,
                              text, QRectF(w - cw, y, cw, line_h), track, bar))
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
        p.setFont(font)
        for i, row in enumerate(rows):
            p.setPen(fg)
            p.drawText(row.label_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, row.label_text)
            p.drawText(row.count_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, row.count_text)
            p.setPen(Qt.PenStyle.NoPen)
            rad = min(10.0, row.track.height() * 0.3)
            p.setBrush(track)
            p.drawRoundedRect(row.track, rad, rad)
            if row.bar_rect.width() > 0.5:
                start_hex, end_hex = palette_gradient_hex(i, colors)
                start = QColor(start_hex) if start_hex else accent
                end = QColor(end_hex) if end_hex else start
                if not start.isValid():
                    start, end = gradient_pair(accent, colors)
                p.setBrush(horizontal_bar_gradient(row.bar_rect, start, end, dark=dark))
                p.drawPath(rounded_right_bar_path(row.bar_rect, min(rad, row.bar_rect.width() / 2)))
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
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setObjectName("activityMuted")
        lay.addWidget(self.lbl_title)
        self.lbl_question = QLabel("", self)
        self.lbl_question.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.lbl_question)
        lay.addStretch(1)
        self.lbl_options = QLabel("", self)
        self.lbl_options.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.lbl_options)
        self.bars = ResultBars(self)
        self.bars.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay.addWidget(self.bars, 100)
        lay.addStretch(1)
        self.lbl_match = QLabel("", self)
        lay.addWidget(self.lbl_match)
        self.lbl_hint = QLabel("", self)
        self.lbl_hint.setObjectName("activityMuted")
        lay.addWidget(self.lbl_hint)
        for label in (self.lbl_question, self.lbl_options, self.lbl_match, self.lbl_hint):
            label.setWordWrap(True)

    # -- content
    def set_content(self, question: str, options: Sequence[tuple[str, str]], *, hint: str,
                    results: Optional[PollResults] = None, note: str = "") -> None:
        shown = results is not None
        self.lbl_question.setText(question)
        self.lbl_options.setText("".join(
            f"<p style='margin-top:0; margin-bottom:10px'><b>{escape(a)}</b>&nbsp;&nbsp;&nbsp;{escape(o)}</p>" for a, o in options))
        self.lbl_options.setVisible(bool(options) and not shown)
        self.bars.results = results
        self.bars.setVisible(shown)
        self.bars.update()
        self.lbl_match.setText(note)
        self.lbl_match.setVisible(bool(note))
        self.lbl_hint.setText(hint)
        self.lbl_hint.setVisible(bool(hint) and not shown)
        self._fit()

    def apply_colors(self, colors: dict) -> None:
        bg = colors.get("surface", "black")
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
        labels = [(self.lbl_title, 0.045, False), (self.lbl_question, 0.095, True), (self.lbl_options, 0.085, False),
                  (self.lbl_match, 0.06, True), (self.lbl_hint, 0.042, False)]
        labels = [row for row in labels if not row[0].isHidden()]
        for label, _s, _b in labels:
            label.setMinimumHeight(0)  # heightForWidth() counts the last fit's minimum
        parts = len(labels) + 2 + (0 if self.bars.isHidden() else 1)
        room = h - 2 * edge - parts * self._lay.spacing()
        if not self.bars.isHidden():
            room -= int(h * 0.42)  # the bars need their share
        scale = 1.0
        while True:
            for label, share, bold in labels:
                set_text_px(label, h * share * scale, bold)
            need = sum(label.heightForWidth(w - 2 * side) if label.wordWrap() else label.sizeHint().height()
                       for label, _s, _b in labels)
            if need <= room or scale <= _SMALLEST:
                break
            scale -= 0.05
        for label, _s, _b in labels:
            if label.wordWrap():
                label.setMinimumHeight(label.heightForWidth(w - 2 * side))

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
