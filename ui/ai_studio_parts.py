"""The pieces AI Studio's page is made of (v2.9.1): side rows, the build card, web AI steps, results and the send check."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence
from urllib.parse import urlsplit

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from application.ai_studio.bridge import CHATBOTS
from application.ai_studio.consent import TransmissionManifest, shown_before_sending
from ui import chrome
from ui.labels import ai_studio as ai_labels
from ui.motion import ShimmerLabel, SkeletonRevealWidget
from ui.widgets.card_rows import CardRow
from ui.widgets.choice_box import Choice, ChoiceRow
from ui.widgets.controls import Switch
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.form_popover import FormPopover
from ui.widgets.row_paint import paint_row

LINE_ROLE = int(Qt.ItemDataRole.UserRole) + 1
ICON_ROLE = LINE_ROLE + 1


def button(text: str, parent: QWidget, *, icon: str = "", kind: str = "", size: int = 14) -> QPushButton:
    b = QPushButton(text, parent)
    b.setObjectName(kind or "plainButton")
    b.setAutoDefault(False)
    if icon:
        chrome.bind_icon(b, icon, size=size)
    return b


def label(text: str, parent: QWidget, name: str = "softText", *, wrap: bool = False) -> QLabel:
    lbl = QLabel(parent)
    lbl.setTextFormat(Qt.TextFormat.PlainText)  # what a model says is never read as markup
    lbl.setText(text)
    lbl.setObjectName(name)
    lbl.setTextFormat(Qt.TextFormat.PlainText)
    lbl.setWordWrap(wrap)
    return lbl


def on_this_computer(host: str) -> bool:
    """The address ("name:port") is this computer, so nothing leaves it."""
    bare = host.count(":") > 1 and not host.startswith("[")  # an IPv6 address by itself
    try:
        name = urlsplit(f"//[{host}]" if bare else f"//{host}").hostname
    except ValueError:
        return False
    return name in ("localhost", "127.0.0.1", "::1")


def day_words(day: date, today: date) -> str:
    if day == today:
        return "today"
    if (today - day).days == 1:
        return "yesterday"
    return f"{day.day} {day:%B}" + ("" if day.year == today.year else f" {day.year}")


def count(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def time_words(seconds: float) -> str:
    m, s = divmod(max(1, round(seconds)), 60)
    return f"{m} min {s} s" if m and s else f"{m} min" if m else f"{s} s"


# -- the side panel -----------------------------------------------------------------------


class Mark(QWidget):
    """A small picture in a row, painted in the colours of the moment so a theme change reaches it."""

    def __init__(self, parent: QWidget, icon: str = "", role: str = "muted", size: int = 16) -> None:
        super().__init__(parent)
        self.icon, self.role = icon, role
        self.setFixedSize(size, size)

    def show_icon(self, icon: str, role: str) -> None:
        self.icon, self.role = icon, role
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.icon:
            p = QPainter(self)
            chrome.icon(self.icon, role=self.role, size=self.width()).paint(p, self.rect())
            p.end()


class SideRow(QAbstractButton):
    """An icon, a name, and the state of that thing at the right."""

    def __init__(self, icon: str, text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.setAccessibleName(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFixedHeight(36)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(10)
        pic = Mark(self, icon)
        pic.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(pic)
        row.addWidget(label(text, self, "rowTitle"), 1)
        self.lbl_value = label("", self)
        row.addWidget(self.lbl_value)
        for w in self.findChildren(QLabel):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_value(self, text: str) -> None:
        self.lbl_value.setText(text)
        self.setAccessibleDescription(text)

    def paintEvent(self, _event) -> None:  # noqa: N802
        paint_row(self, radius=18)


class RoundRows(QStyledItemDelegate):
    """List rows with a name and a quieter part: under it (lessons) or at the right with an icon (results)."""

    def __init__(self, view: QListWidget, *, height: int, radius: int, under: bool) -> None:
        super().__init__(view)
        self._height, self._radius, self._under = height, radius, under

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(120, self._height)

    def paint(self, p: QPainter, option, index) -> None:
        colors, view = chrome.current_colors(), self.parent()
        box = QRect(option.rect).adjusted(0, 0, 0, -2)
        chosen = index.row() == view.currentRow()
        over = view.underMouse() and index == view.indexAt(view.viewport().mapFromGlobal(view.cursor().pos()))
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if chosen or over:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(colors.get("accent-subtle" if chosen else "surface-hover") or "gray"))
            p.drawRoundedRect(QRectF(box), self._radius, self._radius)
        if chosen and view.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QColor(colors.get("accent") or "gray"))
            p.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), self._radius, self._radius)
        name, line = str(index.data(Qt.ItemDataRole.DisplayRole) or ""), str(index.data(LINE_ROLE) or "")
        big, small = QFont(option.font), QFont(option.font)
        big.setWeight(QFont.Weight.Medium)
        small.setPixelSize(12)
        text, muted = QColor(colors.get("text") or "gray"), QColor(colors.get("text-muted") or "gray")
        cut = Qt.TextElideMode.ElideRight
        inner = box.adjusted(12, 0, -12, 0)
        if self._under:
            half = inner.height() // 2
            for font, pen, words, area, flag in (
                (big, text, name, QRect(inner.left(), inner.top() + 5, inner.width(), half - 5), Qt.AlignmentFlag.AlignBottom),
                (small, muted, line, QRect(inner.left(), inner.top() + half, inner.width(), half - 4), Qt.AlignmentFlag.AlignTop),
            ):
                p.setFont(font)
                p.setPen(pen)
                p.drawText(area, int(flag), QFontMetrics(font).elidedText(words, cut, area.width()))
        else:
            icon = str(index.data(ICON_ROLE) or "")
            if icon:
                chrome.icon(icon, size=15).paint(p, QRect(inner.left(), inner.center().y() - 7, 15, 15))
                inner.setLeft(inner.left() + 27)
            p.setFont(big)
            p.setPen(text)
            wide = QFontMetrics(big).horizontalAdvance(name)
            p.drawText(inner, int(Qt.AlignmentFlag.AlignVCenter), name)
            rest = inner.adjusted(wide + 16, 0, 0, 0)
            p.setFont(small)
            p.setPen(muted)
            p.drawText(rest, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                       QFontMetrics(small).elidedText(line, Qt.TextElideMode.ElideMiddle, rest.width()))
        p.restore()


# -- the conversation -----------------------------------------------------------------------


class Bubble(QWidget):
    """What the teacher asked for, at the right."""

    def __init__(self, text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        self.lbl = label(text, self, "lessonBubble", wrap=True)
        self.lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl.ensurePolished()
        wide = max((self.lbl.fontMetrics().horizontalAdvance(ln) for ln in text.splitlines()), default=0)
        self.lbl.setFixedWidth(min(512, wide + 40))
        row.addWidget(self.lbl)


def stage_line(state: Any, key: str, status: str, error: str = "") -> str:
    """One step of a build in a few plain words, from what was really made."""
    if status == "failed":
        return error or "This step did not work."
    if status == "cancelled":
        return "Stopped"
    if status == "pending":
        return "Waiting"
    plan = state.plan
    mods = set(plan.selected_modules) if plan is not None else set()
    slides = len((state.deck_spec_dict or {}).get("slides", []))
    if key == "plan":
        if status == "running" or plan is None:
            return "Setting the goals and the order"
        skills = len((state.extra.get("skills") or {}).get("active") or ())
        return ", ".join([count(len(plan.objectives), "goal"), *([count(skills, "skill")] if skills else [])])
    if key == "research":
        if status == "running":
            return "Reading your files and collecting sources"
        return count(len(state.sources), "source")
    if key == "build":
        kinds = [name for mod, name in (("deck", "slides"), ("code", "code"), ("notes", "notes"), ("diagram", "a diagram"), ("poll", "a poll"))
                 if mod in mods]
        listed = " and ".join(p for p in (", ".join(kinds[:-1]), kinds[-1] if kinds else "") if p) or "your lesson"
        if status == "running":
            return f"Making {listed}"
        done = [count(slides, "slide"), *([count(len(state.code_artifacts), "code file")] if state.code_artifacts else []),
                *(["notes"] if "lesson_notes" in state.built_files else []), *(["a diagram"] if state.diagrams else []),
                *(["a poll"] if state.lesson_plan and state.lesson_plan.polls else [])]
        return ", ".join(d for d in done if d != "0 slides") or "Made"
    if status == "running":
        return "Checking the slides and files"
    report = state.validation
    found = len(getattr(report, "issues", ()) or ()) if report is not None else 0
    if report is None or not found:
        return "Structure is fine"
    ok = getattr(report, "structure_ok", True)
    return (count(found, "note") + " to read") if ok else (count(found, "thing") + " to put right")


class StageRow(QWidget):
    """One step of the build: its state, what it made, and the buttons that belong to it."""

    inspect_requested = Signal(str)
    retry_requested = Signal(str)
    offline_requested = Signal()
    _ICONS = {"done": ("check", "success"), "warning": ("check", "success"), "running": ("refresh", "accent"),
              "failed": ("alert-triangle", "error"), "cancelled": ("x-circle", "muted")}

    def __init__(self, key: str, name: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.stage_key, self.label, self.status = key, name, "pending"
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(14)
        self._pic = Mark(self)
        top.addWidget(self._pic)
        self.lbl_name = label(name, self, "rowTitle")
        self.lbl_name.setFixedWidth(70)
        top.addWidget(self.lbl_name)
        self.lbl_status = ShimmerLabel("Waiting", self)
        self.lbl_status.setObjectName("softText")
        self.lbl_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_status.setMinimumHeight(44)
        top.addWidget(self.lbl_status, 1)
        self.btn_inspect = button("View", self)
        self.btn_inspect.setAccessibleName(f"View {name}")
        self.btn_inspect.clicked.connect(lambda: self.inspect_requested.emit(self.stage_key))
        self.btn_offline = button("Finish offline", self)
        self.btn_offline.setToolTip("Make the files on this computer from the plan that is already there")
        self.btn_offline.clicked.connect(self.offline_requested.emit)
        self.btn_retry = button("Try again", self)
        self.btn_retry.setAccessibleName(f"Try {name} again")
        self.btn_retry.clicked.connect(lambda: self.retry_requested.emit(self.stage_key))
        for b in (self.btn_inspect, self.btn_offline, self.btn_retry):
            top.addWidget(b)
        col.addLayout(top)
        self.skeleton = SkeletonRevealWidget(self, rows=2)
        self.skeleton.setFixedHeight(34)
        self.skeleton.reveal(QWidget(self.skeleton))
        self.skeleton.hide()
        bars = QHBoxLayout()
        bars.setContentsMargins(100, 0, 160, 0)
        bars.addWidget(self.skeleton)
        col.addLayout(bars)
        self.set_state("pending", "Waiting")

    def set_state(self, status: str, line: str = "", *, offline: bool = False) -> None:
        self.status = status
        running = status == "running"
        self.lbl_status.set_shimmering(running)
        self.lbl_status.setText(line)
        long = status == "failed"
        self.lbl_status.setWordWrap(long)
        self.lbl_status.setToolTip(line)
        self.setAccessibleName(f"{self.label}: {line}")
        name, role = self._ICONS.get(status, ("clock", "muted"))
        self._pic.show_icon(name, role)
        over = status in ("done", "warning")
        stopped = status in ("failed", "cancelled")
        self.btn_inspect.setVisible(over)
        self.btn_retry.setVisible(stopped or (over and self.stage_key == "validate"))
        chrome.set_object_name(self.btn_retry, "primaryButton" if stopped else "plainButton")
        self.btn_offline.setVisible(status == "failed" and offline)
        self.skeleton.setVisible(running)
        if running:
            self.skeleton.show_skeleton()
        else:
            self.skeleton.reveal()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        if self.status not in ("done", "warning") or self.stage_key == "validate":
            return
        menu = QMenu(self)
        menu.addAction(f"Do {self.label} again", lambda: self.retry_requested.emit(self.stage_key))
        menu.exec(event.globalPos())


class BuildCard(QWidget):
    """The four steps of making a lesson. ``show_run`` draws one saved state of them."""

    inspect_requested = Signal(str)
    retry_requested = Signal(str)
    offline_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        self.lbl_ready = label(ai_labels.LESSON_READY, self, "bodyText", wrap=True)
        root.addWidget(self.lbl_ready)
        card = QFrame(self)
        card.setObjectName("studioCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 14, 18, 8)
        lay.setSpacing(4)
        head = QHBoxLayout()
        self.lbl_title = label("", card, "cardTitle")
        self.lbl_right = label("", card)
        head.addWidget(self.lbl_title, 1)
        head.addWidget(self.lbl_right)
        lay.addLayout(head)
        lay.addSpacing(2)
        self.stage_rows: dict[str, StageRow] = {}
        for key, name in ai_labels.STAGE_SPECS:
            row = StageRow(key, name, card)
            row.inspect_requested.connect(self.inspect_requested.emit)
            row.retry_requested.connect(self.retry_requested.emit)
            row.offline_requested.connect(self.offline_requested.emit)
            lay.addWidget(row)
            self.stage_rows[key] = row
        root.addWidget(card)
        self.lbl_after = label(ai_labels.LESSON_STOPPED_NOTE, self, wrap=True)
        root.addWidget(self.lbl_after)

    def show_run(self, run: "BuildRun", *, current: bool = True) -> None:
        """``current``: this is the lesson whose files are there, so its steps can be opened."""
        keys = list(self.stage_rows)
        for key, row in self.stage_rows.items():
            status, line = run.stages.get(key, ("pending", "Waiting"))
            row.set_state(status, line, offline=run.can_finish_offline)
            if not current:
                for b in (row.btn_inspect, row.btn_retry, row.btn_offline):
                    b.hide()
        at = run.at_step(keys)
        self.lbl_ready.setVisible(run.outcome == "done")
        self.lbl_after.setVisible(run.outcome == "failed" and run.stages.get("research", ("",))[0] == "done")
        if run.outcome == "done":
            self.lbl_title.setText(f"Made {count(run.files, 'file')}")
            self.lbl_right.setText(f"Took {time_words(run.seconds)}" if run.seconds else "")
        else:
            self.lbl_title.setText({"failed": "The build stopped", "cancelled": "You stopped the build"}.get(run.outcome, "Making your lesson"))
            self.lbl_right.setText(f"Step {at} of {len(keys)}")


class BuildRun:
    """What the build card shows, kept with the lesson so an older one still shows its own numbers."""

    def __init__(self) -> None:
        self.stages: dict[str, tuple[str, str]] = {}
        self.outcome = "running"  # "running" | "done" | "failed" | "cancelled"
        self.files = 0
        self.slides = 0
        self.seconds = 0.0
        self.day: Optional[date] = None
        self.can_finish_offline = False

    def at_step(self, keys: Sequence[str]) -> int:
        for i, key in enumerate(keys, start=1):
            if self.stages.get(key, ("pending", ""))[0] not in ("done", "warning"):
                return i
        return len(keys)

    def line(self, today: date) -> str:
        if self.outcome == "running":
            return "Building now"
        if self.outcome in ("failed", "cancelled"):
            return f"Stopped at step {self.at_step([k for k, _n in ai_labels.STAGE_SPECS])}"
        made = count(self.slides, "slide") if self.slides else count(self.files, "file")
        return f"{made}, {day_words(self.day, today)}" if self.day else made


_NUMBERS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")


TOOL_ICONS = {
    "slides": "presentation", "live_code": "play", "projector_code_output": "monitor", "whiteboard": "edit", "math_ink": "sigma",
    "poll": "bar-chart", "classroom_share": "smartphone", "complexity": "trending-up", "benchmark": "timer",
    "execution_lens": "list-checks", "notes": "notebook", "spotlight": "spotlight", "cues": "flag", "replay": "film",
    "clip_studio": "film", "lesson_pack": "download", "presenter_phone": "smartphone", "preflight": "shield-check",
}


class ToolsCard(QFrame):
    """The parts of ReplSlide that fit what was asked. Nothing opens by itself."""

    open_requested = Signal(str)

    def __init__(self, items: Sequence[tuple[str, str, str, str]], parent: Optional[QWidget] = None) -> None:
        """``items``: (id, name, why, command id)."""
        super().__init__(parent)
        self.setObjectName("studioCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 14, 8, 8)
        lay.setSpacing(2)
        n = len(items)
        number = _NUMBERS[n] if n < len(_NUMBERS) else str(n)
        self.lbl_title = label(f"{number} {'tool that fits' if n == 1 else 'tools that fit'}" if n else "No tool fits that. Try other words.",
                               self, "cardTitle")
        self.lbl_title.setContentsMargins(10, 0, 0, 2)
        lay.addWidget(self.lbl_title)
        self.open_buttons: list[QPushButton] = []
        for tool, name, why, command in items:
            row = CardRow(TOOL_ICONS.get(tool, "sparkles"), name, why, self, wrap=True)
            if command:
                b = button("Open", row)
                b.setAccessibleName(f"Open {name}")
                b.clicked.connect(lambda _c=False, c=command: self.open_requested.emit(c))
                row.row.addWidget(b)
                self.open_buttons.append(b)
            lay.addWidget(row)


# -- using a web AI account ---------------------------------------------------------------------


class _Step(QWidget):
    """A numbered step: a ring with its number (or a tick), what to do, and its buttons at the right."""

    def __init__(self, number: int, text: str, parent: QWidget) -> None:
        super().__init__(parent)
        self._number = number
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(12)
        self.ring = QLabel(self)
        self.ring.setObjectName("stepNumber")
        self.ring.setFixedSize(26, 26)
        self.ring.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tick = Mark(self.ring, "check", "success")
        self.tick.move(5, 5)
        self.row.addWidget(self.ring)
        self.lbl = label(text, self, "rowTitle")
        self.row.addWidget(self.lbl, 1)
        self.setMinimumHeight(34)
        self.set_done(False)

    def set_done(self, done: bool, text: str = "") -> None:
        self.tick.setVisible(done)
        if done:
            self.ring.setText("")
        else:
            self.ring.setText(str(self._number))
        if text:
            self.lbl.setText(text)


class WebSteps(QFrame):
    """Use your own ChatGPT, Claude or Gemini page: copy the request, paste the answer. Sends nothing."""

    build_requested = Signal(str)

    def __init__(self, request_text: Callable[[], str], on_status: Callable[[str], None], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("studioCard")
        self._request_text, self._on_status = request_text, on_status
        self._now: Any = None
        self._copied: Any = None
        self._ready = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 12, 18, 14)
        lay.setSpacing(6)
        self.step_describe = _Step(1, ai_labels.WEB_STEP_DESCRIBE, self)
        lay.addWidget(self.step_describe)
        self.lbl_privacy = label(ai_labels.WEB_REQUEST_HOLDS, self, wrap=True)
        lay.addWidget(self.lbl_privacy)

        self.step_copy = _Step(2, ai_labels.WEB_STEP_COPY, self)
        self.lbl_copied = label("", self.step_copy)
        self.btn_show = button("Show it", self.step_copy, icon="eye", kind="ghostButton")
        self.btn_show.setCheckable(True)
        self.btn_show.toggled.connect(self._show_request)
        self.btn_copy = button("Copy request", self.step_copy, kind="primaryButton")
        self.btn_copy.clicked.connect(self.copy_request)
        for w in (self.lbl_copied, self.btn_show, self.btn_copy):
            self.step_copy.row.addWidget(w)
        lay.addWidget(self.step_copy)
        self.ed_prompt = QPlainTextEdit(self)
        self.ed_prompt.setObjectName("studioText")
        self.ed_prompt.setReadOnly(True)
        self.ed_prompt.setAccessibleName("The request that is copied")
        self.ed_prompt.setFixedHeight(130)
        self.ed_prompt.hide()
        lay.addWidget(self.ed_prompt)

        self.step_open = _Step(3, ai_labels.WEB_STEP_OPEN, self)
        self.site_buttons: list[QPushButton] = []
        for name, url in CHATBOTS.items():
            b = button(f"{name}  ", self.step_open, icon="external-link", size=13)
            b.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            b.setAccessibleName(f"Open {name} in your browser")
            b.clicked.connect(lambda _c=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            self.step_open.row.addWidget(b)
            self.site_buttons.append(b)
        lay.addWidget(self.step_open)

        self.step_paste = _Step(4, ai_labels.WEB_STEP_PASTE, self)
        lay.addWidget(self.step_paste)
        self.ed_reply = QPlainTextEdit(self)
        self.ed_reply.setObjectName("studioText")
        self.ed_reply.setPlaceholderText("Paste the answer here")
        self.ed_reply.setAccessibleName("The answer you copied")
        self.ed_reply.setTabChangesFocus(True)
        self.ed_reply.setFixedHeight(72)
        self.ed_reply.textChanged.connect(self._sync)
        lay.addWidget(self.ed_reply)
        self.below_reply = QVBoxLayout()  # what was found in the answer is said here
        self.below_reply.setSpacing(6)
        lay.addLayout(self.below_reply)
        self.end_row = QHBoxLayout()
        self.end_row.addStretch(1)
        self.btn_build = button("Build the lesson", self, kind="primaryButton")
        self.btn_build.clicked.connect(lambda: self.build_requested.emit(self.ed_reply.toPlainText().strip()))
        self.end_row.addWidget(self.btn_build)
        lay.addLayout(self.end_row)
        self.set_request(None)

    def set_request(self, key: Any) -> None:
        """``key`` stands for everything the request is made from; None while nothing is described yet."""
        self._now = key
        if key is not None and self.btn_show.isChecked():
            self.ed_prompt.setPlainText(self._request_text())
        self._sync()

    def set_ready(self, ready: bool) -> None:
        """Not while a lesson is being built."""
        self._ready = ready
        self._sync()

    def copy_request(self) -> None:
        text = self._request_text()
        if not text:
            return  # the page has said why
        QGuiApplication.clipboard().setText(text)
        self._copied = self._now
        self._on_status("Request copied. Paste it on the website.")
        self._sync()

    def start_over(self) -> None:
        self._copied = None
        self.ed_reply.clear()
        self.btn_show.setChecked(False)
        self._sync()

    def _show_request(self, on: bool) -> None:
        self.btn_show.setText("Hide it" if on else "Show it")
        chrome.set_icon_name(self.btn_show, "eye-off" if on else "eye")
        if on:
            self.ed_prompt.setPlainText(self._request_text())
        self.ed_prompt.setVisible(on)

    def _sync(self) -> None:
        said = self._now is not None
        self.step_describe.set_done(said, ai_labels.WEB_STEP_DESCRIBED if said else ai_labels.WEB_STEP_DESCRIBE)
        same = said and self._copied == self._now
        changed = said and self._copied is not None and not same
        self.step_copy.set_done(same)
        self.lbl_copied.setText("Changed, copy again" if changed else "Copied" if same else "")
        chrome.set_object_name(self.lbl_copied, "attentionLine" if changed else "softText")
        if not said and self.btn_show.isChecked():
            self.btn_show.setChecked(False)
        for w in (self.step_copy, self.step_open, self.step_paste, self.ed_reply):
            w.setEnabled(said and self._ready)
        self.btn_build.setEnabled(said and self._ready and bool(self.ed_reply.toPlainText().strip()))


# -- the AI service ---------------------------------------------------------------------------------


class ServiceRow(ChoiceRow):
    """A choice with a round mark in front."""

    def __init__(self, choice: Choice, parent: Optional[QWidget] = None) -> None:
        super().__init__(choice, parent)
        self.layout().setContentsMargins(40, 6, 10, 6)
        self.tick.hide()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        colors = chrome.current_colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        ring = QRectF(12, self.height() / 2 - 8, 16, 16)
        if self.isChecked():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(colors.get("accent") or "gray"))
            p.drawEllipse(ring)
        else:
            p.setPen(QColor(colors.get("text-muted") or "gray"))
            p.drawEllipse(ring.adjusted(0.5, 0.5, -0.5, -0.5))
        p.end()


class ServicePanel(FormPopover):
    """Which AI helps, its model and key, and whether anything may be sent."""

    picked = Signal(str)

    def __init__(self, services: Sequence[Choice], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, width=384, margin=14)
        lay = self.body_layout
        lay.setSpacing(2)
        lay.addWidget(label("AI service", self.body_widget, "cardTitle"))
        lay.addSpacing(6)
        self.rows: dict[str, ServiceRow] = {}
        for s in services:
            row = ServiceRow(s, self.body_widget)
            row.clicked.connect(lambda _c=False, v=str(s.value): self.picked.emit(v))
            lay.addWidget(row)
            self.rows[str(s.value)] = row

        self.details = QWidget(self.body_widget)
        dl = QVBoxLayout(self.details)
        dl.setContentsMargins(0, 8, 0, 0)
        dl.setSpacing(6)
        self.lbl_model = label("Model", self.details)
        self.ed_model = QLineEdit(self.details)
        self.ed_model.setAccessibleName("Model")
        self.ed_model.setPlaceholderText("The usual one")
        self.lbl_address = label("Address", self.details)
        self.ed_endpoint = QLineEdit(self.details)
        self.ed_endpoint.setAccessibleName("Address")
        self.ed_endpoint.setPlaceholderText("The usual one")
        self.lbl_key = label("Key, kept safe by Windows", self.details)
        self.ed_key = QLineEdit(self.details)
        self.ed_key.setAccessibleName("Key")
        self.ed_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.after_model = QVBoxLayout()  # models found on this computer go here
        for w in (self.lbl_model, self.ed_model):
            dl.addWidget(w)
        dl.addLayout(self.after_model)
        for w in (self.lbl_address, self.ed_endpoint, self.lbl_key, self.ed_key):
            dl.addWidget(w)
        keys = QHBoxLayout()
        keys.setSpacing(6)
        self.btn_save = button("Save key", self.details)
        self.btn_test = button("Test", self.details)
        self.btn_remove = button("Remove", self.details, kind="ghostButton")
        for b in (self.btn_save, self.btn_test, self.btn_remove):
            keys.addWidget(b)
        keys.addStretch(1)
        dl.addLayout(keys)
        self.lbl_said = label("", self.details, wrap=True)
        self.lbl_said.hide()
        dl.addWidget(self.lbl_said)
        allow = QHBoxLayout()
        allow.setContentsMargins(4, 8, 0, 2)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(label("Allow online AI", self.details, "rowTitle"))
        words.addWidget(label("Asks you every time before sending", self.details))
        allow.addLayout(words, 1)
        self.chk_allow = Switch(self.details)
        self.chk_allow.setAccessibleName("Allow online AI")
        self.chk_allow.setAccessibleDescription("Asks you every time before sending")
        allow.addWidget(self.chk_allow)
        dl.addLayout(allow)
        lay.addWidget(self.details)
        self.end = QVBoxLayout()  # ways to connect the teacher's own assistant go here
        lay.addLayout(self.end)

    def show_service(self, service: str, *, keyed: bool, has_key: bool, own_address: bool) -> None:
        for value, row in self.rows.items():
            row.setChecked(value == service)
        self.details.setVisible(service != "local_offline")
        for w in (self.lbl_address, self.ed_endpoint):
            w.setVisible(own_address)
        for w in (self.lbl_key, self.ed_key, self.btn_save):
            w.setVisible(keyed)
        self.btn_remove.setVisible(keyed and has_key)
        self.ed_key.setPlaceholderText("Saved" if has_key else "Paste it here")
        if self.isVisible():
            self.refit()

    def say(self, text: str) -> None:
        self.lbl_said.setText(text)
        self.lbl_said.setVisible(bool(text))
        if self.isVisible():
            self.refit()


# -- before anything is sent -----------------------------------------------------------------------------


class SendCheck(DialogShell):
    """What leaves this computer, where it goes, and the exact message. "Don't send" is the safe choice."""

    def __init__(self, manifest: TransmissionManifest, service: str, *, here: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(f"Send this to {service}?", "", parent=parent)
        where = f"{manifest.destination_host}, on this computer" if here else manifest.destination_host
        self.set_purpose(f"It goes to {where}. You are asked every time.")
        self.setFixedWidth(540)
        card = QFrame(self)
        card.setObjectName("cardSurface")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(8)
        self.lines: list[str] = []
        for icon, role, text in self._what(manifest):
            row = QHBoxLayout()
            row.setSpacing(12)
            row.addWidget(Mark(card, icon, role))
            row.addWidget(label(text, card, "bodyText", wrap=True), 1)
            lay.addLayout(row)
            self.lines.append(text)
        self.body.addWidget(card)
        self.body.addWidget(label("The exact message", self))
        self.ed_message = QPlainTextEdit(self)
        self.ed_message.setObjectName("studioText")
        self.ed_message.setReadOnly(True)
        self.ed_message.setTabChangesFocus(True)
        self.ed_message.setAccessibleName("The exact message")
        self.ed_message.setPlainText(shown_before_sending(manifest))
        self.ed_message.setFixedHeight(130)
        self.body.addWidget(self.ed_message)
        self.buttons.addStretch(1)
        self.btn_keep = self.add_button("Don't send", "plainButton")
        self.btn_send = self.add_button("Send", "primaryButton")
        self.btn_send.setAutoDefault(False)
        self.btn_keep.setAutoDefault(True)
        self.btn_keep.setDefault(True)
        self.btn_keep.clicked.connect(self.reject)
        self.btn_send.clicked.connect(self.accept)
        self.btn_keep.setFocus()
        self.fit_height()

    @staticmethod
    def _what(m: TransmissionManifest) -> list[tuple[str, str, str]]:
        usual = {"teacher request text": "Your request", "lesson settings (audience, level, duration, approach, language)": "Your lesson choices"}
        said = [usual.get(c, c[:1].upper() + c[1:]) for c in m.data_categories if c != "excerpts of attached files"]
        if said[:2] == ["Your request", "Your lesson choices"]:
            said[:2] = ["Your request and lesson choices"]
        said += [f"Short parts of {name}" for name in m.file_names]
        rows = [("alert-triangle", "warning", s) if "leaves this computer" in s else ("check", "success", s) for s in said]
        return rows + [("x", "muted", "No whole files, and nothing else from your project")]

    def agreed(self) -> bool:
        return self.exec() == QDialog.DialogCode.Accepted


# -- what was made -------------------------------------------------------------------------------------------


class SlidePicture(QWidget):
    """A quick drawing of a planned slide in its own colours. PowerPoint draws the real one."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._slide: Mapping[str, Any] = {}
        self._theme: Mapping[str, Any] = {}
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip("A quick drawing. PowerPoint may place things a little differently.")

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(318, 179)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.setFixedHeight(self.width() * 9 // 16)

    def set_slide(self, slide: Mapping[str, Any], theme: Mapping[str, Any]) -> None:
        self._slide, self._theme = slide, theme
        self.setAccessibleName(f"Slide: {slide.get('title', '')}")
        self.update()

    def _colour(self, key: str, other: str) -> QColor:
        c = QColor("#" + str(self._theme.get(key) or "").lstrip("#"))
        return c if c.isValid() else QColor(chrome.current_colors().get(other) or "gray")

    def paintEvent(self, _event) -> None:  # noqa: N802
        s, w = self._slide, float(self.width())
        h = w * 9 / 16
        unit = h / 100
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._colour("bg_hex", "surface"))
        p.drawRoundedRect(QRectF(0, 0, w, h), 8, 8)
        ink, quiet, accent = self._colour("text_hex", "text"), self._colour("muted_hex", "text-muted"), self._colour("accent_hex", "accent")
        left, right = 6 * unit, w - 6 * unit

        def write(text: str, box: QRectF, size: float, colour: QColor, *, bold: bool = False, mono: bool = False, wrap: bool = True) -> float:
            font = QFont(str(self._theme.get("code_font" if mono else "body_font") or self.font().family()))
            font.setPixelSize(max(6, round(size * unit)))
            font.setBold(bold)
            p.setFont(font)
            p.setPen(colour)
            flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop) | (int(Qt.TextFlag.TextWordWrap) if wrap else 0)
            return p.drawText(box, flags, text).height()

        title, first = str(s.get("title") or ""), s.get("layout") == "title"
        top = 34 * unit if first else 8 * unit
        top += write(title, QRectF(left, top, right - left, 40 * unit), 11 if first else 8.5, ink, bold=True) + 3 * unit
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(QRectF(left, top, 14 * unit, 1.2 * unit), 0.6 * unit, 0.6 * unit)
        top += 5 * unit
        if s.get("subtitle"):
            top += write(str(s["subtitle"]), QRectF(left, top, right - left, 30 * unit), 5.5, quiet) + 3 * unit
        code = s.get("code_blocks") or []
        shapes = s.get("shapes") or []
        columns = [[str(b) for b in s.get("bullets") or []], [str(b) for b in s.get("right_bullets") or []]]
        if (code or shapes or s.get("table") or s.get("chart")) and columns[0]:
            columns[1] = []
        half = (right - left) / 2
        two = bool(columns[1]) or (bool(columns[0]) and bool(code or shapes))
        for n, words in enumerate(columns):
            x, y, wide = left + n * half, top, (half if two else right - left) - 6 * unit
            for b in words:
                if y > h - 8 * unit:
                    break
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(accent)
                p.drawEllipse(QRectF(x, y + 2.4 * unit, 1.6 * unit, 1.6 * unit))
                y += write(b, QRectF(x + 4 * unit, y, wide, h - y - 4 * unit), 5, ink) + 2 * unit
        x = left + half if columns[0] else left
        area = QRectF(x, top, right - x, max(0.0, h - top - 7 * unit))
        if code:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._colour("code_bg_hex", "surface-sunken"))
            p.drawRoundedRect(area, 2 * unit, 2 * unit)
            p.save()
            p.setClipRect(area)
            write(str(code[0].get("code") or code[0].get("text") or ""), area.adjusted(3 * unit, 3 * unit, 0, 0), 4, ink, mono=True, wrap=False)
            p.restore()
        elif shapes:
            self._draw_shapes(p, area, shapes, accent, ink, write)
        p.end()

    def _draw_shapes(self, p: QPainter, area: QRectF, shapes: Sequence[Mapping[str, Any]], accent: QColor, ink: QColor, write) -> None:
        """Only that there is a diagram, with its words; the exact drawing is in the file."""
        said = [str(x.get("text") or x.get("label") or "") for x in shapes]
        said = [t for t in said if t][:6]
        if not said:
            return
        gap = 3.0
        tall = min(area.height() / len(said) - gap, 30.0)
        for i, text in enumerate(said):
            box = QRectF(area.left(), area.top() + i * (tall + gap), area.width(), tall)
            soft = QColor(accent)
            soft.setAlpha(40)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(soft)
            p.drawRoundedRect(box, 4, 4)
            write(text, box.adjusted(6, 2, -4, 0), 4.4, ink, wrap=False)


