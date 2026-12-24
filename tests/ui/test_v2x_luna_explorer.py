"""C3: Explorer filters names, tracks the five most recent files, and opens by default."""
from __future__ import annotations

from PySide6.QtCore import Qt

from application.keyboard_router import default_bindings
from ui.labels.workflow import EXPLORER_RECENT_SECTION
from ui.widgets.explorer_sidebar import ExplorerSidebar


def _visible_paths(sidebar: ExplorerSidebar) -> list[str]:
    found: list[str] = []

    def visit(node) -> None:
        rel_path = node.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(rel_path, str):
            found.append(rel_path)
        for row in range(node.childCount()):
            visit(node.child(row))

    for row in range(sidebar.tree.topLevelItemCount()):
        visit(sidebar.tree.topLevelItem(row))
    return found


def test_filter_shows_files_with_the_typed_name(app) -> None:
    sidebar = ExplorerSidebar()
    sidebar.set_files(
        (
            "src/SortByName.c",
            "src/search.py",
            "notes/sorting.md",
            "src/merge_sort.cpp",
            "src/main.c",
        )
    )

    sidebar.ed_filter.setText("sort")

    assert set(_visible_paths(sidebar)) == {
        "src/SortByName.c",
        "notes/sorting.md",
        "src/merge_sort.cpp",
    }
    sidebar.close()


def test_recent_section_keeps_only_the_five_most_recent_files(app) -> None:
    sidebar = ExplorerSidebar()
    paths = tuple(f"src/file{number}.py" for number in range(7))
    sidebar.set_files(paths, project_key="project-one")
    for path in paths:
        sidebar.record_recent(path)

    recent = sidebar.tree.topLevelItem(0)
    assert recent.text(0) == EXPLORER_RECENT_SECTION
    assert [
        recent.child(row).data(0, Qt.ItemDataRole.UserRole)
        for row in range(recent.childCount())
    ] == ["src/file6.py", "src/file5.py", "src/file4.py", "src/file3.py", "src/file2.py"]
    sidebar.close()


def test_default_explorer_visibility_uses_source_count_once_per_project(app) -> None:
    sidebar = ExplorerSidebar()
    paths = ("src/one.py", "src/two.c", "slides/deck.pptx")
    sidebar.hide()
    sidebar.default_open_requested.connect(sidebar.show)  # the window decides (2.9.0: the teacher's choice first)

    sidebar.set_files(paths, project_key="multi", source_file_count=2)
    assert not sidebar.isHidden()
    sidebar.hide()
    sidebar.set_files(paths, project_key="multi", source_file_count=2)
    assert sidebar.isHidden()

    sidebar.set_files(paths, project_key="single", source_file_count=1)
    assert sidebar.isHidden()
    sidebar.set_files(paths, project_key="single", source_file_count=2)
    assert not sidebar.isHidden()
    sidebar.close()


def test_multi_source_project_opens_explorer_by_default(teacher_win) -> None:
    window = teacher_win
    assert len(window.controller.runnable_project_files()) > 1
    assert not window.workbench.explorer_sidebar.isHidden()


def test_ctrl_p_keeps_the_existing_quick_open_command() -> None:
    assert default_bindings().get("Ctrl+P") == "file.quick_open"
