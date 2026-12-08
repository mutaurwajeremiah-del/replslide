"""Formula from Image (P3-27): pick a picture (file, Image mode, clipboard or slide picture),
drag a box around the formula, Recognise, review candidates, correct and insert into Notes.
Falls back to the Equation Editor while no recogniser is installed (licence gate)."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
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

from domain.formula_image import FormulaImage
from domain.math_ink import latex_problems
from ui import chrome

_BAND_CHIP = {"high": "chipSuccess", "medium": "chipWarning", "low": "chipError"}


def to_formula_image(img: QImage) -> FormulaImage:
    g = img.convertToFormat(QImage.Format.Format_Grayscale8)
    w, h, bpl = g.width(), g.height(), g.bytesPerLine()
    raw = bytes(g.constBits())[: bpl * h]
    return FormulaImage(w, h, b"".join(raw[y * bpl:y * bpl + w] for y in range(h)))


def from_formula_image(f: FormulaImage) -> QImage:
    img = QImage(f.gray, f.width, f.height, f.width, QImage.Format.Format_Grayscale8)
    return img.copy()


class CropView(QWidget):
    """Shows the picture scaled to fit; drag to select the formula (image coordinates kept)."""

    selection_changed = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 240)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName("Picture. Drag a box around the formula.")
        self.image = QImage()
        self.sel = QRect()  # in image pixels
        self._drag: Optional[QPoint] = None

    def set_image(self, img: QImage) -> None:
        self.image = img
        self.sel = QRect(0, 0, img.width(), img.height()) if not img.isNull() else QRect()
        self.update()
        self.selection_changed.emit()

    def _geom(self):
        if self.image.isNull():
            return 1.0, 0, 0
        k = min(self.width() / self.image.width(), self.height() / self.image.height())
        if k <= 0:  # the view has no size yet (hidden or collapsed)
            return 1.0, 0, 0
        return k, (self.width() - self.image.width() * k) / 2, (self.height() - self.image.height() * k) / 2

    def to_image(self, p: QPoint) -> QPoint:
        k, ox, oy = self._geom()
        return QPoint(int((p.x() - ox) / k), int((p.y() - oy) / k))

    def set_selection(self, r: QRect) -> None:
        self.sel = r.normalized().intersected(QRect(0, 0, self.image.width(), self.image.height()))
        self.update()
        self.selection_changed.emit()

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if not self.image.isNull() and e.button() == Qt.MouseButton.LeftButton:
            self._drag = self.to_image(e.position().toPoint())

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._drag is not None:
            self.sel = QRect(self._drag, self.to_image(e.position().toPoint())).normalized()
            self.update()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if self._drag is not None:
            self.set_selection(QRect(self._drag, self.to_image(e.position().toPoint())))
            self._drag = None

    def selected_image(self) -> QImage:
        if self.image.isNull() or self.sel.isEmpty():
            return QImage()
        return self.image.copy(self.sel)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        if self.image.isNull():
            p.setPen(self.palette().color(self.palette().ColorRole.PlaceholderText))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Open a picture of a formula")
            p.end()
            return
        k, ox, oy = self._geom()
        p.translate(ox, oy)
        p.scale(k, k)
        p.drawImage(0, 0, self.image)
        if not self.sel.isEmpty():
            accent = QColor(chrome.current_colors().get("accent") or self.palette().color(self.palette().ColorRole.Highlight))
            pen = QPen(accent, 2 / k)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self.sel)
        p.end()


class FormulaImportDialog(QDialog):
    def __init__(self, service, parent: Optional[QWidget] = None, *,
                 sources: Optional[dict] = None, open_equation_editor: Optional[Callable[[str], None]] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Formula from Image")
        self.resize(760, 640)
        self._service = service
        self._open_editor = open_equation_editor
        sources = sources or {}
        lay = QVBoxLayout(self)

        available, message = service.status()
        self.banner = QFrame(self)
        self.banner.setObjectName("bannerInfo" if available else "bannerWarning")
        bl = QHBoxLayout(self.banner)
        self.lbl_status = QLabel(message, self.banner)
        self.lbl_status.setWordWrap(True)
        bl.addWidget(self.lbl_status, 1)
        self.btn_editor = QPushButton("Open Equation Editor", self.banner)
        self.btn_editor.setVisible(open_equation_editor is not None)
        self.btn_editor.clicked.connect(self._fallback)
        bl.addWidget(self.btn_editor)
        lay.addWidget(self.banner)

        src_row = QHBoxLayout()
        self.source_buttons = {}
        for key, (label, fn) in sources.items():
            b = QPushButton(label, self)
            b.clicked.connect(lambda _c=False, f=fn: self._load(f()))
            self.source_buttons[key] = b
            src_row.addWidget(b)
        src_row.addStretch(1)
        lay.addLayout(src_row)

        self.crop = CropView(self)
        self.crop.selection_changed.connect(self._preview)
        lay.addWidget(self.crop, 1)
        prev_row = QHBoxLayout()
        self.lbl_clean = QLabel(self)
        self.lbl_clean.setMinimumHeight(48)
        self.lbl_clean.setAccessibleName("Cleaned formula sent to the recogniser")
        prev_row.addWidget(QLabel("Cleaned:", self))
        prev_row.addWidget(self.lbl_clean, 1)
        self.btn_recognise = QPushButton("Recognise", self)
        self.btn_recognise.setObjectName("primaryButton")
        self.btn_recognise.setEnabled(False)
        self.btn_recognise.clicked.connect(self.recognise)
        prev_row.addWidget(self.btn_recognise)
        lay.addLayout(prev_row)

        self.candidates = QListWidget(self)
        self.candidates.setMaximumHeight(110)
        self.candidates.currentItemChanged.connect(self._pick)
        lay.addWidget(self.candidates)
        row = QHBoxLayout()
        row.addWidget(QLabel("LaTeX:", self))
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("Recognised LaTeX appears here; you can edit it or type it")
        self.edit.textChanged.connect(self._validate)
        row.addWidget(self.edit, 1)
        self.chip_conf = QLabel("", self)
        self.chip_conf.setVisible(False)
        row.addWidget(self.chip_conf)
        lay.addLayout(row)
        self.lbl_problems = QLabel("", self)
        self.lbl_problems.setObjectName("captionLabel")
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
        self.recognition = None

    # -- loading and preview
    def _load(self, img: Optional[QImage]) -> bool:
        if img is None or img.isNull():
            self.lbl_problems.setText("No picture there.")
            return False
        if img.width() * img.height() > 12_000_000:
            img = img.scaled(4000, 3000, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        # A new picture: candidates from the old one must not be recorded as its provenance.
        self.recognition = None
        self.candidates.clear()
        self.crop.set_image(img)
        return True

    def set_image(self, img: QImage) -> bool:
        return self._load(img)

    def cleaned(self):
        q = self.crop.selected_image()
        if q.isNull():
            return None, "Open a picture first."
        try:
            return self._service.prepare(to_formula_image(q)), ""
        except ValueError as exc:
            return None, str(exc)

    def _preview(self) -> None:
        clean, why = self.cleaned()
        if clean is None:
            self.lbl_clean.setPixmap(QPixmap())
            self.lbl_clean.setText(why)
            self.btn_recognise.setEnabled(False)
            return
        pm = QPixmap.fromImage(from_formula_image(clean))
        self.lbl_clean.setPixmap(pm.scaledToHeight(min(48, pm.height()), Qt.TransformationMode.SmoothTransformation))
        self.btn_recognise.setEnabled(self._available)

    def recognise(self):
        q = self.crop.selected_image()
        res = self._service.recognise(to_formula_image(q)) if not q.isNull() else None
        self.recognition = res
        self.candidates.clear()
        if res is None:
            return None
        if res.error:
            self.lbl_status.setText(res.error)
            self.banner.setObjectName("bannerWarning")
        else:
            n = len(res.candidates)
            self.lbl_status.setText(
                f"{n} candidate{'s' if n != 1 else ''} found. Pick one, then check it before inserting."
                if n else "No candidates. Try a tighter selection, or use the Equation Editor."
            )
            self.banner.setObjectName("bannerInfo")
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        for c in res.candidates:
            it = QListWidgetItem(f"{c.latex}    ·  {round(c.confidence * 100)}% {c.band}")
            it.setData(Qt.ItemDataRole.UserRole, c)
            self.candidates.addItem(it)
        if res.candidates:
            self.candidates.setCurrentRow(0)
        return res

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

    def wrapped(self) -> str:
        tex = self.edit.text().strip()
        return "" if not tex else (f"$${tex}$$" if self.rad_display.isChecked() else f"${tex}$")

    def _fallback(self) -> None:
        if self._open_editor is not None:
            self.reject()
            self._open_editor("$$" if self.rad_display.isChecked() else "$")
