"""Math Ink review dialog (P2-9): write → Recognise → review candidates → correct → Insert.

The pipeline lives in application/math_ink_service.py. When no recogniser is available
(the shipping default until a model licence is cleared) the dialog says so and offers the
structured Equation Editor (P2-21) instead.
"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget

from domain.math_ink import Ink, RecognitionResult, latex_problems
from ui import chrome
from ui.dialogs.help_dialogs import field
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.formula_parts import MatchList, place_pills, say_how_sure
from ui.widgets.info_line import InfoLine


class InkCanvas(QWidget):
    """Freehand ink box. Mouse and pen (tablet events arrive as mouse events)."""

    changed = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 130)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("inkBox")
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName("Ink box. Write a formula with the mouse or pen.")
        self._strokes: list[list[tuple[float, float]]] = []
        self._live: Optional[list[tuple[float, float]]] = None

    # -- data
    def ink(self) -> Ink:
        return Ink.from_points(self._strokes)

    def set_strokes(self, strokes) -> None:
        self._strokes = [list(s) for s in strokes if s]
        self.update()
        self.changed.emit()

    def add_stroke(self, points) -> None:
        if points:
            self._strokes.append([(float(x), float(y)) for x, y in points])
            self.update()
            self.changed.emit()

    def undo_stroke(self) -> bool:
        if not self._strokes:
            return False
        self._strokes.pop()
        self.update()
        self.changed.emit()
        return True

    def clear(self) -> None:
        self.set_strokes([])

    @property
    def stroke_count(self) -> int:
        return len(self._strokes)

    # -- input
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            p = event.position()
            self._live = [(p.x(), p.y())]
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._live is not None:
            p = event.position()
            self._live.append((p.x(), p.y()))
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._live is not None and event.button() == Qt.MouseButton.LeftButton:
            live, self._live = self._live, None
            self.add_stroke(live)

    # -- paint
    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self._strokes and self._live is None:
            p = QPainter(self)
            p.setPen(self.palette().color(self.palette().ColorRole.PlaceholderText))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Write the formula here")
            p.end()
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self.palette().color(self.palette().ColorRole.Text), 3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        for pts in self._strokes + ([self._live] if self._live else []):
            path = QPainterPath(QPointF(*pts[0]))
            for pt in pts[1:]:
                path.lineTo(QPointF(*pt))
            if len(pts) == 1:
                path.lineTo(QPointF(pts[0][0] + 0.5, pts[0][1]))
            p.drawPath(path)
        p.end()


class MathInkDialog(DialogShell):
    def __init__(
        self,
        service,
        parent: Optional[QWidget] = None,
        *,
        whiteboard_ink: Optional[Callable[[], Ink]] = None,
        open_equation_editor: Optional[Callable[[str], None]] = None,
        stage5_pipeline=None,
        keep_original: bool = False,
    ) -> None:
        super().__init__("Math Ink", "Write a formula by hand and turn it into text.", parent=parent)
        self.resize(608, 488)
        self._service = service
        self._whiteboard_ink = whiteboard_ink
        self._open_editor = open_equation_editor
        self._stage5 = stage5_pipeline
        self._raw_ink_backup: Optional[Ink] = None
        self.recognition: Optional[RecognitionResult] = None

        self._available, message = service.status()
        self.banner = InfoLine("", "", "alert-triangle", self)
        self.lbl_status = self.banner.label
        self.body.addWidget(self.banner)
        self.banner.hide()

        self.canvas = InkCanvas(self)
        self.body.addWidget(self.canvas, 1)

        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.btn_undo = QPushButton("Undo", self)
        self.btn_undo.setToolTip("Take back the last stroke")
        self.btn_undo.clicked.connect(self.canvas.undo_stroke)
        self.btn_clear = QPushButton("Clear", self)
        self.btn_clear.clicked.connect(self.canvas.clear)
        self.btn_board = QPushButton("Use whiteboard writing", self)
        self.btn_board.setToolTip("Copy the pen strokes from the whiteboard into this box")
        self.btn_board.setVisible(whiteboard_ink is not None)
        self.btn_board.clicked.connect(self.use_whiteboard_ink)
        for b in (self.btn_undo, self.btn_clear, self.btn_board):
            b.setObjectName("ghostButton")
            tools.addWidget(b)
        menu = QMenu(self)
        self.act_tidy = menu.addAction("Tidy my strokes", self.clean_strokes)
        self.btn_revert_strokes = menu.addAction("Back to my own strokes", self.revert_raw_strokes)
        self.btn_revert_strokes.setEnabled(False)
        self.chk_keep_original = menu.addAction("Always read my own strokes")
        self.chk_keep_original.setCheckable(True)
        self.chk_keep_original.setChecked(bool(keep_original))
        self.btn_strokes = chrome.tool_button(self, icon="more", tip="Tidy the strokes")
        self.btn_strokes.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_strokes.setMenu(menu)
        self.btn_strokes.setVisible(self._stage5 is not None)
        tools.addWidget(self.btn_strokes)
        tools.addStretch(1)
        self.btn_recognise = QPushButton("Read my writing", self)
        self.btn_recognise.setEnabled(False)
        self.btn_recognise.setVisible(self._available)
        self.btn_recognise.clicked.connect(self.recognise)
        tools.addWidget(self.btn_recognise)
        self.btn_editor = QPushButton("Use the Equation editor", self)
        self.btn_editor.setVisible(self._open_editor is not None and not self._available)
        self.btn_editor.clicked.connect(self._fallback)
        tools.addWidget(self.btn_editor)
        for b in (self.btn_undo, self.btn_clear, self.btn_board, self.btn_recognise, self.btn_editor):
            b.setAutoDefault(False)
        self.body.addLayout(tools)

        self.matches = QWidget(self)
        ml = QVBoxLayout(self.matches)
        ml.setContentsMargins(0, 0, 0, 0)
        self.candidates = MatchList(self.matches)
        self.candidates.currentItemChanged.connect(self._pick)
        ml.addLayout(field("Best matches", self.candidates, self.matches))
        self.matches.hide()
        self.body.addWidget(self.matches)

        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("What was read appears here. You can also type it.")
        self.edit.textChanged.connect(self._validate)
        latex = QWidget(self)
        row = QHBoxLayout(latex)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self.edit, 1)
        self.chip_conf = QLabel("", latex)
        self.chip_conf.setVisible(False)
        row.addWidget(self.chip_conf)
        self.body.addLayout(field("LaTeX", latex, self))
        self.lbl_problems = InfoLine("", "warning", parent=self)
        self.lbl_problems.hide()
        self.body.addWidget(self.lbl_problems)

        self.rad_inline, self.rad_display = place_pills(self, self.buttons)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_insert = self.add_button("Insert", "primaryButton")
        self.btn_insert.clicked.connect(self.accept)
        self.btn_insert.setEnabled(False)

        if not self._available:
            self._say("Reading handwriting isn't installed yet. You can still type the formula below.", "warning")
            self.banner.setToolTip(message)  # why, for whoever wants to know
        self.canvas.changed.connect(self._ink_changed)
        self._ink_changed()

    def _say(self, text: str, tone: str = "") -> None:
        self.banner.say(text, tone)
        self.banner.setVisible(bool(text))

    # -- actions
    def use_whiteboard_ink(self) -> int:
        if self._whiteboard_ink is None:
            return 0
        ink = self._whiteboard_ink()
        box = ink.bbox()
        if box is None:
            self._say("The whiteboard has no pen strokes.")
            return 0
        # fit the board ink into the canvas with a margin
        x0, y0, x1, y1 = box
        m = 16.0
        w = max(self.canvas.width(), self.canvas.minimumWidth()) - 2 * m
        h = max(self.canvas.height(), self.canvas.minimumHeight()) - 2 * m
        k = min(w / ((x1 - x0) or 1.0), h / ((y1 - y0) or 1.0))
        self.canvas.set_strokes([[(m + (x - x0) * k, m + (y - y0) * k) for x, y in s.points] for s in ink.strokes])
        return self.canvas.stroke_count

    def clean_strokes(self) -> None:
        if self._stage5 is None or self.canvas.stroke_count == 0:
            return
        raw = self._raw_ink_backup or self.canvas.ink()
        self._raw_ink_backup = raw
        res = self._stage5.process(raw, keep_original=self.chk_keep_original.isChecked(), measure_memory=False)
        if res.geometry.applied:
            self.canvas.set_strokes([[tuple(p) for p in s.points] for s in res.geometry.corrected_ink.strokes])
            self.btn_revert_strokes.setEnabled(True)
            self._say(res.geometry.reason)
        else:
            self._say(res.geometry.reason)

    def revert_raw_strokes(self) -> None:
        if self._raw_ink_backup is None:
            return
        self.canvas.set_strokes([[tuple(p) for p in s.points] for s in self._raw_ink_backup.strokes])
        self.btn_revert_strokes.setEnabled(False)
        self._say("Your own strokes are back.")

    def recognise(self) -> RecognitionResult:
        ink = self.canvas.ink()
        self._raw_ink_backup = ink
        res = self._service.recognise(ink)
        self.recognition = res
        self.candidates.show_matches(res.candidates)
        self.matches.setVisible(bool(res.candidates))
        if res.error:
            self._say(res.error, "warning")
        else:
            self._say("" if res.candidates else "That couldn't be read. Write a little larger and clearer, or type it below.")
        return res

    def latex(self) -> str:
        return self.edit.text().strip()

    def wrapped(self) -> str:
        tex = self.latex()
        if not tex:
            return ""
        return f"$${tex}$$" if self.rad_display.isChecked() else f"${tex}$"

    # -- internals
    def _fallback(self) -> None:
        if self._open_editor is not None:
            self.reject()
            self._open_editor("$$" if self.rad_display.isChecked() else "$")

    def _ink_changed(self) -> None:
        has_ink = self.canvas.stroke_count > 0
        self.btn_recognise.setEnabled(self._available and has_ink)
        self.btn_undo.setEnabled(has_ink)
        self.btn_clear.setEnabled(has_ink)
        if not has_ink and self.recognition is not None:
            # Cleared: the old candidates no longer describe any ink, so don't record them.
            self.recognition = None
            self.candidates.clear()
            self.matches.hide()

    def _pick(self, item, _prev=None) -> None:
        match = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if match is not None:
            self.edit.setText(match.latex)
        say_how_sure(self.chip_conf, match)

    def _validate(self, text: str) -> None:
        problems = latex_problems(text)
        self.lbl_problems.setText(" ".join(problems))
        self.lbl_problems.setVisible(bool(problems))
        self.btn_insert.setEnabled(bool(text.strip()) and not problems)
