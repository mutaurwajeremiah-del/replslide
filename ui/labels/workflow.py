"""Shared user-facing labels for everyday workflow controls."""
from __future__ import annotations

from collections import Counter

from contracts.enums import DiagnosticCategory
from contracts.view_states import ProblemsViewState


STATUS_NO_PROBLEMS = "No problems"
STATUS_ERROR = "error"
STATUS_ERRORS = "errors"
STATUS_WARNING = "warning"
STATUS_WARNINGS = "warnings"
STATUS_REFERENCE_DIFFERENCE = "difference"
STATUS_REFERENCE_DIFFERENCES = "differences"
STATUS_OTHER_PROBLEM = "other problem"
STATUS_OTHER_PROBLEMS = "other problems"
STATUS_COUNT_FORMAT = "{count} {label}"
STATUS_PART_SEPARATOR = " · "
STATUS_GROUP_SEPARATOR = " | "
STATUS_TOOLTIP_TEMPLATE = (
    "Open Problems panel\n\n"
    "Compiler errors: {errors}\n"
    "Warnings: {warnings}\n"
    "Reference differences: {reference_differences}\n"
    "Other problems: {other}"
)

PROBLEM_SECTION_ERRORS_WARNINGS = "Errors & warnings"
PROBLEM_SECTION_REFERENCE_DIFFERENCES = "Reference differences"
PROBLEM_SECTION_RUN_RESULTS = "Run results"
PROBLEM_SECTION_LABELS = (
    PROBLEM_SECTION_ERRORS_WARNINGS,
    PROBLEM_SECTION_REFERENCE_DIFFERENCES,
    PROBLEM_SECTION_RUN_RESULTS,
)
PROBLEM_QUICK_FILTERS = {"all": "All", "errors": "Errors", "differences": "Differences"}
PROBLEM_SECTION_COUNT_FORMAT = "{label} ({count})"
PROBLEM_SECTION_TOGGLE_NAME_FORMAT = "Show or hide {label}"
PROBLEM_FILE_COUNT_FORMAT = "{name} ({count})"
PROBLEM_LINE_FORMAT = "line {line}"

EXPLORER_FILTER_PLACEHOLDER = "Filter files"
EXPLORER_FILTER_ACCESSIBLE_NAME = "Filter project files"
EXPLORER_RECENT_SECTION = "Recent"

READY_TO_PRESENT_LABEL = "Ready to present"
READY_TO_PRESENT_ONE_CHECK = "1 thing to check"
READY_TO_PRESENT_MANY_CHECKS = "{count} things to check"
READY_TO_PRESENT_ACCESSIBLE_NAME = "Open presentation readiness checks"
READY_TO_PRESENT_TOOLTIP = "Review the projector, slides, compiler, project files, and unsaved files."
READY_TO_PRESENT_DIALOG_TITLE = "Ready to present"
READY_TO_PRESENT_DIALOG_HINT = "You can still present with things left to check."
READY_TO_PRESENT_ALL_READY = "Everything is ready."
READY_PRESENT_NOW = "Present now"
READY_CLOSE = "Close"
READY_PROJECTOR_ROW = "Projector"
READY_SLIDES_ROW = "Slides"
READY_COMPILER_ROW = "Compiler and Python"
READY_PROJECT_FILES_ROW = "Project files"
READY_UNSAVED_FILES_ROW = "Unsaved files"
READY_ROW_READY = "Ready"
READY_ROW_CHECK = "Check"
READY_ROW_FIX = "Fix"
READY_ROW_ACCESSIBLE_FORMAT = "{title}: {status}"
READY_PROJECTOR_NONE = "No display was detected."
READY_PROJECTOR_NOT_FOUND_FORMAT = "No second screen found. This one is {name}, {width} × {height}."
READY_PROJECTOR_FOUND_FORMAT = "{name}: {width} × {height}."
READY_PROJECTOR_NOT_SELECTED_FORMAT = (
    "{name}, {width} × {height}. Settings keep the show on this screen."
)
READY_PROJECT_NO_FOLDER = "No project folder is open."
READY_PROJECT_FOLDER_MISSING = "The project folder is not available."
READY_PROJECT_FOLDER_EMPTY = "The project folder has no files yet."
READY_PROJECT_FILES_PRESENT = "Project files are present."
READY_NO_COMPILER_NEEDED = "There is no code in this lesson yet."
READY_NO_UNSAVED_FILES = "No unsaved files."
READY_ONE_UNSAVED_FILE = "1 file has unsaved changes."
READY_MANY_UNSAVED_FILES = "{count} files have unsaved changes."

