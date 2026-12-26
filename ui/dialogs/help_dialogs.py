"""Help, About, Machine readiness, Problem report, and Compiler and Python (v2.9.1)."""
from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional, Sequence, Tuple

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from contracts.commands import COMMAND_TABLE
from contracts.errors import AppError
from contracts.view_states import EnvironmentViewState, RuntimeEnv, plain_version
from core.atomicio import atomic_write_text
from ui import chrome
from ui.labels.shell import COMMAND_HELP
from ui.widgets.card_rows import CardRow, RowCard
from ui.widgets.controls import SearchField
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.scroll_card import ScrollCard
from ui.widgets.shortcut_list import ShortcutList

_APP_ICON = Path(__file__).resolve().parents[2] / "resources" / "app.ico"
_MOST_USED = ("present.start", "run.run", "view.command_palette", "annot.spotlight_toggle", "file.save")


def group_heading(text: str, parent: QWidget) -> QLabel:
    lbl = QLabel(text, parent)
    lbl.setObjectName("groupHeading")
    return lbl


def field(text: str, control: QWidget, parent: QWidget) -> QVBoxLayout:
    """A small name with its box under it."""
    col = QVBoxLayout()
    col.setSpacing(6)
    lbl = group_heading(text, parent)
    lbl.setBuddy(control)
    col.addWidget(lbl)
    col.addWidget(control)
    return col


