"""Modal and non-modal dialogs for ReplSlide."""
from __future__ import annotations

from ui.dialogs.extensions_dialog import ExtensionsDialog
from ui.dialogs.help_dialogs import (
    AboutLicensesDialog,
    DiagnosticReportDialog,
    EnvironmentDetailsDialog,
    HelpShortcutsDialog,
    SelectToolchainDialog,
)
from ui.dialogs.new_project_wizard import NewProjectDialog
from ui.dialogs.settings_dialog import SettingsDialog
from ui.dialogs.starting_dialogs import FirstRunNoticeDialog, RecoveryDialog
from ui.dialogs.system_dialogs import (
    BenchmarkDialog,
    CompareDialog,
    FindInProjectDialog,
    ToastBanner,
)

__all__ = [
    "AboutLicensesDialog",
    "BenchmarkDialog",
    "CompareDialog",
    "DiagnosticReportDialog",
    "EnvironmentDetailsDialog",
    "ExtensionsDialog",
    "FindInProjectDialog",
    "FirstRunNoticeDialog",
    "HelpShortcutsDialog",
    "NewProjectDialog",
    "RecoveryDialog",
    "SelectToolchainDialog",
    "SettingsDialog",
    "ToastBanner",
]
