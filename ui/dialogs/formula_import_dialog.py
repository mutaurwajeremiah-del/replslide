"""Formula from Image (P3-27): pick a picture (file, Image mode, clipboard or slide picture),
drag a box around the formula, Recognise, review candidates, correct and insert into Notes.
Falls back to the Equation Editor while no recogniser is installed (licence gate)."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget

from domain.formula_image import FormulaImage
from domain.math_ink import latex_problems
from ui import chrome
from ui.dialogs.help_dialogs import field
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.formula_parts import MatchList, place_pills, say_how_sure
from ui.widgets.info_line import InfoLine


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
        self.setMinimumSize(320, 140)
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


class FormulaImportDialog(DialogShell):
    def __init__(self, service, parent: Optional[QWidget] = None, *,
                 sources: Optional[dict] = None, open_equation_editor: Optional[Callable[[str], None]] = None) -> None:
        super().__init__("Formula from a picture", parent=parent)
        self.resize(560, 438)
        self._service = service
        self._open_editor = open_equation_editor
        self.recognition = None
        self._available, message = service.status()
        self.banner = InfoLine("", "", "alert-triangle", self)
        self.lbl_status = self.banner.label
        self.banner.hide()
        self.body.addWidget(self.banner)
        if not self._available:
            self._say("Reading formulas from pictures isn't installed yet. You can still type the formula below.", "warning")
            self.banner.setToolTip(message)

        card = QFrame(self)
        card.setObjectName("cardSurface")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 12, 12, 12)
        cl.setSpacing(8)
        self.empty = QWidget(card)
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(6)
        el.addStretch(1)
        tile = QToolButton(self.empty)
        tile.setObjectName("stateTile")
        tile.setProperty("tone", "quiet")
        tile.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tile.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        chrome.bind_icon(tile, "image", role="muted", size=18)
        el.addWidget(tile, 0, Qt.AlignmentFlag.AlignHCenter)
        for words, name in (("No picture yet", "rowTitle"), ("Open a picture or paste a screenshot", "softText")):
            lbl = QLabel(words, self.empty)
            lbl.setObjectName(name)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            el.addWidget(lbl)
        el.addStretch(1)
        cl.addWidget(self.empty)
        self.crop = CropView(card)
        self.crop.setToolTip("Drag a box around the formula")
        self.crop.selection_changed.connect(self._preview)
        self.crop.hide()
        cl.addWidget(self.crop, 1)
        self.lbl_clean = QLabel(card)
        self.lbl_clean.setMinimumHeight(48)
        self.lbl_clean.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_clean.setWordWrap(True)
        self.lbl_clean.setAccessibleName("What will be read")
        self.lbl_clean.setToolTip("What will be read")
        self.lbl_clean.hide()
        cl.addWidget(self.lbl_clean)
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addStretch(1)
        self.source_buttons = {}
        others = QMenu(self)
        for key, (label, fn) in (sources or {}).items():
            get = lambda _c=False, f=fn: self._load(f())  # noqa: E731
            if key in ("file", "paste"):
                b = QPushButton(label, card)
                b.setObjectName("" if key == "file" else "ghostButton")
                b.setAutoDefault(False)
                b.clicked.connect(get)
                row.addWidget(b)
            else:
                b = others.addAction(label, get)
            self.source_buttons[key] = b
        self.btn_others = chrome.tool_button(card, icon="more", tip="Other pictures")
        self.btn_others.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_others.setMenu(others)
        self.btn_others.setVisible(bool(others.actions()))
        row.addWidget(self.btn_others)
        self.btn_recognise = QPushButton("Read the formula", card)
        self.btn_recognise.setAutoDefault(False)
        self.btn_recognise.setEnabled(False)
        self.btn_recognise.setVisible(self._available)
        self.btn_recognise.clicked.connect(self.recognise)
        row.addWidget(self.btn_recognise)
        row.addStretch(1)
        cl.addLayout(row)
        self.body.addWidget(card, 1)

        self.matches = QWidget(self)
        ml = QVBoxLayout(self.matches)
        ml.setContentsMargins(0, 0, 0, 0)
        self.candidates = MatchList(self.matches)
        self.candidates.currentItemChanged.connect(self._pick)
        ml.addLayout(field("Best matches", self.candidates, self.matches))
        self.matches.hide()
        self.body.addWidget(self.matches)
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("Type or paste LaTeX")
        self.edit.textChanged.connect(self._validate)
        latex = QWidget(self)
        lr = QHBoxLayout(latex)
        lr.setContentsMargins(0, 0, 0, 0)
        lr.setSpacing(8)
        lr.addWidget(self.edit, 1)
        self.chip_conf = QLabel("", latex)
        self.chip_conf.setVisible(False)
        lr.addWidget(self.chip_conf)
        self.body.addLayout(field("LaTeX", latex, self))
        self.lbl_problems = InfoLine("", "warning", parent=self)
        self.lbl_problems.hide()
        self.body.addWidget(self.lbl_problems)
        self.place = QWidget(self)
        pl = QHBoxLayout(self.place)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(8)
        self.rad_inline, self.rad_display = place_pills(self.place, pl)
        self.place.hide()  # once there is something to place
        self.body.addWidget(self.place)

        self.btn_editor = self.add_button("Use the Equation editor", "ghostButton")
        self.btn_editor.setVisible(open_equation_editor is not None)
        self.btn_editor.clicked.connect(self._fallback)
        self.buttons.addStretch(1)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_insert = self.add_button("Insert", "primaryButton")
        self.btn_insert.clicked.connect(self.accept)
        self.btn_insert.setEnabled(False)

    def _say(self, text: str, tone: str = "") -> None:
        self.banner.say(text, tone)
        self.banner.setVisible(bool(text))

    def _problem(self, text: str) -> None:
        self.lbl_problems.setText(text)
        self.lbl_problems.setVisible(bool(text))

    # -- loading and preview
    def _load(self, img: Optional[QImage]) -> bool:
        if img is None or img.isNull():
            self._problem("No picture was found there.")
            return False
        if img.width() * img.height() > 12_000_000:
            img = img.scaled(4000, 3000, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        # A new picture: candidates from the old one must not be recorded as its provenance.
        self.recognition = None
        self.candidates.clear()
        self.matches.hide()
        self._validate(self.edit.text())
        self.empty.hide()
        self.crop.show()
        self.lbl_clean.setVisible(self._available)
        self.resize(self.width(), max(self.height(), 560))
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
        self.candidates.show_matches(res.candidates if res is not None else ())
        self.matches.setVisible(self.candidates.count() > 0)
        if res is None:
            return None
        if res.error:
            self._say(res.error, "warning")
        else:
            self._say("" if res.candidates else "That couldn't be read. Draw a closer box round the formula, or type it below.")
        return res

    def _pick(self, item, _prev=None) -> None:
        match = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if match is not None:
            self.edit.setText(match.latex)
        say_how_sure(self.chip_conf, match)

    def _validate(self, text: str) -> None:
        problems = latex_problems(text)
        self._problem(" ".join(problems))
        self.place.setVisible(bool(text.strip()))
        self.btn_insert.setEnabled(bool(text.strip()) and not problems)

    def wrapped(self) -> str:
        tex = self.edit.text().strip()
        return "" if not tex else (f"$${tex}$$" if self.rad_display.isChecked() else f"${tex}$")

    def _fallback(self) -> None:
        if self._open_editor is not None:
            self.reject()
            self._open_editor("$$" if self.rad_display.isChecked() else "$")
