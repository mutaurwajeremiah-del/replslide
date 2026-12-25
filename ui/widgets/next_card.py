"""What comes next in the show, as one large button: the cue of this slide, else the next slide (v2.9.1)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from application.presenter_view import SlidePeek
from ui import chrome
from ui.labels import presenter as L

_PICTURE = QSize(148, 84)
_CIRCLE = 52


def rounded(pix: QPixmap, radius: float) -> QPixmap:
    """The same picture with round corners; ``radius`` in screen units."""
    out = QPixmap(pix.size())
    out.setDevicePixelRatio(pix.devicePixelRatio())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, pix.deviceIndependentSize().width(), pix.deviceIndependentSize().height()), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pix)
    p.end()
    return out


class _Mark(QWidget):
    """The round green mark of a cue."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedSize(_CIRCLE, _CIRCLE)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(chrome.current_colors().get("success", "green")))
        p.drawEllipse(self.rect())
        at = self.rect().adjusted(15, 14, -13, -14)
        chrome.icon("play", role="on-accent", size=24).paint(p, at)
        p.end()


class NextCard(QPushButton):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("nextCard")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space / Enter never run a cue
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cue: Optional[str] = None
        self._peek: Optional[SlidePeek] = None
        row = QHBoxLayout(self)
        row.setContentsMargins(22, 8, 22, 8)
        row.setSpacing(20)
        self.mark = _Mark(self)
        row.addWidget(self.mark)
        self.image = QLabel(self)
        self.image.setAccessibleName("Next slide preview")
        row.addWidget(self.image)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addStretch(1)
        self.lbl_heading = QLabel(L.NEXT_UP, self)
        self.lbl_heading.setObjectName("nextLine")
        self.lbl_what = QLabel("", self)
        self.lbl_what.setObjectName("nextWhat")
        self.caption = QLabel("", self)
        self.caption.setObjectName("nextLine")
        for lab in (self.lbl_heading, self.lbl_what, self.caption):
            lab.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            words.addWidget(lab)
        words.addStretch(1)
        row.addLayout(words, 1)
        for w in (self.mark, self.image, self.lbl_heading, self.lbl_what, self.caption):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.set_small(False)

    def set_small(self, on: bool) -> None:
        self.setFixedHeight(84 if on else 132)
        self._picture = QSize(100, 57) if on else _PICTURE
        self._refresh()

    def show_peek(self, peek: Optional[SlidePeek]) -> None:
        if peek != self._peek:
            self._peek = peek
            self._refresh()

    def set_cue(self, what: Optional[str]) -> None:
        if what != self.cue:
            self.cue = what
            self._refresh()

    def _refresh(self) -> None:
        cue, peek = self.cue, self._peek
        pix = QPixmap()
        if cue:
            what, line = cue[:1].upper() + cue[1:], L.CUE_LINE
            tip = f"{L.run_cue(cue)} (Alt+Enter)"
        elif peek is None or not peek.slide:
            what, line = (L.END_OF_SHOW, "") if peek is not None else (L.NO_SLIDE, "")
            tip = what
        else:
            line = peek.caption.split(": ", 1)[-1].capitalize()
            what = peek.title or line
            line = "" if what == line else line
            tip = f"Next: {what}"
            if peek.thumbnail_path and Path(peek.thumbnail_path).is_file():
                pix = QPixmap(peek.thumbnail_path)
        self._what = what
        self.caption.setText(line)
        self.caption.setVisible(bool(line))
        self.mark.setVisible(bool(cue))
        self.image.setVisible(not pix.isNull())
        if not pix.isNull():
            ratio = self.devicePixelRatioF()
            pix = pix.scaled(self._picture * ratio, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
            pix.setDevicePixelRatio(ratio)
            self.image.setPixmap(rounded(pix, 8))
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.image.setAccessibleDescription(" — ".join(part for part in (line, what) if part))
        self.setEnabled(bool(cue) or bool(peek is not None and peek.slide))
        self._elide()

    def _elide(self) -> None:
        room = max(40, self.lbl_what.width())
        self.lbl_what.setText(self.lbl_what.fontMetrics().elidedText(self._what, Qt.TextElideMode.ElideRight, room))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._elide()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(320, self.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(160, self.height())
