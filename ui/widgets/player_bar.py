"""A play button, the time now, a line to drag, and the whole length (v2.9.1)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget

from ui import chrome


class PlayerBar(QWidget):
    """Playing moves the line by ``step`` every ``step_ms``. At the end it stops; Play then starts again."""

    def __init__(self, parent: Optional[QWidget] = None, *, step: int = 1, step_ms: int = 500, times_together: bool = False) -> None:
        super().__init__(parent)
        self._step = step
        self.step_ms = step_ms
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.btn_play = chrome.tool_button(self, icon="play", tip="Play")
        self.btn_play.setObjectName("playButton")
        self.btn_play.setAccessibleName("Play")
        self.btn_play.clicked.connect(lambda: self.set_playing(not self.playing))
        self.lbl_time = QLabel("", self)
        self.lbl_total = QLabel("", self)
        for lbl in (self.lbl_time, self.lbl_total):
            lbl.setObjectName("softText")
        self.slider = QSlider(Qt.Orientation.Horizontal, self)
        self.slider.setAccessibleName("Time")
        for w in ((self.btn_play, self.slider, self.lbl_time, self.lbl_total) if times_together
                  else (self.btn_play, self.lbl_time, self.slider, self.lbl_total)):
            row.addWidget(w, 1 if w is self.slider else 0)
        self.lbl_total.setVisible(not times_together)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._advance)
        self.slider.sliderPressed.connect(lambda: self.set_playing(False))

    @property
    def playing(self) -> bool:
        return self._timer.isActive()

    def set_playing(self, on: bool) -> None:
        if on and self.slider.maximum() > 0:
            if self.slider.value() >= self.slider.maximum():
                self.slider.setValue(0)
            self._timer.start(self.step_ms)
        else:
            self._timer.stop()
        name = "Pause" if self.playing else "Play"
        self.btn_play.setAccessibleName(name)
        self.btn_play.setToolTip(name)
        chrome.bind_icon(self.btn_play, name.lower())

    def _advance(self) -> None:
        self.slider.setValue(self.slider.value() + self._step)
        if self.slider.value() >= self.slider.maximum():
            self.set_playing(False)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.set_playing(False)
        super().hideEvent(event)
