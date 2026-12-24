"""Lesson-to-Clip Studio UI (P4-31): scene list, scene editor with a live card preview, aspect
choice (16:9 / 9:16) and background export to MP4 + captions.

Cards use the app's own theme colours and fonts. The bottom 18 % of every card is kept clear
for captions (players show the soft subtitle track there).
"""
from __future__ import annotations

import os
import shutil
import tempfile
from typing import List, Optional

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from application.clip_studio import ClipExportState
from domain.clip_studio import ClipPlan, Scene, auto_duration, timeline, total_duration
from ui import chrome

KIND_LABEL = {"title": "Title", "slide": "Slide", "code": "Code", "notes": "Notes", "board": "Whiteboard"}


def render_card(scene: Scene, size, colors: Optional[dict] = None) -> QImage:
    w, h = size
    c = colors or chrome.current_colors()
    bg = QColor(c.get("bg") or c.get("surface") or "black")
    fg = QColor(c.get("text") or "white")
    muted = QColor(c.get("text-muted") or c.get("text") or "gray")
    accent = QColor(c.get("accent") or fg)
    surface = QColor(c.get("surface") or bg)
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(bg)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    unit = min(w, h) / 1080.0
    margin = 80 * unit
    safe_bottom = h * 0.82  # captions area below this line stays clear
    # accent rule + kind label
    p.fillRect(QRectF(margin, margin, 90 * unit, 8 * unit), accent)
    small = QFont(QGuiApplication.font())
    small.setPixelSize(int(30 * unit))
    p.setFont(small)
    p.setPen(muted)
    p.drawText(QRectF(margin, margin + 18 * unit, w - 2 * margin, 44 * unit), Qt.AlignmentFlag.AlignLeft,
               KIND_LABEL.get(scene.kind, "").upper())
    # title
    tf = QFont(small)
    tf.setPixelSize(int((110 if scene.kind == "title" else 64) * unit))
    tf.setBold(True)
    p.setFont(tf)
    p.setPen(fg)
    title_top = margin + 70 * unit if scene.kind != "title" else h * 0.36
    title_rect = QRectF(margin, title_top, w - 2 * margin, h * 0.3)
    br = p.boundingRect(title_rect, int(Qt.TextFlag.TextWordWrap), scene.title)
    p.drawText(title_rect, int(Qt.TextFlag.TextWordWrap), scene.title)
    y = br.bottom() + 40 * unit
    area = QRectF(margin, y, w - 2 * margin, max(10.0, safe_bottom - y))
    if scene.image and os.path.isfile(scene.image):
        pm = QPixmap(scene.image)
        if not pm.isNull():
            pm = pm.scaled(int(area.width()), int(area.height()), Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int(area.x() + (area.width() - pm.width()) / 2), int(area.y()), pm)
            y = area.y() + pm.height() + 30 * unit
            area = QRectF(margin, y, w - 2 * margin, max(0.0, safe_bottom - y))
    if scene.body and area.height() > 40 * unit:
        mono = scene.kind == "code"
        bf = QFont(chrome.monospace_font()) if mono else QFont(small)
        size_px = 40 * unit
        lines = scene.body.splitlines() or [scene.body]
        # shrink to fit the free area
        while size_px > 16 * unit:
            bf.setPixelSize(int(size_px))
            fm = QFontMetricsF(bf)
            need_h = fm.lineSpacing() * len(lines) + (40 * unit if mono else 0)
            need_w = max(fm.horizontalAdvance(ln) for ln in lines) + (60 * unit if mono else 0)
            if need_h <= area.height() and (need_w <= area.width() or not mono):
                break
            size_px -= 2 * unit
        p.setFont(bf)
        if mono:
            box = QRectF(area.x(), area.y(), area.width(), min(area.height(), need_h))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(surface)
            p.drawRoundedRect(box, 16 * unit, 16 * unit)
            p.setPen(fg)
            p.drawText(box.adjusted(30 * unit, 20 * unit, -30 * unit, -20 * unit), int(Qt.AlignmentFlag.AlignLeft), scene.body)
        else:
            p.setPen(fg)
            p.drawText(area, int(Qt.TextFlag.TextWordWrap), scene.body)
    p.end()
    return img


