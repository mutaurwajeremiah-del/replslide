"""Skill Studio: see, switch on/off, tune, edit, create and import AI Studio skills.

Bundled skills are read-only; editing one makes the teacher's own copy in the skills folder
(``%APPDATA%/ReplSlide/skills``), which then takes priority. "Reset to Bundled" sets that copy
aside (moved to ``_removed/``, never deleted). Settings and on/off switches are saved without
copying anything.
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from application.ai_studio.router import _modules_for_intent, classify_intent
from application.ai_studio.skill_orchestrator import select_skills
from application.ai_studio.skills import SkillLibrary, SkillPackage

_ORIGIN = {"bundled": "built in", "customized": "your copy", "user": "your skill"}


class SkillStudioDialog(QDialog):
    def __init__(
        self,
        library: SkillLibrary,
        *,
        confirm: Optional[Callable[[str, str], bool]] = None,
        open_folder: Optional[Callable[[Path], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Skill Studio")
        self.resize(980, 660)
        self._lib = library
        self._confirm = confirm or self._ask
        self._open_folder = open_folder or (lambda p: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))))
        self._current: Optional[str] = None
        self._filling = False

        root = QVBoxLayout(self)
        intro = QLabel(
            "Skills tell AI Studio how to design slides, teach, assess and check its work. Untick a skill to turn it off. "
            "Built-in skills are read-only: saving an edit makes your own copy, which you can reset at any time.",
            self,
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        split = QSplitter(Qt.Orientation.Horizontal, self)
        left = QWidget(split)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.list_skills = QListWidget(left)
        self.list_skills.currentItemChanged.connect(self._on_select)
        self.list_skills.itemChanged.connect(self._on_toggle)
        ll.addWidget(self.list_skills, 1)
        self.lbl_problems = QLabel("", left)
        self.lbl_problems.setWordWrap(True)
        self.lbl_problems.setObjectName("warningText")
        ll.addWidget(self.lbl_problems)
        row = QHBoxLayout()
        self.btn_new = QPushButton("New Skill…", left)
        self.btn_new.clicked.connect(self._new_skill)
        self.btn_import = QPushButton("Import Folder…", left)
        self.btn_import.clicked.connect(self._import_skill)
        self.btn_reload = QPushButton("Reload", left)
        self.btn_reload.setToolTip("Read the skill folders again (after editing files outside the app)")
        self.btn_reload.clicked.connect(self._reload)
        for b in (self.btn_new, self.btn_import, self.btn_reload):
            row.addWidget(b)
        ll.addLayout(row)

        right = QWidget(split)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel("", right)
        self.lbl_title.setObjectName("sectionTitle")
        rl.addWidget(self.lbl_title)
        self.tabs = QTabWidget(right)
        rl.addWidget(self.tabs, 1)

        self.txt_overview = QTextBrowser(right)
        self.txt_overview.setOpenExternalLinks(True)
        self.tabs.addTab(self.txt_overview, "Overview")

        w_ins = QWidget(right)
        il = QVBoxLayout(w_ins)
        self.ed_instructions = QPlainTextEdit(w_ins)
        il.addWidget(self.ed_instructions, 1)
        self.btn_save_instructions = QPushButton("Save Instructions", w_ins)
        self.btn_save_instructions.clicked.connect(self._save_instructions)
        il.addWidget(self.btn_save_instructions, 0, Qt.AlignmentFlag.AlignRight)
        self.tabs.addTab(w_ins, "Instructions")

        self.w_settings = QWidget(right)
        sl = QVBoxLayout(self.w_settings)
        self.form_settings = QFormLayout()
        sl.addLayout(self.form_settings)
        sl.addStretch(1)
        self.btn_reset_settings = QPushButton("Reset Settings to Defaults", self.w_settings)
        self.btn_reset_settings.clicked.connect(self._reset_settings)
        sl.addWidget(self.btn_reset_settings, 0, Qt.AlignmentFlag.AlignRight)
        self.tabs.addTab(self.w_settings, "Settings")

        w_files = QWidget(right)
        fl = QHBoxLayout(w_files)
        self.list_files = QListWidget(w_files)
        self.list_files.currentItemChanged.connect(self._on_file)
        self.txt_file = QPlainTextEdit(w_files)
        self.txt_file.setReadOnly(True)
        fl.addWidget(self.list_files, 1)
        fl.addWidget(self.txt_file, 2)
        self.tabs.addTab(w_files, "Files")

        w_man = QWidget(right)
        ml = QVBoxLayout(w_man)
        self.ed_manifest = QPlainTextEdit(w_man)
        ml.addWidget(self.ed_manifest, 1)
        self.btn_save_manifest = QPushButton("Save Manifest", w_man)
        self.btn_save_manifest.clicked.connect(self._save_manifest)
        ml.addWidget(self.btn_save_manifest, 0, Qt.AlignmentFlag.AlignRight)
        self.tabs.addTab(w_man, "Manifest")

        act = QHBoxLayout()
        self.btn_reset = QPushButton("Reset to Built-in", right)
        self.btn_reset.clicked.connect(self._reset_to_bundled)
        self.btn_remove = QPushButton("Remove My Skill", right)
        self.btn_remove.clicked.connect(self._remove)
        self.btn_folder = QPushButton("Open Folder", right)
        self.btn_folder.clicked.connect(lambda: self._current_pkg() and self._open_folder(self._current_pkg().folder))
        for b in (self.btn_reset, self.btn_remove, self.btn_folder):
            act.addWidget(b)
        act.addStretch(1)
        rl.addLayout(act)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        root.addWidget(split, 1)

        tr = QHBoxLayout()
        tr.addWidget(QLabel("Try a request:", self))
        self.ed_try = QLineEdit(self)
        self.ed_try.setPlaceholderText("e.g. A 50-minute lecture on recursion with a poll and an editable PPTX")
        self.ed_try.returnPressed.connect(self._try_request)
        tr.addWidget(self.ed_try, 1)
        self.btn_try = QPushButton("Show Skills", self)
        self.btn_try.clicked.connect(self._try_request)
        tr.addWidget(self.btn_try)
        root.addLayout(tr)
        self.txt_try = QPlainTextEdit(self)
        self.txt_try.setReadOnly(True)
        self.txt_try.setMaximumHeight(110)
        root.addWidget(self.txt_try)

        self.lbl_status = QLabel("", self)
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        root.addWidget(btns)
        self._fill_list()

    # -- helpers ---------------------------------------------------------------------------

    def _ask(self, title: str, text: str) -> bool:
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def _current_pkg(self) -> Optional[SkillPackage]:
        return self._lib.get(self._current) if self._current else None

    def _fill_list(self, select: Optional[str] = None) -> None:
        self._filling = True
        try:
            keep = select or self._current
            self.list_skills.clear()
            row_to_select = 0
            for i, pkg in enumerate(self._lib.packages()):
                it = QListWidgetItem(f"{pkg.name}  ·  {pkg.manifest.stage}  ·  {_ORIGIN.get(pkg.origin, pkg.origin)}")
                it.setData(Qt.ItemDataRole.UserRole, pkg.id)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if self._lib.is_enabled(pkg.id) else Qt.CheckState.Unchecked)
                it.setToolTip(pkg.manifest.description)
                self.list_skills.addItem(it)
                if pkg.id == keep:
                    row_to_select = i
            probs = self._lib.problems
            self.lbl_problems.setText(
                ("Not loaded: " + "; ".join(f"{Path(p.folder).name} ({p.message})" for p in probs)) if probs else ""
            )
        finally:
            self._filling = False
        if self.list_skills.count():
            self.list_skills.setCurrentRow(row_to_select)
            self._on_select(self.list_skills.currentItem(), None)

    def item_for(self, skill_id: str) -> Optional[QListWidgetItem]:
        for i in range(self.list_skills.count()):
            it = self.list_skills.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == skill_id:
                return it
        return None

    def select_skill(self, skill_id: str) -> None:
        it = self.item_for(skill_id)
        if it is not None:
            self.list_skills.setCurrentItem(it)

    # -- list ------------------------------------------------------------------------------

    def _on_toggle(self, item: QListWidgetItem) -> None:
        if self._filling or item is None:
            return
        sid = item.data(Qt.ItemDataRole.UserRole)
        on = item.checkState() == Qt.CheckState.Checked
        self._lib.set_enabled(sid, on)
        self.lbl_status.setText(f"{self._lib.get(sid).name} turned {'on' if on else 'off'}.")

    def _on_select(self, item: Optional[QListWidgetItem], _prev) -> None:
        if item is None:
            return
        self._current = item.data(Qt.ItemDataRole.UserRole)
        pkg = self._current_pkg()
        if pkg is None:
            return
        self.lbl_title.setText(f"{pkg.name}  (v{pkg.manifest.version}, {_ORIGIN.get(pkg.origin, pkg.origin)})")
        self.txt_overview.setHtml(self._overview_html(pkg))
        self.ed_instructions.setPlainText(pkg.instructions)
        self.ed_manifest.setPlainText(json.dumps(pkg.manifest.to_dict(), indent=2, ensure_ascii=False))
        self._fill_settings(pkg)
        self.list_files.clear()
        self.txt_file.clear()
        for kind in ("references", "schemas", "templates", "examples"):
            for f in pkg.files(kind):
                it = QListWidgetItem(f"{kind}/{f.relative_to(pkg.folder / kind).as_posix()}")
                it.setData(Qt.ItemDataRole.UserRole, str(f))
                self.list_files.addItem(it)
        self.btn_reset.setEnabled(pkg.origin == "customized")
        self.btn_remove.setEnabled(pkg.origin == "user")

    def _overview_html(self, pkg: SkillPackage) -> str:
        m = pkg.manifest
        e = html.escape

        def lst(items) -> str:
            return ", ".join(e(str(x)) for x in items) or "<i>none</i>"

        rows = [
            ("What it does", e(m.description)),
            ("Runs when", lst(t.replace("module:", "plan includes ").replace("_", " ") for t in m.activation_triggers)),
            ("Also when the request says", lst(m.activation_keywords)),
            ("Pipeline stage", e(m.stage)),
            ("Needs skills", lst(self._lib.get(d).name if self._lib.get(d) else d for d in m.dependencies)),
            ("Reads", lst(m.inputs)),
            ("Produces", lst(m.outputs)),
            ("Checks it runs", lst(m.validators)),
            ("Tools", lst(m.required_tools) + (" (optional: " + lst(m.optional_tools) + ")" if m.optional_tools else "")),
            ("Sends data out", "yes, with your consent: " + e(str(m.extra.get("transmission_note", ""))) if m.external_transmission else "no"),
            ("Licence", e(m.license) + " — " + e(m.attribution)),
            ("Folder", e(str(pkg.folder))),
        ]
        out = ["<table cellspacing='4'>"] + [f"<tr><td valign='top'><b>{k}</b></td><td>{v}</td></tr>" for k, v in rows] + ["</table>"]
        if m.provenance:
            out.append("<p><b>Outside work studied</b> (ideas only, nothing copied unless stated):</p><ul>")
            for pv in m.provenance:
                lic = e(str(pv.get("license", "")))
                ok = "checked" if pv.get("license_verified") else "<b>not checked</b>"
                out.append(
                    f"<li><a href='{e(str(pv.get('url', '')))}'>{e(str(pv.get('url', '')))}</a> @ {e(str(pv.get('commit', ''))[:7])} — "
                    f"{lic} ({ok}). {e(str(pv.get('use', '')))}</li>"
                )
            out.append("</ul>")
        if pkg.brief:
            out.append(f"<p><b>Sent to an AI provider (only online, after consent):</b><br>{e(pkg.brief)}</p>")
        if pkg.warnings:
            out.append("<p><b>Warnings:</b> " + e("; ".join(pkg.warnings)) + "</p>")
        return "".join(out)

    # -- settings --------------------------------------------------------------------------

    def _fill_settings(self, pkg: SkillPackage) -> None:
        while self.form_settings.rowCount():
            self.form_settings.removeRow(0)
        values = self._lib.settings_for(pkg.id)
        self.setting_widgets: Dict[str, QWidget] = {}
        if not pkg.manifest.settings:
            self.form_settings.addRow(QLabel("This skill has no settings.", self.w_settings))
        for s in pkg.manifest.settings:
            v = values.get(s.key, s.default)
            if s.type == "bool":
                w: QWidget = QCheckBox(self.w_settings)
                w.setChecked(bool(v))
                w.toggled.connect(lambda on, k=s.key: self._set(k, on))
            elif s.type == "int":
                w = QSpinBox(self.w_settings)
                w.setRange(int(s.minimum if s.minimum is not None else -10**6), int(s.maximum if s.maximum is not None else 10**6))
                w.setValue(int(v))
                w.valueChanged.connect(lambda x, k=s.key: self._set(k, x))
            elif s.type == "float":
                w = QDoubleSpinBox(self.w_settings)
                w.setDecimals(3)
                w.setSingleStep(0.05)
                w.setRange(float(s.minimum if s.minimum is not None else -1e6), float(s.maximum if s.maximum is not None else 1e6))
                w.setValue(float(v))
                w.valueChanged.connect(lambda x, k=s.key: self._set(k, x))
            elif s.type == "choice":
                w = QComboBox(self.w_settings)
                for c in s.choices:
                    w.addItem(c, c)
                w.setCurrentIndex(max(0, w.findData(v)))
                w.currentIndexChanged.connect(lambda _i, k=s.key, box=w: self._set(k, box.currentData()))
            else:
                w = QLineEdit(str(v), self.w_settings)
                w.editingFinished.connect(lambda k=s.key, box=w: self._set(k, box.text()))
            if s.help:
                w.setToolTip(s.help)
            self.setting_widgets[s.key] = w
            self.form_settings.addRow(s.label + ":", w)

    def _set(self, key: str, value: Any) -> None:
        if self._current:
            v = self._lib.set_setting(self._current, key, value)
            self.lbl_status.setText(f"Saved: {key} = {v}")

    def _reset_settings(self) -> None:
        pkg = self._current_pkg()
        if pkg is None:
            return
        self._lib.reset_settings(pkg.id)
        self._fill_settings(pkg)
        self.lbl_status.setText(f"{pkg.name}: settings back to defaults.")

    # -- files -----------------------------------------------------------------------------

    def _on_file(self, item: Optional[QListWidgetItem], _prev) -> None:
        if item is None:
            return
        try:
            self.txt_file.setPlainText(Path(item.data(Qt.ItemDataRole.UserRole)).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            self.txt_file.setPlainText(f"(cannot show this file: {exc})")

    # -- editing ---------------------------------------------------------------------------

    def _save_instructions(self) -> None:
        pkg = self._current_pkg()
        if pkg is None:
            return
        try:
            path = self._lib.save_instructions(pkg.id, self.ed_instructions.toPlainText())
        except (ValueError, OSError, RuntimeError) as exc:
            self.lbl_status.setText(f"Not saved: {exc}")
            return
        self._fill_list(pkg.id)
        self.lbl_status.setText(f"Saved {path}.")

    def _save_manifest(self) -> None:
        pkg = self._current_pkg()
        if pkg is None:
            return
        try:
            path = self._lib.save_manifest(pkg.id, self.ed_manifest.toPlainText())
        except (ValueError, OSError, RuntimeError) as exc:
            self.lbl_status.setText(f"Not saved: {exc}")
            return
        self._fill_list(pkg.id)
        self.lbl_status.setText(f"Saved {path}.")

    def _reset_to_bundled(self) -> None:
        pkg = self._current_pkg()
        if pkg is None or pkg.origin != "customized":
            return
        if not self._confirm("Reset to Built-in", f"Stop using your copy of {pkg.name}? Your copy is moved to the _removed folder, not deleted."):
            return
        moved = self._lib.reset_to_bundled(pkg.id)
        self._fill_list(pkg.id)
        self.lbl_status.setText(f"{pkg.name} uses the built-in version again. Your copy is in {moved}.")

    def _remove(self) -> None:
        pkg = self._current_pkg()
        if pkg is None or pkg.origin != "user":
            return
        if not self._confirm("Remove Skill", f"Remove {pkg.name}? Its folder is moved to _removed, not deleted."):
            return
        moved = self._lib.remove_user_skill(pkg.id)
        self._current = None
        self._fill_list()
        self.lbl_status.setText(f"Removed. The folder is in {moved}.")

    def _new_skill(self) -> None:
        name, ok = QInputDialog.getText(self, "New Skill", "Name of your skill (for example 'Department notation'):")
        if not ok or not name.strip():
            return
        self.create_skill(name)

    def create_skill(self, name: str) -> Optional[SkillPackage]:
        folder = "-".join("".join(c if c.isalnum() else " " for c in name.lower()).split())[:48] or "my-skill"
        try:
            pkg = self._lib.create_skill(folder, name)
        except (ValueError, OSError, RuntimeError) as exc:
            self.lbl_status.setText(f"Not created: {exc}")
            return None
        self._fill_list(pkg.id)
        self.tabs.setCurrentIndex(1)
        self.lbl_status.setText(f"Created {pkg.folder}. Write your rules under 'Brief for the AI' and save.")
        return pkg

    def _import_skill(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose a skill folder (with SKILL.md and manifest.json)")
        if d:
            self.import_folder(Path(d))

    def import_folder(self, folder: Path) -> Optional[SkillPackage]:
        try:
            pkg = self._lib.import_skill(folder)
        except (ValueError, OSError, RuntimeError) as exc:
            self.lbl_status.setText(f"Not imported: {exc}")
            return None
        self._fill_list(pkg.id)
        self.lbl_status.setText(f"Imported {pkg.name}.")
        return pkg

    def _reload(self) -> None:
        self._lib.reload()
        self._fill_list()
        self.lbl_status.setText("Skill folders read again.")

    # -- preview ---------------------------------------------------------------------------

    def _try_request(self) -> None:
        text = self.ed_try.text().strip()
        if not text:
            return
        intent = classify_intent(text)
        modules = _modules_for_intent(intent, text)
        sel = select_skills(self._lib, intent.value, modules, text)
        lines = [f"Request kind: {intent.value.replace('_', ' ')}; plan: {', '.join(modules)}"]
        lines += [f"{i}. " + ln for i, ln in enumerate(sel.summary_lines(), start=1)] or ["No skill matches this request."]
        self.txt_try.setPlainText("\n".join(lines))