IMAGE_PREVIOUS = "Previous"
IMAGE_NEXT = "Next"
IMAGE_PREVIOUS_ACCESSIBLE_NAME = "Show previous project image"
IMAGE_NEXT_ACCESSIBLE_NAME = "Show next project image"
IMAGE_PREVIOUS_TOOLTIP = "Show the previous image in this project"
IMAGE_NEXT_TOOLTIP = "Show the next image in this project"
IMAGE_SIZE_FORMAT = "{width} × {height} px"
IMAGE_SIZE_ACCESSIBLE_NAME = "Image size in pixels"
IMAGE_SHOW_ANNOTATIONS = "Show annotations"
IMAGE_PROJECTED_LABEL = "Projected"
IMAGE_PROJECTED_TOOLTIP = "This image is on the Stage."
IMAGE_TEMP_SLIDE_LABEL_FORMAT = "{name} (temporary slide)"


def problem_summary_counts(state: ProblemsViewState) -> tuple[int, int, int, int]:
    """Return active compiler errors, warnings, reference differences, and other items."""
    counts = dict(state.counts_by_category)
    if not any(counts.values()):
        counts = Counter(
            item.category
            for item in state.items
            if not item.dismissed and not item.intentional
        )

    def count(category: DiagnosticCategory) -> int:
        return max(0, int(counts.get(category, 0)))

    errors = count(DiagnosticCategory.COMPILER_ERROR)
    warnings = count(DiagnosticCategory.WARNING) + count(DiagnosticCategory.INCOMPLETE)
    reference_differences = count(DiagnosticCategory.DIFFERS_FROM_REFERENCE) + count(
        DiagnosticCategory.POSSIBLY_OMITTED
    )
    known = {
        DiagnosticCategory.COMPILER_ERROR,
        DiagnosticCategory.WARNING,
        DiagnosticCategory.INCOMPLETE,
        DiagnosticCategory.DIFFERS_FROM_REFERENCE,
        DiagnosticCategory.POSSIBLY_OMITTED,
    }
    other = sum(max(0, int(value)) for category, value in counts.items() if category not in known)
    return errors, warnings, reference_differences, other


def _count_label(count: int, singular: str, plural: str) -> str:
    label = singular if count == 1 else plural
    return STATUS_COUNT_FORMAT.format(count=count, label=label)


def problem_summary_text(
    errors: int,
    warnings: int,
    reference_differences: int,
    other: int = 0,
) -> str:
    """Format the status-bar count with reference differences kept apart."""
    groups: list[str] = []
    if reference_differences and (errors or warnings):
        groups.extend(
            (
                _count_label(errors, STATUS_ERROR, STATUS_ERRORS),
                _count_label(warnings, STATUS_WARNING, STATUS_WARNINGS),
            )
        )
    elif errors and warnings:
        groups.extend(
            (
                _count_label(errors, STATUS_ERROR, STATUS_ERRORS),
                _count_label(warnings, STATUS_WARNING, STATUS_WARNINGS),
            )
        )
    elif errors:
        groups.append(_count_label(errors, STATUS_ERROR, STATUS_ERRORS))
    elif warnings:
        groups.append(_count_label(warnings, STATUS_WARNING, STATUS_WARNINGS))

    if other:
        groups.append(_count_label(other, STATUS_OTHER_PROBLEM, STATUS_OTHER_PROBLEMS))
    primary = STATUS_PART_SEPARATOR.join(groups)

    if reference_differences:
        reference = _count_label(
            reference_differences,
            STATUS_REFERENCE_DIFFERENCE,
            STATUS_REFERENCE_DIFFERENCES,
        )
        return primary + STATUS_GROUP_SEPARATOR + reference if primary else reference
    return primary or STATUS_NO_PROBLEMS


def problem_summary_tooltip(
    errors: int,
    warnings: int,
    reference_differences: int,
    other: int = 0,
) -> str:
    """Describe every diagnostic category count represented by the status summary."""
    return STATUS_TOOLTIP_TEMPLATE.format(
        errors=errors,
        warnings=warnings,
        reference_differences=reference_differences,
        other=other,
    )