class ResultRow:
    def __init__(self, key: str, icon: str, name: str, line: str, text: str) -> None:
        self.key, self.icon, self.name, self.line, self.text = key, icon, name, line, text


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:20000]
    except OSError:
        return f"{path.name} is not there any more."


def result_rows(state: Any) -> list[ResultRow]:
    """What was made, a few rows in plain names instead of a list of keys and paths."""
    files = {k: Path(str(v)) for k, v in state.built_files.items()}
    rows: list[ResultRow] = []
    slides = (state.deck_spec_dict or {}).get("slides", [])
    if "pptx" in files:
        words = "\n".join(f"{i}. {s.get('title', '')}" for i, s in enumerate(slides, start=1))
        missing = "" if files["pptx"].is_file() else ", not there any more"
        rows.append(ResultRow("pptx", "presentation", "Slides", f"{files['pptx'].name}, {count(len(slides), 'slide')}{missing}", f"Slides:\n{words}"))
    text_kinds = {".md", ".txt", ".json", ".py", ".c", ".cpp", ".h", ".js", ".java", ".html", ".csv", ".svg"}

    def group(key: str, icon: str, name: str, wanted: Callable[[str], bool]) -> None:
        paths = [p for k, p in files.items() if wanted(k)]
        if not paths:
            return
        text = "\n\n".join((f"{p.name}\n\n" if len(paths) > 1 else "") + (_read(p) if p.suffix.lower() in text_kinds else str(p)) for p in paths)
        rows.append(ResultRow(key, icon, name, ", ".join(p.name for p in paths) if len(paths) < 3 else count(len(paths), "file"), text))

    group("code", "code", "Code", lambda k: k.startswith("code"))
    group("lesson_notes", "book-open", "Lesson plan", lambda k: k == "lesson_notes")
    polls = list(state.lesson_plan.polls) if state.lesson_plan else []
    if "poll_spec" in files:
        said = "\n\n".join("\n".join([q.question, *(f"  {chr(65 + i)}. {o}" for i, o in enumerate(q.options))]) for q in polls)
        rows.append(ResultRow("poll_spec", "bar-chart", "Poll", count(len(polls), "question"), said or _read(files["poll_spec"])))
    group("more", "layers", "More files", lambda k: k not in ("pptx", "lesson_notes", "poll_spec") and not k.startswith("code"))
    return rows


