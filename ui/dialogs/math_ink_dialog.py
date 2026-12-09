"""Math Ink review dialog (P2-9): write → Recognise → review candidates → correct → Insert.

The pipeline lives in application/math_ink_service.py. When no recogniser is available
(the shipping default until a model licence is cleared) the dialog says so and offers the
structured Equation Editor (P2-21) instead.
"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from domain.math_ink import Ink, RecognitionResult, latex_problems

_BAND_CHIP = {"high": "chipSuccess", "medium": "chipWarning", "low": "chipError"}


class InkCanvas(QWidget):
    """Freehand ink box. Mouse and pen (tablet events arrive as mouse events)."""

    changed = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 180)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("cardSurface")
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


class MathInkDialog(QDialog):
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
        super().__init__(parent)
        self.setWindowTitle("Math Ink: Handwriting to LaTeX")
        self.resize(680, 560)
        self._service = service
        self._whiteboard_ink = whiteboard_ink
        self._open_editor = open_equation_editor
        self._stage5 = stage5_pipeline
        self._raw_ink_backup: Optional[Ink] = None
        self.recognition: Optional[RecognitionResult] = None
        lay = QVBoxLayout(self)

        available, message = service.status()
        self.banner = QFrame(self)
        self.banner.setObjectName("bannerInfo" if available else "bannerWarning")
        bl = QHBoxLayout(self.banner)
        self.lbl_status = QLabel(message, self.banner)
        self.lbl_status.setWordWrap(True)
        bl.addWidget(self.lbl_status, 1)
        self.btn_editor = QPushButton("Open Equation Editor", self.banner)
        self.btn_editor.setVisible(self._open_editor is not None)
        self.btn_editor.clicked.connect(self._fallback)
        bl.addWidget(self.btn_editor)
        lay.addWidget(self.banner)

        self.canvas = InkCanvas(self)
        lay.addWidget(self.canvas, 1)

        tools = QHBoxLayout()
        self.btn_recognise = QPushButton("Recognise", self)
        self.btn_recognise.setObjectName("primaryButton")
        self.btn_recognise.setEnabled(False)
        self.btn_recognise.clicked.connect(self.recognise)
        self.btn_undo = QPushButton("Undo Stroke", self)
        self.btn_undo.clicked.connect(self.canvas.undo_stroke)
        self.btn_clear = QPushButton("Clear", self)
        self.btn_clear.clicked.connect(self.canvas.clear)
        self.btn_board = QPushButton("Use Whiteboard Ink", self)
        self.btn_board.setToolTip("Copy the pen strokes from the whiteboard into the ink box")
        self.btn_board.setVisible(whiteboard_ink is not None)
        self.btn_board.clicked.connect(self.use_whiteboard_ink)
        for b in (self.btn_recognise, self.btn_undo, self.btn_clear, self.btn_board):
            tools.addWidget(b)
        self.chk_keep_original = QCheckBox("Keep original strokes", self)
        self.chk_keep_original.setChecked(bool(keep_original))
        self.btn_clean_strokes = QPushButton("Clean Strokes", self)
        self.btn_clean_strokes.setVisible(self._stage5 is not None)
        self.btn_clean_strokes.clicked.connect(self.clean_strokes)
        self.btn_revert_strokes = QPushButton("Revert Raw", self)
        self.btn_revert_strokes.setVisible(self._stage5 is not None)
        self.btn_revert_strokes.setEnabled(False)
        self.btn_revert_strokes.clicked.connect(self.revert_raw_strokes)
        if self._stage5 is not None:
            tools.addWidget(self.chk_keep_original)
            tools.addWidget(self.btn_clean_strokes)
            tools.addWidget(self.btn_revert_strokes)
        else:
            self.chk_keep_original.setVisible(False)
        tools.addStretch(1)
        lay.addLayout(tools)

        cap = QLabel("Candidates (best first). Pick one, then correct it below if needed.", self)
        cap.setObjectName("captionLabel")
        lay.addWidget(cap)
        self.candidates = QListWidget(self)
        self.candidates.setMaximumHeight(130)
        self.candidates.currentItemChanged.connect(self._pick)
        lay.addWidget(self.candidates)

        row = QHBoxLayout()
        row.addWidget(QLabel("LaTeX:", self))
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("Recognised LaTeX appears here; you can edit it")
        self.edit.textChanged.connect(self._validate)
        row.addWidget(self.edit, 1)
        self.chip_conf = QLabel("", self)
        self.chip_conf.setVisible(False)
        row.addWidget(self.chip_conf)
        lay.addLayout(row)
        self.lbl_problems = QLabel("", self)
        self.lbl_problems.setObjectName("captionLabel")
        self.lbl_problems.setWordWrap(True)
        lay.addWidget(self.lbl_problems)

        mode = QHBoxLayout()
        self.rad_inline = QRadioButton("Inline  $…$", self)
        self.rad_display = QRadioButton("On its own line  $$…$$", self)
        self.rad_inline.setChecked(True)
        mode.addWidget(self.rad_inline)
        mode.addWidget(self.rad_display)
        mode.addStretch(1)
        lay.addLayout(mode)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        self.btn_insert = btns.button(QDialogButtonBox.StandardButton.Ok)
        self.btn_insert.setText("Insert")
        self.btn_insert.setEnabled(False)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        self._available = available
        self.canvas.changed.connect(self._ink_changed)
        self._ink_changed()

    # -- actions
    def use_whiteboard_ink(self) -> int:
        if self._whiteboard_ink is None:
            return 0
        ink = self._whiteboard_ink()
        box = ink.bbox()
        if box is None:
            self.lbl_status.setText("The whiteboard has no pen strokes.")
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
            self.lbl_status.setText(f"{res.geometry.reason} (max dev {res.geometry.max_deviation:.3f})")
        else:
            self.lbl_status.setText(res.geometry.reason)

    def revert_raw_strokes(self) -> None:
        if self._raw_ink_backup is None:
            return
        self.canvas.set_strokes([[tuple(p) for p in s.points] for s in self._raw_ink_backup.strokes])
        self.btn_revert_strokes.setEnabled(False)
        self.lbl_status.setText("Restored raw handwriting strokes.")

    def recognise(self) -> RecognitionResult:
        ink = self.canvas.ink()
        self._raw_ink_backup = ink
        res = self._service.recognise(ink)
        self.recognition = res
        self.candidates.clear()
        if res.error:
            self.lbl_status.setText(res.error)
            self.banner.setObjectName("bannerWarning")
        else:
            n = len(res.candidates)
            self.lbl_status.setText(
                f"{n} candidate{'s' if n != 1 else ''} found. Pick one, then check it before inserting."
                if n else "No candidates. Try writing more clearly, or use the Equation Editor."
            )
            self.banner.setObjectName("bannerInfo")
        for c in res.candidates:
            item = QListWidgetItem(f"{c.latex}    ·  {round(c.confidence * 100)}% {c.band}")
            item.setData(Qt.ItemDataRole.UserRole, c)
            item.setToolTip(f"Confidence {c.confidence:.2f} ({c.band})")
            self.candidates.addItem(item)
        if res.candidates:
            self.candidates.setCurrentRow(0)
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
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

    def _pick(self, item, _prev=None) -> None:
        if item is None:
            self.chip_conf.setVisible(False)
            return
        c = item.data(Qt.ItemDataRole.UserRole)
        self.edit.setText(c.latex)
        self.chip_conf.setText(f"{round(c.confidence * 100)}% {c.band}")
        self.chip_conf.setObjectName(_BAND_CHIP[c.band])
        self.chip_conf.style().unpolish(self.chip_conf)
        self.chip_conf.style().polish(self.chip_conf)
        self.chip_conf.setVisible(True)

    def _validate(self, text: str) -> None:
        problems = latex_problems(text)
        self.lbl_problems.setText(" ".join(problems))
        self.btn_insert.setEnabled(bool(text.strip()) and not problems)