class HelpShortcutsDialog(DialogShell):
    """Every command with its keys and what it does. The ones used most in class come first."""

    change_requested = Signal()

    def __init__(self, overrides: Optional[Mapping[str, str]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__("Help", "Find a command or its shortcut.", parent=parent)
        self.setModal(True)
        self.resize(620, 442)
        self.filter_edit = SearchField(self)
        self.filter_edit.setPlaceholderText("Try \u201cspotlight\u201d or \u201crun\u201d")
        self.filter_edit.setAccessibleName("Find a command or its shortcut")
        self.filter_edit.textChanged.connect(self._show)
        self.body.addWidget(self.filter_edit)
        self.lbl_group = group_heading("", self)
        self.body.addWidget(self.lbl_group)
        self.list = ShortcutList(self)
        mine = dict(overrides or {})
        self.list.show_keys({c.id: mine.get(c.id, c.shortcut or "") for c in COMMAND_TABLE})
        self.list.currentItemChanged.connect(lambda *_a: self._explain())
        self.body.addWidget(self.list, 1)
        self.lbl_what = QLabel("", self)
        self.lbl_what.setObjectName("softText")
        self.lbl_what.setWordWrap(True)
        self.body.addWidget(self.lbl_what)
        self.btn_all = self.add_button("All commands", "ghostButton")
        self.btn_all.setCheckable(True)
        self.btn_all.toggled.connect(self._show)
        self.btn_change = self.add_button("Change shortcuts", "ghostButton")
        self.btn_change.clicked.connect(lambda: (self.accept(), self.change_requested.emit()))
        self.buttons.addStretch(1)
        self.add_button("Close").clicked.connect(self.accept)
        self._show()

    def _show(self, *_args) -> None:
        typed = self.filter_edit.text().strip()
        few = not typed and not self.btn_all.isChecked()
        found = self.list.narrow(typed, only=_MOST_USED if few else ())
        self.lbl_group.setText("Used most in class" if few else "All commands" if not typed
                               else f"{found} command{'' if found == 1 else 's'} found" if found else "No command matches that")
        self._explain()

    def _explain(self) -> None:
        command_id = self.list.current_id()
        if not command_id and self.filter_edit.text().strip() and self.list.shown_ids():
            command_id = self.list.shown_ids()[0]
        what = COMMAND_HELP.get(command_id, "")
        self.lbl_what.setText(f"{self.list.name(command_id)}: {what}." if what else "")
        self.lbl_what.setVisible(bool(what))


class AboutLicensesDialog(DialogShell):
    """The version, and whose work the app is built on."""

    updates_requested = Signal()

    _PARTS = (
        ("layers", "PySide6 and Qt 6", "LGPL v3", "https://doc.qt.io/qtforpython-6/licenses.html"),
        ("image", "Lucide icons", "ISC licence", "https://lucide.dev/license"),
        ("cpu", "pywin32 and Send2Trash", "PSF and BSD licences", "https://pypi.org/project/pywin32/"),
    )

    def __init__(self, app_version: str, third_party_text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__("About", parent=parent)
        self.setModal(True)
        self.resize(480, 402)
        self.open_url = lambda url: QDesktopServices.openUrl(QUrl(url))

        head = QHBoxLayout()
        head.setSpacing(16)
        logo = QLabel(self)
        logo.setPixmap(QIcon(str(_APP_ICON)).pixmap(QSize(56, 56)))
        logo.setAccessibleName("ReplSlide")
        head.addWidget(logo)
        said = QVBoxLayout()
        said.setSpacing(2)
        name = QLabel("ReplSlide", self)
        name.setObjectName("sectionTitle")
        said.addWidget(name)
        for text in (f"Version {app_version}", "Works offline. MIT licence."):
            lbl = QLabel(text, self)
            lbl.setObjectName("softText")
            said.addWidget(lbl)
        head.addLayout(said, 1)
        self.body.addLayout(head)

        self.card = RowCard(self)
        for icon, title, line, url in self._PARTS:
            row = CardRow(icon, title, line, self.card)
            go = QToolButton(row)
            go.setObjectName("iconButton")
            go.setAccessibleName(f"Open the page of {title}")
            go.setToolTip(url)
            chrome.bind_icon(go, "external-link", size=15)
            go.clicked.connect(lambda _c=False, u=url: self.open_url(u))
            row.row.addWidget(go)
            self.card.add_row(row)
        self.body.addWidget(self.card)

        self.lic_box = QTextEdit(self)
        self.lic_box.setReadOnly(True)
        self.lic_box.setAccessibleName("All licences")
        if third_party_text:
            self.lic_box.setMarkdown(third_party_text.replace("`", ""))  # code marks only add a second font
        else:
            self.lic_box.setPlainText(
                "ReplSlide: MIT License.\n\n"
                "PySide6 and Qt 6: GNU Lesser General Public License v3 (LGPLv3), used as unmodified shared libraries.\n"
                "Lucide icons: ISC License, and MIT License for the icons that come from Feather.\n"
                "pywin32: PSF License. Send2Trash: BSD License.\n"
                "Ideas and the snippet format: microsoft/vscode (MIT), storytold/deckcraft (MIT or Apache-2.0), geovens/gInk (MIT).\n\n"
                "The full texts are in THIRD_PARTY_NOTICES.md beside the program.")
        self.lic_box.hide()
        self.body.addWidget(self.lic_box, 1)
        self.body.addStretch(0)

        self.btn_all = self.add_button("All licences", "ghostButton")
        self.btn_all.clicked.connect(self._show_all)
        self.btn_updates = self.add_button("Check for updates", "ghostButton")
        self.btn_updates.clicked.connect(lambda: (self.accept(), self.updates_requested.emit()))
        self.buttons.addStretch(1)
        self.add_button("Close").clicked.connect(self.accept)

    def _show_all(self) -> None:
        all_of_it = self.lic_box.isHidden()
        self.lic_box.setVisible(all_of_it)
        self.card.setVisible(not all_of_it)
        self.btn_all.setText("Back" if all_of_it else "All licences")


class EnvironmentDetailsDialog(DialogShell):
    """What was found on this PC, one row for each thing, and what to do about a missing one."""

    reprobe_requested = Signal()

    def __init__(self, env: EnvironmentViewState, parent: Optional[QWidget] = None) -> None:
        super().__init__("Machine readiness", "What ReplSlide found on this PC.", parent=parent)
        self.setModal(True)
        self.resize(560, 444)
        self._math: list[str] = []
        self.cards = ScrollCard("What was found", self)
        self.body.addWidget(self.cards, 1)
        self.btn_copy = self.add_button("Copy report", "ghostButton")
        self.btn_copy.clicked.connect(self._copy)
        self.buttons.addStretch(1)
        self.btn_again = self.add_button("Check again")
        self.btn_again.clicked.connect(self.reprobe_requested.emit)
        self.add_button("Close").clicked.connect(self.accept)
        self.set_environment(env)

    def set_environment(self, env: EnvironmentViewState) -> None:
        self._env = env
        self._fill()

    def set_math_lines(self, lines: list[str]) -> None:
        """What is known about R, LaTeX and the Python maths libraries (looked for in the background)."""
        self._math = list(lines)
        self._fill()

    def _add(self, icon: str, title: str, line: str, state: str, how: str = "") -> None:
        kind, tone = {"Ready": ("chipSuccess", "success"), "Missing": ("chipWarning", "warning")}.get(state, ("chip", ""))
        row = CardRow(icon, title, line, self.cards.card, tone=tone, wrap=True)
        chip = chrome.chip(row, state, kind)
        chip.setAccessibleName(f"{title}: {state}")
        row.row.addWidget(chip)
        if how:
            btn = QPushButton("How to", row)
            btn.setAutoDefault(False)
            btn.setCheckable(True)
            btn.setAccessibleName(f"How to get {title}")
            btn.toggled.connect(lambda on: row.lbl_line.setText(how if on else line))
            row.row.addWidget(btn)
        self.cards.add_row(row)

    def _fill(self) -> None:
        env = self._env
        self.cards.clear()
        pp, py, cc, lo = env.powerpoint, env.python, env.c_compiler, env.libreoffice
        self._add("presentation", "Microsoft PowerPoint", "Live slides and animations work" if pp.found
                  else "Slides are shown as pictures or text without it", "Ready" if pp.found else "Missing",
                  "" if pp.found else "Install Microsoft PowerPoint, then press Check again. LibreOffice also works, without animations.")
        self._add("file-code", f"Python {py.version}".strip(), py.path if py.found else "Needed to run Python files",
                  "Ready" if py.found else "Missing",
                  "" if py.found else "Install Python 3 from python.org and tick \u201cAdd python.exe to PATH\u201d, then press Check again.")
        self._add("cpu", f"{cc.name.upper()} {plain_version(cc.version)}".strip() if cc.found else "C and C++ compiler",
                  cc.path if cc.found else "Install GCC, Clang or MSVC to run C", "Ready" if cc.found else "Missing",
                  "" if cc.found else "Install MinGW-w64 GCC, LLVM Clang or the Microsoft C++ Build Tools, then press Check again.")
        for name, tool, how in (("Java", env.jdk, "Install a JDK, for example Temurin, then press Check again."),
                                ("Node.js", env.node, "Install Node.js from nodejs.org, then press Check again.")):
            if tool is None:
                self._add("server", name, "Checked when you open a file that needs it", "Not checked")
            else:
                self._add("server", f"{name} {tool.version}".strip(), tool.path or tool.note, "Ready" if tool.found else "Missing",
                          "" if tool.found else how)
        self._add("book-open", f"LibreOffice {lo.version}".strip(), "Optional, for slides without PowerPoint", "Ready" if lo.found else "Optional")
        for title, line, found in _math_rows(self._math):
            self._add("sigma", title, line, "Ready" if found else "Optional")

    def report_text(self) -> str:
        """Everything on the window as plain text, to send to whoever looks after the PC."""
        env = self._env

        def found(item, name: str = "") -> str:
            return f"found {name} {item.version}".replace("  ", " ").rstrip() if item.found else "not found"

        def later(tool: Optional[RuntimeEnv]) -> str:
            return "not checked yet" if tool is None else found(tool) if tool.found else tool.note or "not found"

        lines = [
            "ReplSlide, machine readiness", "",
            f"Microsoft PowerPoint: {found(env.powerpoint)}", *([f"  {env.powerpoint.note}"] if env.powerpoint.note else []),
            f"Python: {found(env.python)}", *([f"  {env.python.path}"] if env.python.path else []),
            f"C and C++ compiler: {found(env.c_compiler, env.c_compiler.name)}", *([f"  {env.c_compiler.path}"] if env.c_compiler.path else []),
            f"Java: {later(env.jdk)}", f"Node.js: {later(env.node)}",
            f"LibreOffice: {found(env.libreoffice)}",
            f"PDF slides: {'can be shown' if env.qtpdf_available else 'cannot be shown'}",
        ]
        return "\n".join(lines + (["", *self._math] if self._math else []))

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.report_text())
        self.btn_copy.setText("Copied")


def _math_rows(lines: Sequence[str]) -> list[tuple[str, str, bool]]:
    """The maths report's blocks as (name, line, found)."""
    rows: list[tuple[str, str, bool]] = []
    for raw in lines:
        name, colon, said = raw.partition(":")
        if raw.startswith("===") or not colon:
            if raw and not raw.startswith("===") and not rows:
                rows.append(("Maths tools", raw, False))
            continue
        said = said.strip()
        if raw.startswith("Tip"):
            rows.append(("Tip", said, False))
        elif raw.startswith("Last checked"):
            continue
        elif raw.startswith(" "):
            if rows and name.strip() in ("Packages", "Note", "Executable"):
                title, line, ok = rows[-1]
                rows[-1] = (title, f"{line}. {said}" if line else said, ok)
        else:
            ok = said.startswith("Found (")
            rows.append((name.strip(), said[7:-1] if ok else said, ok))
    return rows


class DiagnosticReportDialog(DialogShell):
    """The problem report, to look at before it is copied or saved (R-096)."""

    def __init__(self, report_markdown: str, parent: Optional[QWidget] = None) -> None:
        super().__init__("Problem report", "Your name, folders and keys have been removed. Check it before you share it.", parent=parent)
        self.setModal(True)
        self.resize(560, 420)
        self._report = report_markdown
        self.viewer = QPlainTextEdit(self)
        self.viewer.setObjectName("reportText")
        self.viewer.document().setDocumentMargin(10)
        self.viewer.setReadOnly(True)
        self.viewer.setPlainText(report_markdown)
        self.viewer.setAccessibleName("Problem report")
        self.body.addWidget(self.viewer, 1)
        self.btn_save = self.add_button("Save as file", "ghostButton")
        self.btn_save.clicked.connect(self._save)
        self.lbl_copied = QLabel("", self)
        self.lbl_copied.setObjectName("softText")
        self.buttons.addWidget(self.lbl_copied)
        self.buttons.addStretch(1)
        self.add_button("Close", "ghostButton").clicked.connect(self.accept)
        self.btn_copy = self.add_button("Copy report", "primaryButton")
        self.btn_copy.clicked.connect(self._copy)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self._report)
        self.lbl_copied.setText("Copied")

    def _save(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(self, "Save the problem report", "replslide_report.md", "Text (*.md *.txt)")
        if not dest:
            return
        try:
            atomic_write_text(Path(dest), self._report, encoding="utf-8")
        except AppError as exc:
            QMessageBox.warning(self, "The report was not saved", exc.info.safe_message)
            return
        self.lbl_copied.setText("Saved")


class SelectToolchainDialog(DialogShell):
    """Which Python and which compiler run the code of this project."""

    def __init__(
        self,
        *,
        python_options: Sequence[Tuple[str, str]],
        compiler_options: Sequence[Tuple[str, str]],
        current_python: str,
        current_compiler: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Compiler and Python", "Leave these on Automatic unless a course needs a set version.", parent=parent)
        self.setModal(True)
        self.resize(460, 310)
        self.py_combo = self._menu("Python", python_options, current_python)
        self.cc_combo = self._menu("C and C++ compiler", compiler_options, current_compiler)
        self.body.addStretch(1)
        self.buttons.addStretch(1)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.add_button("Use these", "primaryButton").clicked.connect(self.accept)

    def _menu(self, name: str, options: Sequence[Tuple[str, str]], current: str) -> QComboBox:
        box = QComboBox(self)
        box.setAccessibleName(name)
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for label, value in options:
            box.addItem(label, value)
            box.setItemData(box.count() - 1, str(value), Qt.ItemDataRole.ToolTipRole)
        box.setCurrentIndex(max(0, box.findData(current)))
        self.body.addLayout(field(name, box, self))
        return box

    @property
    def selected_python(self) -> str:
        return str(self.py_combo.currentData() or "auto")

    @property
    def selected_compiler(self) -> str:
        return str(self.cc_combo.currentData() or "auto")
