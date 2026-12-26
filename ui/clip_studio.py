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

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from application.clip_studio import ClipExportState
from domain.clip_studio import ClipPlan, Scene, auto_duration, timeline, total_duration
from ui import chrome
from ui.dialogs.help_dialogs import field
from ui.widgets.card_list import CardList
from ui.widgets.card_rows import CardRow
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.info_line import InfoLine
from ui.widgets.player_bar import PlayerBar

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


class _CardPicture(QLabel):
    """The card on its dark stage, as large as there is room for."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("clipStage")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(260, 180)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Card preview")
        self._image: Optional[QImage] = None

    def show_card(self, image: QImage) -> None:
        self._image = image
        self._fit()

    def _fit(self) -> None:
        if self._image is not None:
            ratio = self.devicePixelRatioF()
            pm = QPixmap.fromImage(self._image).scaled((self.size() - QSize(16, 16)) * ratio, Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(ratio)
            self.setPixmap(pm)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


class ClipStudioDialog(DialogShell):
    """The lesson's cards as scenes: choose, reword, look through, then export with captions."""

    def __init__(self, controller, scenes: List[Scene], parent: Optional[QWidget] = None, *, title: str = "Lesson clip") -> None:
        super().__init__("Clip Studio", "Turn a lesson into a short video.", parent=parent)
        self.c = controller
        self.plan = ClipPlan(title=title, scenes=list(scenes))
        self._loading = False
        self.fit_to((parent.screen() if parent is not None else self.screen()).availableGeometry())
        columns = QHBoxLayout()
        columns.setSpacing(14)
        self.body.addLayout(columns, 1)

        left = QVBoxLayout()
        left.setSpacing(10)
        self.list = CardList("Scenes", self)
        self.list.setFixedWidth(214)
        self.list.currentRowChanged.connect(self._row_chosen)
        self.list.menu_wanted.connect(lambda key, at: self.menu_for(int(key)).popup(at))
        left.addWidget(self.list, 100)
        self.btn_add = QPushButton("Add a scene", self)
        self.btn_add.setToolTip("A new card after the last one")
        self.btn_add.clicked.connect(self._add_scene)
        left.addWidget(self.btn_add, 0, Qt.AlignmentFlag.AlignLeft)
        left.addStretch(1)
        columns.addLayout(left)

        middle = QVBoxLayout()
        middle.setSpacing(10)
        self.preview = _CardPicture(self)
        middle.addWidget(self.preview, 1)
        self.player = PlayerBar(self, step=100, step_ms=100, times_together=True)  # milliseconds
        self.player.btn_play.setToolTip("Look through the cards at their own speed, without sound")
        self.btn_play, self.slider, self.lbl_time = self.player.btn_play, self.player.slider, self.player.lbl_time
        self.slider.setPageStep(1000)
        self.slider.setSingleStep(500)
        self.slider.valueChanged.connect(self._time_moved)
        middle.addWidget(self.player)
        columns.addLayout(middle, 1)

        side = QScrollArea(self)
        side.setObjectName("bareScroll")
        side.setWidgetResizable(True)
        side.setFrameShape(QFrame.Shape.NoFrame)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        side.setFixedWidth(264)
        page = QWidget(side)
        page.setObjectName("plainPage")
        form = QVBoxLayout(page)
        form.setContentsMargins(0, 0, 8, 0)
        form.setSpacing(8)
        self.btn_wide = QPushButton("Wide 16:9", page)
        self.btn_wide.setToolTip("For YouTube and slides")
        self.btn_tall = QPushButton("Tall 9:16", page)
        self.btn_tall.setToolTip("For Shorts, Reels and TikTok")
        group = QButtonGroup(self)
        for b in (self.btn_wide, self.btn_tall):
            b.setObjectName("ghostButton")
            b.setCheckable(True)
            group.addButton(b)
        self.btn_wide.setChecked(True)
        self.btn_wide.toggled.connect(self._aspect)
        form.addLayout(field("Shape", chrome.segmented(page, (self.btn_wide, self.btn_tall)), page))
        self.ed_title = QLineEdit(page)
        self.ed_title.setAccessibleName("Heading")
        self.ed_body = QPlainTextEdit(page)
        self.ed_body.setAccessibleName("On the card")
        self.ed_narr = QPlainTextEdit(page)
        self.ed_narr.setAccessibleName("Narration and captions")
        self.ed_narr.setPlaceholderText("What is said over this card")
        for ed in (self.ed_body, self.ed_narr):
            ed.setTabChangesFocus(True)
            ed.setFixedHeight(64)
        for name, box in (("Heading", self.ed_title), ("On the card", self.ed_body), ("Narration and captions", self.ed_narr)):
            form.addLayout(field(name, box, page))
        length = QWidget(page)
        lr = QHBoxLayout(length)
        lr.setContentsMargins(0, 0, 0, 0)
        lr.setSpacing(10)
        self.spin_dur = QDoubleSpinBox(length)
        self.spin_dur.setRange(1.0, 90.0)
        self.spin_dur.setDecimals(1)
        self.spin_dur.setSuffix(" s")
        self.spin_dur.setAccessibleName("Length")
        self.chk_auto = QCheckBox("From narration", length)
        self.chk_auto.setToolTip("Long enough to say the narration")
        lr.addWidget(self.spin_dur, 1)
        lr.addWidget(self.chk_auto)
        form.addLayout(field("Length", length, page))
        form.addStretch(1)
        side.setWidget(page)
        page.setAutoFillBackground(False)
        columns.addWidget(side)
        for signal in (self.ed_title.textChanged, self.ed_body.textChanged, self.ed_narr.textChanged,
                       self.chk_auto.toggled, self.spin_dur.valueChanged):
            signal.connect(self._edited)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setVisible(False)
        self.body.addWidget(self.progress)
        self.lbl_state = InfoLine("", parent=self)
        self.lbl_state.hide()
        self.body.addWidget(self.lbl_state)

        self.lbl_total = QLabel("", self)
        self.lbl_total.setObjectName("softText")
        self.buttons.addWidget(self.lbl_total)
        self.buttons.addStretch(1)
        self.btn_close = self.add_button("Close", "ghostButton")
        self.btn_close.clicked.connect(self.reject)
        self.btn_cancel = self.add_button("Stop")
        self.btn_cancel.setToolTip("Stop making the video")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(controller.clips.cancel)
        self.btn_export = self.add_button("Export video", "primaryButton")
        self.btn_export.clicked.connect(self.export)
        for b in (self.btn_add, self.btn_wide, self.btn_tall):
            b.setAutoDefault(False)

        self.pick_path = self._pick_path
        self._tmp = tempfile.TemporaryDirectory(prefix="pw-cards-")
        self._owned_dirs: list[str] = []  # extra temp folders (e.g. the board snapshot) removed on close
        self._sub = controller.bus.subscribe(ClipExportState, self.apply_export)
        self._refresh_tools()
        self._fill()

    def fit_to(self, room: QRect) -> None:
        """As large as it likes to be, but whole on a small laptop screen."""
        self.resize(min(920, room.width() - 40), min(580, room.height() - 60))

    # -- scenes
    @staticmethod
    def _seconds(s: Scene) -> str:
        return f"{auto_duration(s):.0f} s" if s.enabled else "Left out"

    def _fill(self, select: int = 0) -> None:
        self._loading = True
        self.list.clear()
        for i, s in enumerate(self.plan.scenes):
            row = CardRow("film", s.title or KIND_LABEL[s.kind], self._seconds(s), self.list)
            self.list.add(str(i), row, KIND_LABEL[s.kind], more="Move or leave out")
        self._loading = False
        self.list.hug()
        self._update_total()
        if self.plan.scenes:
            self.list.setCurrentRow(max(0, min(select, len(self.plan.scenes) - 1)))

    def menu_for(self, i: int) -> QMenu:
        menu = QMenu(self)
        up = menu.addAction("Move up", lambda: self._fill(self.plan.move(i, -1)))
        down = menu.addAction("Move down", lambda: self._fill(self.plan.move(i, 1)))
        up.setEnabled(i > 0)
        down.setEnabled(i < len(self.plan.scenes) - 1)
        menu.addSeparator()
        there = self.plan.scenes[i].enabled
        menu.addAction("Leave out" if there else "Put back", lambda: self.set_included(i, not there))
        return menu

    def set_included(self, i: int, on: bool) -> None:
        self.plan.update(i, enabled=on)
        self._refresh_row(i)
        self._update_total()

    def _refresh_row(self, i: int) -> None:
        s, row = self.plan.scenes[i], self.list.rows()[i]
        row.lbl_title.setText(s.title or KIND_LABEL[s.kind])
        row.say(self._seconds(s))

    def _move(self, d: int) -> None:
        self._fill(self.plan.move(self.list.currentRow(), d))

    def _add_scene(self) -> None:
        self.plan.scenes.append(Scene("notes", "New scene"))
        self._fill(len(self.plan.scenes) - 1)
        self.ed_title.setFocus()
        self.ed_title.selectAll()

    def _update_total(self) -> None:
        tl = timeline(self.plan.scenes)
        total = total_duration(tl)
        self.lbl_total.setText(f"{len(tl)} scene{'' if len(tl) == 1 else 's'}, {total:.0f} seconds")
        self.btn_export.setEnabled(bool(tl) and not self.c.clips.busy)
        self.slider.blockSignals(True)
        self.slider.setRange(0, round(total * 1000))
        self.slider.blockSignals(False)
        self._say_time()

    # -- looking through
    @property
    def playing(self) -> bool:
        return self.player.playing

    def _starts(self) -> dict[int, int]:
        """Each scene that is in the clip and when it starts, in milliseconds."""
        included = [i for i, s in enumerate(self.plan.scenes) if s.enabled]
        return {i: round(timed.start * 1000) for i, timed in zip(included, timeline(self.plan.scenes))}

    def _say_time(self) -> None:
        self.lbl_time.setText(f"{_clock(self.slider.value() / 1000)} of {_clock(self.slider.maximum() / 1000)}")

    def _time_moved(self, ms: int) -> None:
        self._say_time()
        begun = [i for i, start in self._starts().items() if start <= ms]
        if begun and begun[-1] != self.list.currentRow():
            self.list.blockSignals(True)
            self.list.setCurrentRow(begun[-1])
            self.list.blockSignals(False)
            self._load_scene(begun[-1])

    def _row_chosen(self, i: int) -> None:
        if self._loading:
            return
        self._load_scene(i)
        start = self._starts().get(i)
        if start is not None:
            self.slider.blockSignals(True)
            self.slider.setValue(start)
            self.slider.blockSignals(False)
            self._say_time()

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
        self.player.set_playing(False)
        auto = self.chk_auto.isChecked()
        self.spin_dur.setEnabled(not auto)
        self.plan.update(i, title=self.ed_title.text(), body=self.ed_body.toPlainText(),
                         narration=self.ed_narr.toPlainText(), duration_s=None if auto else self.spin_dur.value())
        if auto:
            self._loading = True
            self.spin_dur.setValue(auto_duration(self.plan.scenes[i]))
            self._loading = False
        self._refresh_row(i)
        self._update_total()
        self._preview()

    def _aspect(self) -> None:
        self.plan.aspect = "16:9" if self.btn_wide.isChecked() else "9:16"
        self._preview()

    def _preview(self) -> None:
        i = self.list.currentRow()
        if 0 <= i < len(self.plan.scenes):
            self.preview.show_card(render_card(self.plan.scenes[i], self.plan.size))

    def _say(self, text: str, tone: str = "") -> None:
        self.lbl_state.say(text, tone)
        self.lbl_state.setVisible(bool(text))

    def _refresh_tools(self) -> None:
        """Only what is missing; what is there goes in the button's hint."""
        ok, ff = self.c.clips.ffmpeg_status()
        vok, vwhy = self.c.clips.voice_status()
        self.btn_export.setToolTip("Narrated by the Windows voice" if vok else vwhy)
        if not ok:
            self._say(ff, "warning")

    # -- export
    def _pick_path(self) -> Optional[str]:
        path, _ = QFileDialog.getSaveFileName(self, "Export video", f"{self.plan.title}.mp4", "MP4 video (*.mp4)")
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
        self.btn_close.setVisible(not st.running)
        if st.error:
            self._say(st.error, "error")
        elif st.running:
            self._say(st.message)
        elif st.video:
            self._say(f"{st.message}: {st.video}" + (f" (captions: {os.path.basename(st.captions)})" if st.captions else ""), "success")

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