class ResultsPane(QWidget):
    """The files of the newest lesson: look at them, approve them, use them."""

    closed = Signal()
    approve_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("studioPane")
        self.setMinimumWidth(320)
        self._rows: list[ResultRow] = []
        self._slides: Sequence[Mapping[str, Any]] = ()
        self._theme: Mapping[str, Any] = {}
        self._at = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        head = QHBoxLayout()
        self.lbl_title = label(ai_labels.RESULTS_TITLE, self, "cardTitle")
        head.addWidget(self.lbl_title, 1)
        self.btn_close = chrome.tool_button(self, icon="x", tip="Close results")
        self.btn_close.clicked.connect(self.closed.emit)
        head.addWidget(self.btn_close)
        lay.addLayout(head)
        self.lbl_empty = label(ai_labels.RESULTS_EMPTY, self, wrap=True)
        lay.addWidget(self.lbl_empty)
        self.list = QListWidget(self)
        self.list.setObjectName("cardList")
        self.list.setAccessibleName("What was made")
        self.list.setItemDelegate(RoundRows(self.list, height=38, radius=18, under=False))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._show_row)
        lay.addWidget(self.list)

        self.picture_box = QWidget(self)
        pl = QVBoxLayout(self.picture_box)
        pl.setContentsMargins(22, 4, 22, 0)
        pl.setSpacing(6)
        self.picture = SlidePicture(self.picture_box)
        pl.addWidget(self.picture)
        nav = QHBoxLayout()
        nav.addStretch(1)
        self.btn_before = chrome.tool_button(self.picture_box, icon="chevron-left", tip="Slide before")
        self.lbl_slide = label("", self.picture_box)
        self.btn_after = chrome.tool_button(self.picture_box, icon="chevron-right", tip="Next slide")
        self.btn_before.clicked.connect(lambda: self.show_slide(self._at - 1))
        self.btn_after.clicked.connect(lambda: self.show_slide(self._at + 1))
        for w in (self.btn_before, self.lbl_slide, self.btn_after):
            nav.addWidget(w)
        nav.addStretch(1)
        pl.addLayout(nav)
        lay.addWidget(self.picture_box)
        self.text = QPlainTextEdit(self)
        self.text.setObjectName("studioText")
        self.text.setReadOnly(True)
        self.text.setAccessibleName("What is in it")
        lay.addWidget(self.text, 1)
        self.gap = QWidget(self)
        lay.addWidget(self.gap, 1)

        self.checks = QFrame(self)
        self.checks.setObjectName("cardSurface")
        cl = QGridLayout(self.checks)
        cl.setContentsMargins(12, 10, 10, 10)
        cl.setHorizontalSpacing(10)
        cl.setColumnStretch(1, 1)
        self._pics = (Mark(self.checks), Mark(self.checks))
        self.lbl_structure = label("", self.checks, "rowTitle", wrap=True)
        self.lbl_content = label("", self.checks, "rowTitle", wrap=True)
        self.btn_approve = button(ai_labels.APPROVE_CONTENT_LABEL, self.checks)
        self.btn_approve.clicked.connect(self.approve_requested.emit)
        cl.addWidget(self._pics[0], 0, 0)
        cl.addWidget(self.lbl_structure, 0, 1, 1, 2)
        cl.addWidget(self._pics[1], 1, 0)
        cl.addWidget(self.lbl_content, 1, 1)
        cl.addWidget(self.btn_approve, 1, 2)
        lay.addWidget(self.checks)

        self.btn_use = button(ai_labels.HANDOFF_ATTACH_DECK, self, kind="primaryButton")
        lay.addWidget(self.btn_use)
        grid = QGridLayout()
        grid.setSpacing(8)
        self.btn_poll = button(ai_labels.HANDOFF_START_POLL, self)
        self.btn_race = button(ai_labels.HANDOFF_COMPLEXITY, self)
        self.btn_diagram = button(ai_labels.HANDOFF_EXPORT_DIAGRAM, self)
        self.btn_pack = button(ai_labels.HANDOFF_PACKAGER, self)
        for i, b in enumerate((self.btn_poll, self.btn_race, self.btn_diagram, self.btn_pack)):
            grid.addWidget(b, i // 2, i % 2)
        lay.addLayout(grid)
        self.show_state(None)

    def show_state(self, state: Any, structure: str = "", content: str = "", *, sound: bool = True, approved: bool = False) -> None:
        keep = self.current_key()
        self._rows = result_rows(state) if state is not None else []
        spec = (state.deck_spec_dict or {}) if state is not None else {}
        self._slides, self._theme = spec.get("slides", []), spec.get("theme", {})
        title = state.lesson_plan.title if state is not None and state.lesson_plan is not None else ""
        self.lbl_title.setToolTip(title)
        self.list.blockSignals(True)
        self.list.clear()
        for r in self._rows:
            item = QListWidgetItem(r.name)
            item.setData(Qt.ItemDataRole.UserRole, r.key)
            item.setData(LINE_ROLE, r.line)
            item.setData(ICON_ROLE, r.icon)
            item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, r.line)
            item.setToolTip(r.line)
            self.list.addItem(item)
        self.list.setFixedHeight(38 * len(self._rows) + 2)
        self.list.blockSignals(False)
        made = bool(self._rows)
        self.lbl_empty.setVisible(not made)
        for w in (self.list, self.checks):
            w.setVisible(made)
        self.lbl_structure.setText(structure.partition(" (")[0])
        self.lbl_structure.setToolTip(structure)
        self.lbl_content.setText(content)
        self.btn_approve.setText(ai_labels.REVOKE_APPROVAL_LABEL if approved else ai_labels.APPROVE_CONTENT_LABEL)
        for pic, (icon, role) in zip(self._pics, (("check", "success") if sound else ("alert-triangle", "warning"),
                                                  ("check", "success") if approved else ("eye", "warning"))):
            pic.show_icon(icon, role)
        at = next((i for i, r in enumerate(self._rows) if r.key == keep), 0)
        if made:
            self.list.setCurrentRow(at)
        self._show_row(at if made else -1)

    def current_key(self) -> str:
        i = self.list.currentRow()
        return self._rows[i].key if 0 <= i < len(self._rows) else ""

    def _show_row(self, i: int) -> None:
        row = self._rows[i] if 0 <= i < len(self._rows) else None
        self.lbl_title.setText(ai_labels.RESULTS_TITLE)
        self.text.setPlainText(row.text if row else "")
        pictures = row is not None and row.key == "pptx" and bool(self._slides)
        self.picture_box.setVisible(pictures)
        self.gap.setVisible(pictures or row is None)
        self.text.setVisible(row is not None and not pictures)
        if pictures:
            self.show_slide(min(self._at, len(self._slides) - 1))
        self.list.viewport().update()

    def show_text(self, title: str, text: str) -> None:
        """One step of the build in words."""
        self.list.blockSignals(True)
        self.list.setCurrentRow(-1)
        self.list.blockSignals(False)
        self.lbl_title.setText(title)
        self.text.setPlainText(text)
        self.picture_box.hide()
        self.gap.hide()
        self.lbl_empty.hide()
        self.text.show()
        self.list.viewport().update()

    def show_slide(self, i: int) -> None:
        if not self._slides:
            return
        self._at = max(0, min(i, len(self._slides) - 1))
        self.picture.set_slide(self._slides[self._at], self._theme)
        self.lbl_slide.setText(f"Slide {self._at + 1} of {len(self._slides)}")
        self.btn_before.setEnabled(self._at > 0)
        self.btn_after.setEnabled(self._at < len(self._slides) - 1)


