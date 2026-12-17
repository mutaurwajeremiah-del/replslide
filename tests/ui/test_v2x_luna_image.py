from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ui.labels.workflow import IMAGE_TEMP_SLIDE_LABEL_FORMAT
from ui.widgets.image_view import ImageView


def _write_image(path: Path, size: QSize) -> None:
    image = QImage(size.width(), size.height(), QImage.Format.Format_ARGB32)
    image.fill(QColor("navy"))
    assert image.save(str(path), "PNG")


def test_image_workbench_navigation_size_annotations_and_projected_state(app, tmp_path: Path) -> None:
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    _write_image(first, QSize(80, 40))
    _write_image(second, QSize(160, 90))

    toolbar = QWidget()
    QHBoxLayout(toolbar)
    view = ImageView()
    view.install_controls(toolbar)
    view.set_navigation_provider(lambda: [first, second])
    view.image_selected.connect(view.load)
    selected = QSignalSpy(view.image_selected)
    annotation_changes = QSignalSpy(view.annotations_visible_changed)

    stage_active = False
    stage_label = ""
    view.set_projected_provider(lambda: stage_active, lambda: stage_label)
    view.load(first)

    assert view.previous_button is not None and not view.previous_button.isEnabled()
    assert view.next_button is not None and view.next_button.isEnabled()
    assert view.image_size_label is not None and view.image_size_label.text() == "80 × 40 px"

    view.next_button.click()
    assert selected.count() == 1
    assert view.current_path == second
    assert view.image_size_label.text() == "160 × 90 px"
    assert not view.next_button.isEnabled()
    assert view.previous_button.isEnabled()

    view.previous_button.click()
    assert selected.count() == 2
    assert view.current_path == first
    assert view.image_size_label.text() == "80 × 40 px"

    assert view.annotations_button is not None and view.annotations_button.isChecked()
    view.annotations_button.click()
    assert annotation_changes.count() == 1
    assert annotation_changes.at(0)[0] is False

    assert view.projected_label is not None and view.projected_label.isHidden()
    stage_active = True
    stage_label = IMAGE_TEMP_SLIDE_LABEL_FORMAT.format(name=first.name)
    view.refresh_projected()
    assert not view.projected_label.isHidden()
    stage_label = IMAGE_TEMP_SLIDE_LABEL_FORMAT.format(name=second.name)
    view.refresh_projected()
    assert view.projected_label.isHidden()


def test_main_window_image_selection_and_stage_badge(teacher_win, tmp_path: Path) -> None:
    first_source = tmp_path / "c6-a.png"
    second_source = tmp_path / "c6-b.png"
    _write_image(first_source, QSize(90, 50))
    _write_image(second_source, QSize(180, 100))
    first = teacher_win.controller.import_image(first_source)
    second = teacher_win.controller.import_image(second_source)
    paths = teacher_win.controller.project_images()
    first_index = paths.index(first)
    second_index = paths.index(second)
    assert first_index < second_index

    teacher_win.workbench.set_images(paths, select_path=first)
    view = teacher_win.workbench.image_view
    assert view.current_path == first
    for _ in range(second_index - first_index):
        assert view.next_button is not None and view.next_button.isEnabled()
        view.next_button.click()
    assert teacher_win.workbench.current_image_path() == second
    assert view.current_path == second
    assert view.image_size_label is not None and view.image_size_label.text() == "180 × 100 px"

    teacher_win.workbench.btn_img_stage.click()
    assert teacher_win.stage.has_temp_slide
    assert view.projected_label is not None and not view.projected_label.isHidden()
    teacher_win.stage.btn_close_temp.click()
    assert not teacher_win.stage.has_temp_slide
    assert view.projected_label.isHidden()
