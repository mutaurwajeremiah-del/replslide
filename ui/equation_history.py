"""Equation history & provenance UI (P4-32).

``provenance_from(dialog)`` reads what a dialog knows (source, candidates, picked one, ink or
cropped picture); ``MainWindowEquationHistory.insert()`` saves the record and puts the
equation in Notes followed by its invisible link ``<!-- eq:ID -->``. The history dialog lists
every equation with its source, candidates, edit trail and final LaTeX.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from domain.equation_history import SOURCES, EquationRecord, link_marker, marker_position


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


class EquationHistoryDialog(QDialog):
    def __init__(self, service, notes_text, find_in_notes, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Equation History")
        self.resize(820, 520)
        self.svc = service
        self._notes_text = notes_text
        self._find = find_in_notes
        lay = QVBoxLayout(self)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search LaTeX, source or recogniser…")
        self.search.setAccessibleName("Search equations")
        self.search.textChanged.connect(self.refresh)
        lay.addWidget(self.search)
        split = QSplitter(self)
        self.list = QListWidget(split)
        self.list.setAccessibleName("Equations")
        self.list.currentItemChanged.connect(self._show)
        right = QWidget(split)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.lbl_source = QLabel(right)
        self.lbl_source.setWordWrap(True)
        rl.addWidget(self.lbl_source)
        self.preview = QLabel(right)
        self.preview.setMinimumHeight(120)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setAccessibleName("Source ink or picture")
        rl.addWidget(self.preview)
        self.details = QPlainTextEdit(right)
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Candidates, edits and final LaTeX")
        rl.addWidget(self.details, 1)
        row = QHBoxLayout()
        self.btn_copy = QPushButton("Copy LaTeX", right)
        self.btn_copy.clicked.connect(self._copy)
        self.btn_find = QPushButton("Find in Notes", right)
        self.btn_find.clicked.connect(self._find_in_notes)
        self.btn_delete = QPushButton("Delete Record", right)
        self.btn_delete.clicked.connect(self._delete)
        for b in (self.btn_copy, self.btn_find, self.btn_delete):
            row.addWidget(b)
        row.addStretch(1)
        rl.addLayout(row)
        split.addWidget(self.list)
        split.addWidget(right)
        split.setSizes([300, 520])
        lay.addWidget(split, 1)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        notes = self._notes_text()
        for r in self.svc.find(self.search.text()):
            linked = marker_position(notes, r.id) >= 0
            it = QListWidgetItem(f"{r.final_latex}\n{SOURCES[r.source]} · {r.created[:16].replace('T', ' ')}"
                                 + ("" if linked else " · not in Notes"))
            it.setData(Qt.ItemDataRole.UserRole, r.id)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self._show(None)

    def current(self) -> Optional[EquationRecord]:
        it = self.list.currentItem()
        return self.svc.get(it.data(Qt.ItemDataRole.UserRole)) if it else None

    def _show(self, *_a) -> None:
        r = self.current()
        for b in (self.btn_copy, self.btn_find, self.btn_delete):
            b.setEnabled(r is not None)
        if r is None:
            self.lbl_source.setText("No equations recorded yet. Insert one with the Equation Editor, Math Ink or Formula from Image.")
            self.preview.clear()
            self.details.clear()
            return
        self.lbl_source.setText(f"<b>{SOURCES[r.source]}</b>" + (f" · recogniser {r.recogniser}" if r.recogniser else "")
                                + (f" · confidence {round(r.confidence * 100)}%" if r.confidence is not None else ""))
        path = self.svc.asset_path(r)
        self.preview.clear()
        if path is not None and r.asset.endswith(".png"):
            pm = QPixmap(str(path))
            self.preview.setPixmap(pm.scaled(440, 140, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        elif path is not None:
            self.preview.setPixmap(ink_pixmap(self.svc.ink_strokes(r), 120))
        lines = [f"Final LaTeX ({'display' if r.display else 'inline'}):", f"  {r.final_latex}", ""]
        if r.candidates:
            lines.append("Recogniser candidates:")
            lines += [f"  {round(c * 100):>3}%  {t}" for t, c in r.candidates]
            lines.append("")
        lines.append("How it got there:")
        lines += [f"  {what:<10} {tex}" for what, tex in r.edits]
        lines += ["", f"Link in Notes: {link_marker(r.id)}"]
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
        dlg = EquationHistoryDialog(self.w.controller.equation_history, notes.toPlainText, self.find_in_notes, self.w)
        if exec_dialog:
            dlg.exec()
        return dlg