def stage_report(state: Any, key: str) -> tuple[str, str]:
    """What one step made, in words (the title and the text)."""
    names = dict(ai_labels.STAGE_SPECS)
    lines: list[str] = []
    if key == "plan" and state.plan is not None:
        plan = state.plan
        lines = [plan.title, f"{int(plan.estimated_duration_min)} minutes", "", "Goals"]
        lines += [f"  {i}. {o.statement}" for i, o in enumerate(plan.objectives, start=1)]
        lines += ["", "Will make", *(f"  {m.replace('_', ' ')}" for m in plan.selected_modules)]
        active = (state.extra.get("skills") or {}).get("active") or ()
        if active:
            lines += ["", "Skills used", *(f"  {a.get('name', '')}: {'; '.join(a.get('reasons') or ()) or 'always on'}" for a in active)]
        if plan.missing_questions:
            lines += ["", "Worth deciding", *(f"  {getattr(q, 'question', q)}" for q in plan.missing_questions)]
    elif key == "research":
        for s in state.sources:
            lines += [s.title, "  " + ", ".join(p for p in (s.author_or_institution, getattr(s, "url", "")) if p)]
            if s.summary:
                lines.append(f"  {s.summary}")
        if state.claims:
            lines += ["", "To check before you teach it", *(f"  {c.claim}" for c in state.claims)]
    elif key == "build":
        lines = [f"{r.name}: {r.line}" for r in result_rows(state)]
    elif key == "validate" and state.validation is not None:
        issues = list(getattr(state.validation, "issues", ()) or ())
        lines = [f"- {i.message}" for i in issues] or ["Nothing to put right."]
    return names.get(key, key), "\n".join(lines).strip() or "Nothing here yet."