class ClipStudioDialog(QDialog):
    def __init__(self, controller, scenes: List[Scene], parent: Optional[QWidget] = None, *, title: str = "Lesson clip") -> None:
        super().__init__(parent)
        self.c = controller
        self.plan = ClipPlan(title=title, scenes=list(scenes))
        self.setWindowTitle("Lesson-to-Clip Studio")
        self.fit_to((parent.screen() if parent is not None else self.screen()).availableGeometry())
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        self.rad_wide = QRadioButton("16:9 (YouTube, slides)", self)
        self.rad_tall = QRadioButton("9:16 (Shorts, Reels, TikTok)", self)
        self.rad_wide.setChecked(True)
        self.rad_wide.toggled.connect(self._aspect)
        top.addWidget(self.rad_wide)
        top.addWidget(self.rad_tall)
        top.addStretch(1)
        self.lbl_tools = QLabel(self)
        self.lbl_tools.setObjectName("captionLabel")
        self.lbl_tools.setWordWrap(True)
        top.addWidget(self.lbl_tools, 2)
        root.addLayout(top)

        split = QSplitter(self)
        left = QWidget(split)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget(left)
        self.list.setAccessibleName("Scenes (tick to include)")
        self.list.currentRowChanged.connect(self._load_scene)
        self.list.itemChanged.connect(self._toggled)
        ll.addWidget(self.list, 1)
        mv = QHBoxLayout()
        self.btn_up = chrome.tool_button(left, icon="chevron-up", tip="Move scene up")
        self.btn_down = chrome.tool_button(left, icon="chevron-down", tip="Move scene down")
        self.btn_up.clicked.connect(lambda: self._move(-1))
        self.btn_down.clicked.connect(lambda: self._move(1))
        mv.addWidget(self.btn_up)
        mv.addWidget(self.btn_down)
        mv.addStretch(1)
        self.lbl_total = QLabel(left)
        mv.addWidget(self.lbl_total)
        ll.addLayout(mv)

        mid = QWidget(split)
        form = QFormLayout(mid)
        self.ed_title = QLineEdit(mid)
        self.ed_body = QPlainTextEdit(mid)
        self.ed_body.setMaximumHeight(140)
        self.ed_narr = QPlainTextEdit(mid)
        self.ed_narr.setPlaceholderText("What the narrator says over this card (also the captions)")
        self.chk_auto = QCheckBox("Time from narration", mid)
        self.spin_dur = QDoubleSpinBox(mid)
        self.spin_dur.setRange(1.0, 90.0)
        self.spin_dur.setSuffix(" s")
        form.addRow("Title", self.ed_title)
        form.addRow("On the card", self.ed_body)
        form.addRow("Narration", self.ed_narr)
        dur = QHBoxLayout()
        dur.addWidget(self.chk_auto)
        dur.addWidget(self.spin_dur)
        form.addRow("Length", dur)
        for wdg, sig in ((self.ed_title, self.ed_title.textChanged), (self.ed_body, self.ed_body.textChanged),
                         (self.ed_narr, self.ed_narr.textChanged), (self.chk_auto, self.chk_auto.toggled),
                         (self.spin_dur, self.spin_dur.valueChanged)):
            sig.connect(self._edited)
        self.preview = QLabel(split)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumWidth(320)
        self.preview.setAccessibleName("Card preview")
        split.addWidget(left)
        split.addWidget(mid)
        split.addWidget(self.preview)
        split.setSizes([260, 420, 400])
        root.addWidget(split, 1)

        bottom = QHBoxLayout()
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 1000)
        self.progress.setVisible(False)
        self.lbl_state = QLabel(self)
        self.lbl_state.setWordWrap(True)
        bottom.addWidget(self.lbl_state, 2)
        bottom.addWidget(self.progress, 1)
        self.btn_cancel = QPushButton("Cancel Export", self)
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(controller.clips.cancel)
        self.btn_export = QPushButton("Export MP4…", self)
        self.btn_export.setObjectName("primaryButton")
        self.btn_export.clicked.connect(self.export)
        self.btn_close = QPushButton("Close", self)
        self.btn_close.clicked.connect(self.reject)
        for b in (self.btn_cancel, self.btn_export, self.btn_close):
            bottom.addWidget(b)
        root.addLayout(bottom)

        self.pick_path = self._pick_path
        self._loading = False
        self._tmp = tempfile.TemporaryDirectory(prefix="pw-cards-")
        self._owned_dirs: list[str] = []  # extra temp folders (e.g. the board snapshot) removed on close
        self._sub = controller.bus.subscribe(ClipExportState, self.apply_export)
        self._refresh_tools()
        self._fill()

    def fit_to(self, room: QRect) -> None:
        """As large as it likes to be, but whole on a small laptop screen (with its title bar)."""
        self.resize(min(1080, room.width() - 40), min(700, room.height() - 60))

    # -- list
    def _fill(self, select: int = 0) -> None:
        self._loading = True
        self.list.clear()
        for s in self.plan.scenes:
            it = QListWidgetItem(f"{KIND_LABEL[s.kind]}: {s.title or '(untitled)'}")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if s.enabled else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self._loading = False
        if self.plan.scenes:
            self.list.setCurrentRow(max(0, min(select, len(self.plan.scenes) - 1)))
        self._update_total()

    def _toggled(self, item: QListWidgetItem) -> None:
        if self._loading:
            return
        i = self.list.row(item)
        self.plan.update(i, enabled=item.checkState() == Qt.CheckState.Checked)
        self._update_total()

    def _move(self, d: int) -> None:
        i = self.list.currentRow()
        self._fill(self.plan.move(i, d))

    def _update_total(self) -> None:
        tl = timeline(self.plan.scenes)
        self.lbl_total.setText(f"{len(tl)} scenes · about {total_duration(tl):.0f} s")
        self.btn_export.setEnabled(bool(tl) and not self.c.clips.busy)

    # -- editor
    def _load_scene(self, i: int) -> None:
        if not 0 <= i < len(self.plan.scenes):
            return
        s = self.plan.scenes[i]
        self._loading = True
        self.ed_title.setText(s.title)
        self.ed_body.setPlainText(s.body)
        self.ed_narr.setPlainText(s.narration)
        self.chk_auto.setChecked(s.duration_s is None)
        self.spin_dur.setEnabled(s.duration_s is not None)
        self.spin_dur.setValue(auto_duration(s))
        self._loading = False
        self._preview()

    def _edited(self, *_a) -> None:
        if self._loading:
            return
        i = self.list.currentRow()
        if not 0 <= i < len(self.plan.scenes):
            return
        auto = self.chk_auto.isChecked()
        self.spin_dur.setEnabled(not auto)
        self.plan.update(i, title=self.ed_title.text(), body=self.ed_body.toPlainText(),
                         narration=self.ed_narr.toPlainText(), duration_s=None if auto else self.spin_dur.value())
        if auto:
            self._loading = True
            self.spin_dur.setValue(auto_duration(self.plan.scenes[i]))
            self._loading = False
        self.list.item(i).setText(f"{KIND_LABEL[self.plan.scenes[i].kind]}: {self.plan.scenes[i].title or '(untitled)'}")
        self._update_total()
        self._preview()

    def _aspect(self) -> None:
        self.plan.aspect = "16:9" if self.rad_wide.isChecked() else "9:16"
        self._preview()

    def _preview(self) -> None:
        i = self.list.currentRow()
        if not 0 <= i < len(self.plan.scenes):
            return
        img = render_card(self.plan.scenes[i], self.plan.size)
        self.preview.setPixmap(QPixmap.fromImage(img).scaled(380, 380, Qt.AspectRatioMode.KeepAspectRatio,
                                                             Qt.TransformationMode.SmoothTransformation))

    def _refresh_tools(self) -> None:
        ok, ff = self.c.clips.ffmpeg_status()
        vok, vwhy = self.c.clips.voice_status()
        parts = [f"ffmpeg: {ff}" if ok else ff]
        parts.append("Narration: Windows voice" if vok else vwhy)
        self.lbl_tools.setText("  ·  ".join(parts))

    # -- export
    def _pick_path(self) -> Optional[str]:
        path, _ = QFileDialog.getSaveFileName(self, "Export Clip", f"{self.plan.title}.mp4", "MP4 video (*.mp4)")
        return path or None

    def render_cards(self) -> List[str]:
        out = []
        for i, s in enumerate([s for s in self.plan.scenes if s.enabled]):
            p = os.path.join(self._tmp.name, f"card_{i:03d}.png")
            render_card(s, self.plan.size).save(p, "PNG")
            out.append(p)
        return out

    def export(self) -> bool:
        path = self.pick_path()
        if not path:
            return False
        if not path.lower().endswith(".mp4"):
            path += ".mp4"
        return self.c.clips.export_async(self.plan, self.render_cards(), path,
                                         narrate=bool(self.c.settings.get("clip.narration")))

    def apply_export(self, st: ClipExportState) -> None:
        self.progress.setVisible(st.running)
        self.btn_cancel.setVisible(st.running)
        self.btn_export.setEnabled(not st.running)
        self.progress.setValue(int(st.progress * 1000))
        if st.error:
            self.lbl_state.setText(st.error)
        elif st.running:
            self.lbl_state.setText(st.message)
        elif st.video:
            self.lbl_state.setText(f"{st.message}: {st.video}" + (f" (captions: {os.path.basename(st.captions)})" if st.captions else ""))

    def own_temp_dir(self, path: str) -> None:
        """Remove ``path`` when the dialog closes (after any export has finished with it)."""
        if path:
            self._owned_dirs.append(path)

    def done(self, r: int) -> None:  # noqa: D401 - QDialog API
        if self.c.clips.busy:
            self.c.clips.cancel()
            # ffmpeg may still be reading card images: wait (bounded) before deleting them.
            self.c.clips.join(10.0)
        self._sub.unsubscribe()
        if not self.c.clips.busy:
            try:
                self._tmp.cleanup()
            except OSError:
                pass
            for d in self._owned_dirs:
                shutil.rmtree(d, ignore_errors=True)
            self._owned_dirs = []
        super().done(r)
