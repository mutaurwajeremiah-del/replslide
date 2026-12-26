"""Equation history & provenance UI (P4-32).

``provenance_from(dialog)`` reads what a dialog knows (source, candidates, picked one, ink or
cropped picture); ``MainWindowEquationHistory.insert()`` saves the record and puts the
equation in Notes followed by its invisible link ``<!-- eq:ID -->``. The history dialog lists
every equation with its source, candidates, edit trail and final LaTeX.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from domain.equation import readable
from domain.equation_history import EquationRecord, link_marker, marker_position
from ui.dialogs.help_dialogs import field
from ui.widgets.card_list import CardList
from ui.widgets.card_rows import CardRow
from ui.widgets.controls import SearchField
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.formula_parts import FormulaView


def _png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba.data())


def provenance_from(dlg) -> dict:
    """What to record for an accepted dialog (duck-typed over the three equation dialogs)."""
    kind = type(dlg).__name__
    info: dict = {"display": bool(getattr(dlg, "rad_display", None) and dlg.rad_display.isChecked())}
    res = getattr(dlg, "recognition", None)
    if res is not None and getattr(res, "candidates", None):
        info["candidates"] = [(c.latex, c.confidence) for c in res.candidates]
        info["recogniser"] = getattr(res, "recogniser", "")
        item = dlg.candidates.currentItem() if hasattr(dlg, "candidates") else None
        if item is not None:
            info["picked"] = item.data(Qt.ItemDataRole.UserRole).latex
    if kind == "EquationDialog":
        info["source"] = "editor"
    elif kind == "MathInkDialog":
        info["source"] = "ink" if dlg.canvas.stroke_count else "typed"
        info["ink"] = [list(s) for s in dlg.canvas._strokes] or None
    elif kind == "FormulaImportDialog":
        crop = dlg.crop.selected_image()
        info["source"] = "image" if not crop.isNull() else "typed"
        if not crop.isNull():
            if crop.width() > 1600:
                crop = crop.scaledToWidth(1600, Qt.TransformationMode.SmoothTransformation)
            info["png"] = _png_bytes(crop)
    else:
        info["source"] = "typed"
    return info


def ink_pixmap(strokes, size: int = 220) -> QPixmap:
    pm = QPixmap(size * 2, size)
    pm.fill(Qt.GlobalColor.transparent)
    pts = [p for s in strokes for p in s]
    if not pts:
        return pm
    x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
    w = max(1.0, max(p[0] for p in pts) - x0)
    h = max(1.0, max(p[1] for p in pts) - y0)
    k = min((pm.width() - 16) / w, (pm.height() - 16) / h)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QGuiApplication.palette().text().color(), 2.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    for s in strokes:
        if not s:
            continue
        path = QPainterPath(QPointF(8 + (s[0][0] - x0) * k, 8 + (s[0][1] - y0) * k))
        for x, y in s[1:]:
            path.lineTo(QPointF(8 + (x - x0) * k, 8 + (y - y0) * k))
        painter.drawPath(path)
    painter.end()
    return pm


def when_words(created: str, now: Optional[datetime] = None) -> str:
    """"Today, 13:30", "Yesterday", "18 December"."""
    now = now or datetime.now()
    try:
        when = datetime.fromisoformat(created)
    except ValueError:
        return created
    if when.tzinfo is not None:
        when = when.astimezone().replace(tzinfo=None)
    days = (now.date() - when.date()).days
    if days == 0:
        return f"Today, {when:%H:%M}"
    if days == 1:
        return "Yesterday"
    return f"{when.day} {when:%B}" + ("" if when.year == now.year else f" {when.year}")


_FROM = {"editor": "Made in the Equation editor", "ink": "Written by hand", "image": "Read from a picture", "typed": "Typed"}


class EquationHistoryDialog(DialogShell):
    """Every equation put into the notes, to copy, find again or forget."""

    def __init__(self, service, notes_text, find_in_notes, parent: Optional[QWidget] = None, *, renderer=None) -> None:
        super().__init__("Equation history", parent=parent)
        self.resize(620, 400)
        self.svc = service
        self._notes_text = notes_text
        self._find = find_in_notes
        self.search = SearchField(self)
        self.search.setPlaceholderText("Search equations")
        self.search.setAccessibleName("Search equations")
        self.search.textChanged.connect(self.refresh)
        self.body.addWidget(self.search)
        columns = QHBoxLayout()
        columns.setSpacing(14)
        left = QVBoxLayout()
        self.list = CardList("Equations", self)
        self.list.setMinimumWidth(214)
        self.list.currentItemChanged.connect(self._show)
        left.addWidget(self.list, 100)
        left.addStretch(1)
        columns.addLayout(left, 5)

        self.right = QWidget(self)
        rl = QVBoxLayout(self.right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)
        self.formula = FormulaView(self.right, renderer=renderer)
        self.formula.setMinimumHeight(96)
        rl.addWidget(self.formula, 1)
        self.latex = QLineEdit(self.right)
        self.latex.setReadOnly(True)
        rl.addLayout(field("LaTeX", self.latex, self.right))
        self.lbl_source = QLabel(self.right)
        self.lbl_source.setObjectName("softText")
        self.lbl_source.setWordWrap(True)
        rl.addWidget(self.lbl_source)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.btn_copy = QPushButton("Copy LaTeX", self.right)
        self.btn_copy.clicked.connect(self._copy)
        self.btn_find = QPushButton("Find in notes", self.right)
        self.btn_find.clicked.connect(self._find_in_notes)
        self.btn_details = QPushButton("Details", self.right)
        self.btn_details.setCheckable(True)
        self.btn_details.setToolTip("The writing or picture it came from, other readings and later changes")
        self.btn_details.toggled.connect(self._show_details)
        for b in (self.btn_copy, self.btn_find, self.btn_details):
            b.setAutoDefault(False)
            row.addWidget(b)
        self.btn_find.setObjectName("ghostButton")
        self.btn_details.setObjectName("ghostButton")
        row.addStretch(1)
        rl.addLayout(row)
        self.preview = QLabel(self.right)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setAccessibleName("The writing or picture it came from")
        self.preview.hide()
        rl.addWidget(self.preview)
        self.details = QPlainTextEdit(self.right)
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(120)
        self.details.setAccessibleName("Other readings, changes and the final LaTeX")
        self.details.hide()
        rl.addWidget(self.details, 2)
        columns.addWidget(self.right, 8)
        self.lbl_empty = QLabel("", self)
        self.lbl_empty.setObjectName("softText")
        self.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty.setWordWrap(True)
        self.lbl_empty.hide()
        self.body.addLayout(columns, 1)
        self.body.addWidget(self.lbl_empty, 1)
        self.btn_delete = self.add_button("Delete", "dangerButton")
        self.btn_delete.setToolTip("Forget this equation. What is in the notes stays.")
        self.btn_delete.clicked.connect(self._delete)
        self.buttons.addStretch(1)
        self.add_button("Close").clicked.connect(self.reject)
        self.refresh()

    def refresh(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        notes = self._notes_text()
        for r in self.svc.find(self.search.text()):
            gone = "" if marker_position(notes, r.id) >= 0 else ". Not in the notes now"
            row = CardRow("sigma", readable(r.final_latex), when_words(r.created) + gone, self.list)
            self.list.add(r.id, row, _FROM[r.source])
        self.list.hug()
        self.list.blockSignals(False)
        some = self.list.count() > 0
        self.list.setVisible(some)
        self.right.setVisible(some)
        self.lbl_empty.setVisible(not some)
        self.lbl_empty.setText("Nothing matches that search." if self.search.text().strip() else
                               "No equations yet. The ones you insert into the notes are kept here.")
        if some:
            self.list.setCurrentRow(0)
        self._show()

    def current(self) -> Optional[EquationRecord]:
        return self.svc.get(self.list.key()) if self.list.key() else None

    def _show_details(self, on: bool) -> None:
        self.details.setVisible(on)
        self.preview.setVisible(on and not self.preview.pixmap().isNull())
        self.resize(self.width(), 560 if on else 400)

    def _show(self, *_a) -> None:
        r = self.current()
        for b in (self.btn_copy, self.btn_find, self.btn_details, self.btn_delete):
            b.setEnabled(r is not None)
        self.preview.clear()
        if r is None:
            self.latex.clear()
            self.details.clear()
            return
        self.formula.show_formula(r.final_latex)
        self.latex.setText(r.final_latex)
        self.latex.setCursorPosition(0)
        gone = marker_position(self._notes_text(), r.id) < 0
        self.btn_find.setEnabled(not gone)
        self.lbl_source.setText(_FROM[r.source] + (f", {round(r.confidence * 100)}% sure" if r.confidence is not None else ""))
        path = self.svc.asset_path(r)
        if path is not None and r.asset.endswith(".png"):
            self.preview.setPixmap(QPixmap(str(path)).scaled(340, 90, Qt.AspectRatioMode.KeepAspectRatio,
                                                             Qt.TransformationMode.SmoothTransformation))
        elif path is not None:
            self.preview.setPixmap(ink_pixmap(self.svc.ink_strokes(r), 90))
        self.preview.setVisible(self.btn_details.isChecked() and not self.preview.pixmap().isNull())
        lines = []
        if r.candidates:
            lines += ["Other readings:"] + [f"  {round(c * 100):>3}%  {t}" for t, c in r.candidates] + [""]
        lines += ["How it got there:"] + [f"  {what:<10} {tex}" for what, tex in r.edits]
        if r.recogniser:
            lines += ["", f"Read by: {r.recogniser}"]
        lines += ["", f"Link in the notes: {link_marker(r.id)}"]
        self.details.setPlainText("\n".join(lines))

    def _copy(self) -> None:
        r = self.current()
        if r:
            QGuiApplication.clipboard().setText(r.final_latex)

    def _find_in_notes(self) -> bool:
        r = self.current()
        return bool(r) and self._find(r.id)

    def _delete(self) -> None:
        r = self.current()
        if r and self.svc.delete(r.id):
            self.refresh()


class MainWindowEquationHistory:
    def __init__(self, window) -> None:
        self.w = window

    def insert(self, dlg) -> Optional[EquationRecord]:
        """Insert the dialog's equation into Notes and record its provenance."""
        text = dlg.wrapped()
        if not text:
            return None
        rec = None
        try:
            info = provenance_from(dlg)
            latex = text.strip("$")
            rec = self.w.controller.equation_history.record(
                info.pop("source"), latex, display=info.pop("display"), **info)
        except Exception:
            import logging

            logging.getLogger(__name__).warning("equation history record failed", exc_info=True)
        self.w.insert_equation_text(text + (link_marker(rec.id) if rec else ""))
        return rec

    def find_in_notes(self, eq_id: str) -> bool:
        from contracts.enums import WorkbenchMode

        notes = self.w.workbench.notes_view.editor
        pos = marker_position(notes.toPlainText(), eq_id)
        if pos < 0:
            self.w.toast.show_toast("That equation's link is no longer in the Notes (it was deleted or edited out).")
            return False
        self.w.workbench.set_mode(WorkbenchMode.NOTES)
        cur = notes.textCursor()
        cur.setPosition(pos)
        notes.setTextCursor(cur)
        notes.centerCursor()
        return True

    def open(self, *, exec_dialog: bool = True) -> EquationHistoryDialog:
        notes = self.w.workbench.notes_view.editor
        dlg = EquationHistoryDialog(self.w.controller.equation_history, notes.toPlainText, self.find_in_notes, self.w,
                                    renderer=getattr(self.w.controller, "math_renderer", None))
        if exec_dialog:
            dlg.exec()
        return dlg
