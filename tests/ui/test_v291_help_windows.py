"""v2.9.1 stage 7: Help, About, Machine readiness, Problem report, Compiler and Python, Updates,
Extensions and Language services, as drawn."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QTableWidget, QTreeWidget

from contracts.view_states import CompilerEnv, EnvironmentViewState, EnvItem, PythonEnv, RuntimeEnv
from ui.widgets.controls import Switch
from ui.widgets.dialog_shell import DialogShell


def _pump(n: int = 4) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _words(w) -> str:
    return "\n".join(x.text() for x in w.findChildren(QLabel) if x.isVisibleTo(w))


def _button(w, text: str) -> QPushButton:
    return next(b for b in w.findChildren(QPushButton) if b.text() == text)


@pytest.fixture
def show(app):
    opened = []

    def _show(dlg):
        opened.append(dlg)
        dlg.setModal(False)
        dlg.show()
        _pump()
        return dlg

    yield _show
    for dlg in opened:
        dlg.close()
        dlg.deleteLater()
    _pump()


# -- Help ----------------------------------------------------------------------------------------

def test_help_starts_with_what_is_used_most_in_class(show) -> None:
    from ui.dialogs.help_dialogs import HelpShortcutsDialog

    dlg = show(HelpShortcutsDialog({}))
    assert isinstance(dlg, DialogShell) and not dlg.findChildren(QTableWidget)
    assert dlg.lbl_title.text() == "Help" and dlg.lbl_group.text() == "Used most in class"
    assert dlg.list.shown_ids() == ["present.start", "run.run", "view.command_palette", "annot.spotlight_toggle", "file.save"]
    dlg.btn_all.click()
    assert len(dlg.list.shown_ids()) > 100 and dlg.lbl_group.text() == "All commands"


def test_help_finds_a_command_and_says_what_it_does(show) -> None:
    from ui.dialogs.help_dialogs import HelpShortcutsDialog

    dlg = show(HelpShortcutsDialog({"file.save": "Ctrl+Alt+S"}))
    dlg.filter_edit.setText("moving bars")
    assert dlg.list.shown_ids() == ["tools.visualizer"]
    assert "moving bars" in dlg.lbl_what.text() and dlg.lbl_what.isVisible()
    dlg.filter_edit.setText("ctrl+alt+s")
    assert "file.save" in dlg.list.shown_ids(), "the teacher's own keys count"
    dlg.filter_edit.setText("zzzz")
    assert dlg.list.shown_ids() == [] and "No command" in dlg.lbl_group.text()


def test_help_leads_to_the_shortcuts_window(show) -> None:
    from ui.dialogs.help_dialogs import HelpShortcutsDialog

    dlg = show(HelpShortcutsDialog({}))
    asked = []
    dlg.change_requested.connect(lambda: asked.append(1))
    dlg.btn_change.click()
    assert asked == [1] and not dlg.isVisible()


# -- About ---------------------------------------------------------------------------------------

def test_about_names_the_parts_and_opens_their_pages(show) -> None:
    from ui.dialogs.help_dialogs import AboutLicensesDialog

    dlg = show(AboutLicensesDialog("9.9.9", "# Notices\n\n**Package:** `PySide6`\n"))
    said = _words(dlg)
    for text in ("About", "ReplSlide", "Version 9.9.9", "Works offline. MIT licence.", "PySide6 and Qt 6", "Lucide icons", "pywin32 and Send2Trash"):
        assert text in said, text
    opened, asked = [], []
    dlg.open_url = opened.append
    from PySide6.QtWidgets import QToolButton

    for go in dlg.findChildren(QToolButton):
        if go.accessibleName().startswith("Open the page of"):
            go.click()
    assert len(opened) == 3 and all(u.startswith("https://") for u in opened)
    assert dlg.lic_box.isHidden()
    dlg.btn_all.click()
    assert dlg.lic_box.isVisible() and "Notices" in dlg.lic_box.toPlainText() and dlg.btn_all.text() == "Back"
    dlg.btn_all.click()
    assert dlg.lic_box.isHidden() and dlg.card.isVisible()
    dlg.updates_requested.connect(lambda: asked.append(1))
    dlg.btn_updates.click()
    assert asked == [1]


# -- Machine readiness ---------------------------------------------------------------------------

ENV = EnvironmentViewState(
    powerpoint=EnvItem(found=True, version="16.0"),
    python=PythonEnv(found=True, version="3.13.9", path="C:/Python313/python.exe"),
    c_compiler=CompilerEnv(),
    libreoffice=EnvItem(),
    jdk=RuntimeEnv(found=False, note="Not found on this PC"),
)


def _states(dlg) -> dict[str, str]:
    return {row.lbl_title.text(): next(c.text() for c in row.findChildren(QLabel) if c.objectName().startswith("chip"))
            for row in dlg.cards.rows}


def test_readiness_is_a_row_for_each_thing_with_what_to_do(show) -> None:
    from ui.dialogs.help_dialogs import EnvironmentDetailsDialog

    dlg = show(EnvironmentDetailsDialog(ENV))
    assert dlg.lbl_title.text() == "Machine readiness"
    states = _states(dlg)
    assert states["Microsoft PowerPoint"] == "Ready" and states["Python 3.13.9"] == "Ready"
    assert states["C and C++ compiler"] == "Missing" and states["Java"] == "Missing"
    assert states["Node.js"] == "Not checked" and states["LibreOffice"] == "Optional"
    row = next(r for r in dlg.cards.rows if r.lbl_title.text() == "C and C++ compiler")
    _button(row, "How to").click()
    assert "Check again" in row.lbl_line.text() and "GCC" in row.lbl_line.text()


def test_readiness_report_holds_everything_as_text(show) -> None:
    from ui.dialogs.help_dialogs import EnvironmentDetailsDialog

    dlg = show(EnvironmentDetailsDialog(ENV))
    dlg.set_math_lines(["=== Maths tools ===", "", "R (statistics)       : Found (R 4.6.2)", "  Executable         : C:/R/Rscript.exe", "",
                        "LaTeX                : Not found", "Tip: Use the other Python"])
    states = _states(dlg)
    assert states["R (statistics)"] == "Ready" and states["LaTeX"] == "Optional"
    text = dlg.report_text()
    for part in ("PowerPoint: found 16.0", "C:/Python313/python.exe", "Node.js: not checked yet", "Rscript.exe", "PDF slides"):
        assert part in text, part
    dlg.btn_copy.click()
    assert QGuiApplication.clipboard().text() == text and dlg.btn_copy.text() == "Copied"
    asked = []
    dlg.reprobe_requested.connect(lambda: asked.append(1))
    dlg.btn_again.click()
    assert asked == [1]


# -- Problem report, Compiler and Python ---------------------------------------------------------

def test_problem_report_can_be_copied_or_saved(show, tmp_path, monkeypatch) -> None:
    from ui.dialogs import help_dialogs
    from ui.dialogs.help_dialogs import DiagnosticReportDialog

    dlg = show(DiagnosticReportDialog("# Report\nall fine\n"))
    assert dlg.lbl_title.text() == "Problem report" and "have been removed" in dlg.lbl_purpose.text()
    dlg.btn_copy.click()
    assert QGuiApplication.clipboard().text() == "# Report\nall fine\n" and dlg.lbl_copied.text() == "Copied"
    dest = tmp_path / "r.md"
    monkeypatch.setattr(help_dialogs.QFileDialog, "getSaveFileName", lambda *a, **k: (str(dest), ""))
    dlg.btn_save.click()
    assert dest.read_text(encoding="utf-8") == "# Report\nall fine\n" and dlg.lbl_copied.text() == "Saved"
    monkeypatch.setattr(help_dialogs.QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    dlg.btn_save.click()  # Cancel changes nothing


def test_compiler_and_python_give_back_what_was_chosen(show) -> None:
    from ui.dialogs.help_dialogs import SelectToolchainDialog

    dlg = show(SelectToolchainDialog(
        python_options=[("Automatic (3.13.9)", "auto"), ("Python 3.12", "C:/p312/python.exe")],
        compiler_options=[("Automatic (GCC 14.2)", "auto")], current_python="C:/p312/python.exe", current_compiler="gone"))
    assert dlg.lbl_title.text() == "Compiler and Python"
    assert dlg.selected_python == "C:/p312/python.exe" and dlg.selected_compiler == "auto"
    _button(dlg, "Use these").click()
    assert dlg.result() == 1


def test_automatic_says_which_one_it_means(shared_win) -> None:
    py, cc = shared_win.controller.toolchain_choices()
    assert py[0][1] == cc[0][1] == "auto" and py[0][0].startswith("Automatic") and cc[0][0].startswith("Automatic")
    assert "—" not in "".join(label for label, _v in (*py, *cc))


# -- Updates -------------------------------------------------------------------------------------

class _Settings(dict):
    def set(self, key, value):
        self[key] = value


def test_a_compiler_is_named_by_its_number_alone() -> None:
    from contracts.view_states import plain_version

    assert plain_version("gcc.EXE (MinGW-W64 x86_64-ucrt-posix-seh, built by Someone, r3) 14.2.0") == "14.2.0"
    assert plain_version("14.2.0") == "14.2.0" and plain_version("19") == "19" and plain_version("") == ""


def test_updates_say_how_it_stands_in_one_line(show) -> None:
    from domain.updates import UpdateCheckResult
    from ui.dialogs.update_dialog import SETTING, UpdateDialog

    opened, settings = [], _Settings()
    dlg = show(UpdateDialog(settings, "2.9.1", opened.append))
    assert dlg.lbl_title.text() == "Updates" and "2.9.1" in _words(dlg)
    dlg.show_result(UpdateCheckResult("up_to_date", "ReplSlide is up to date."))
    assert dlg.lbl_result.text() == "You have the newest version" and "checked just now" in dlg.lbl_line.text()
    assert isinstance(dlg.chk_auto, Switch) and not dlg.chk_auto.isChecked()
    dlg.chk_auto.click()
    assert settings[SETTING] is True
    dlg.btn_news.click()
    assert opened and opened[0].endswith("/releases")
    dlg.show_result(UpdateCheckResult("offline", "Could not reach GitHub. Check the internet connection."))
    assert "internet" in dlg.lbl_result.text() + dlg.lbl_line.text()


# -- Extensions and Language services ------------------------------------------------------------

def test_extensions_are_rows_with_a_switch(show, shared_win) -> None:
    from ui.dialogs.extensions_dialog import ExtensionsDialog

    service, changed = shared_win.controller.extensions, []
    dlg = show(ExtensionsDialog(service, on_extensions_changed=lambda: changed.append(1)))
    items = service.items()
    assert dlg.lbl_title.text() == "Extensions" and not dlg.findChildren(QTableWidget) and len(dlg.rows) == len(items)
    first = items[0]
    sw = dlg.rows[first.id].switch
    assert isinstance(sw, Switch) and sw.isChecked() == first.enabled and first.name in sw.accessibleName()
    try:
        sw.click()
        assert next(i for i in service.items() if i.id == first.id).enabled is (not first.enabled) and changed == [1]
    finally:
        service.set_enabled(first.id, first.enabled)


def test_a_pack_of_my_own_can_be_removed_and_a_broken_one_says_why(show, tmp_path) -> None:
    from application.extension_service import ExtensionService
    from ui.dialogs.extensions_dialog import ExtensionsDialog

    (tmp_path / "loops.code-snippets").write_text('{"For": {"prefix": "fr", "body": ["for x in y:"], "scope": "python"}}', encoding="utf-8")
    service = ExtensionService(extensions_dir=tmp_path)
    dlg = show(ExtensionsDialog(service))
    mine = next(i for i in service.items() if not i.builtin)
    assert dlg.rows[mine.id].btn_remove is not None
    assert all(dlg.rows[i.id].btn_remove is None for i in service.items() if i.builtin)
    dlg.confirm = lambda *_a: False
    dlg.rows[mine.id].btn_remove.click()
    assert mine.id in dlg.rows
    dlg.confirm = lambda *_a: True
    dlg.rows[mine.id].btn_remove.click()
    assert mine.id not in dlg.rows and not list(tmp_path.glob("*.code-snippets"))


def test_language_services_are_two_switches_and_what_was_found(show, shared_win) -> None:
    from ui.language_services_ui import LanguageServicesDialog

    dlg = show(LanguageServicesDialog(shared_win.controller, shared_win))
    said = _words(dlg)
    for text in ("Language services", "Use installed language tools", "Suggest completions from them", "Found on this PC"):
        assert text in said, text
    assert not dlg.findChildren(QTreeWidget) and isinstance(dlg.chk_enabled, Switch)
    assert [r.lbl_title.text() for r in dlg.cards.rows][-1] == "Python"
