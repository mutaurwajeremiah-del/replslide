"""C4: Notes split position persists and the followed slide section is highlighted."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ui.widgets.notes_view import NotesView


class _MemorySettings:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}

    def value(self, key: str, default=None):
        return self.values.get(key, default)

    def setValue(self, key: str, value: object) -> None:
        self.values[key] = value


def test_notes_splitter_drag_is_saved_and_restored(app) -> None:
    settings = _MemorySettings()
    first = NotesView(split_settings=settings)
    first.resize(900, 420)
    first.set_mode("split")
    first.show()
    QApplication.processEvents()

    splitter = first._splitter
    original_left = splitter.sizes()[0]
    handle = splitter.handle(1)
    start = handle.rect().center()
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(handle, start + QPoint(100, 0), delay=50)
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=start + QPoint(100, 0))
    QApplication.processEvents()

    assert splitter.sizes()[0] > original_left + 40
    saved_ratio = settings.value("appearance.notes_split_ratio")
    assert isinstance(saved_ratio, float) and saved_ratio > 0.55

    restored = NotesView(split_settings=settings)
    restored.resize(900, 420)
    restored.set_mode("split")
    restored.show()
    QApplication.processEvents()
    sizes = restored._splitter.sizes()
    assert abs(sizes[0] / sum(sizes) - saved_ratio) < 0.03
    first.close()
    restored.close()


def test_followed_slide_section_is_highlighted(app) -> None:
    view = NotesView(split_settings=_MemorySettings())
    view.set_text("Opening\n\n## Slide 2\nLoops\n\n## Slide 3\nPointers")

    view.set_stage_slide(2)

    selections = view.editor.extraSelections()
    assert len(selections) == 1
    assert selections[0].cursor.selectedText() == "## Slide 2"
    view.follow_slides = False
    view.set_stage_slide(3)
    assert view.editor.extraSelections() == []
    view.close()
