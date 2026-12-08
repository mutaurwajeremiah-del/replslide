from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QSignalSpy

from contracts.errors import ValidationError
from ui.widgets.image_view import ImageView


def _image(path: Path, size: QSize = QSize(80, 40)) -> None:
    image = QImage(size.width(), size.height(), QImage.Format.Format_ARGB32)
    image.fill(QColor("navy"))
    assert image.save(str(path), "PNG")


def test_load_fit_reset_and_zoom_signal(app, tmp_path: Path) -> None:
    path = tmp_path / "sample.png"
    _image(path)
    view = ImageView()
    view.resize(300, 200)
    signals = QSignalSpy(view.zoom_changed)
    view.load(path)
    assert view.zoom == pytest.approx(1.0)
    view.fit()
    assert view.zoom > 0.0 and signals.count() >= 2
    view.reset()
    assert view.zoom == pytest.approx(1.0)


def test_zoom_clamps_at_both_limits(app, tmp_path: Path) -> None:
    path = tmp_path / "sample.png"
    _image(path)
    view = ImageView()
    view.load(path)
    view.zoom_by(1000)
    assert view.zoom == pytest.approx(32.0)
    view.zoom_by(0.0001)
    assert view.zoom == pytest.approx(0.05)


def test_oversize_and_unreadable_images_raise_validation_error(app, tmp_path: Path) -> None:
    path = tmp_path / "sample.png"
    _image(path)
    view = ImageView()
    with pytest.raises(ValidationError) as too_large:
        view.load(path, max_pixels=10)
    assert too_large.value.info.code == "IMAGE_UNREADABLE"
    broken = tmp_path / "broken.png"
    broken.write_text("not an image", encoding="utf-8")
    with pytest.raises(ValidationError):
        view.load(broken)


def test_load_keeps_source_file_mtime(app, tmp_path: Path) -> None:
    path = tmp_path / "sample.png"
    _image(path)
    before = path.stat().st_mtime_ns
    ImageView().load(path)
    assert path.stat().st_mtime_ns == before


def test_content_viewport_rect_tracks_aspect_ratio_on_fit(app, tmp_path: Path) -> None:
    path = tmp_path / "wide.png"
    _image(path, QSize(160, 40))
    view = ImageView()
    view.resize(400, 400)
    view.show()
    view.load(path)
    view.fit()
    rect_tall = view.content_viewport_rect()
    assert rect_tall.width() > rect_tall.height() * 2.5

    view.resize(400, 100)
    view.fit()
    rect_wide = view.content_viewport_rect()
    assert rect_wide.width() > rect_wide.height() * 2.5
    assert rect_wide.height() < rect_tall.height()
