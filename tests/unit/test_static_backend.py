from __future__ import annotations

import builtins
import sys
import types
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from typing import Any

import pytest

from contracts.enums import CapabilityName, CapabilityStatus
from contracts.errors import MissingDependencyError
from infrastructure.powerpoint.backend import assert_backend
from infrastructure.powerpoint.static_backend import (
    OutlineBackend,
    StdlibOutlineBackend,
    build_soffice_command,
    extract_pptx_slides_stdlib,
    pdf_cache_path,
)


def _install_fake_pptx(monkeypatch: pytest.MonkeyPatch) -> None:
    slide1_el = ET.fromstring("<sld><timing /></sld>")
    slide2_el = ET.fromstring('<sld show="0"><video /><transition advTm="3000" /></sld>')
    slide3_el = ET.fromstring("<sld />")

    fake_slides = [
        SimpleNamespace(
            _element=slide1_el,
            has_notes_slide=True,
            notes_slide=SimpleNamespace(notes_text_frame=SimpleNamespace(text="Intro note")),
            shapes=SimpleNamespace(title=SimpleNamespace(text="Fallback Title")),
        ),
        SimpleNamespace(
            _element=slide2_el,
            has_notes_slide=False,
            shapes=SimpleNamespace(title=None),
        ),
        SimpleNamespace(
            _element=slide3_el,
            has_notes_slide=True,
            notes_slide=SimpleNamespace(notes_text_frame=SimpleNamespace(text="")),
            shapes=SimpleNamespace(title=None),
        ),
    ]

    class _FakePresentation:
        def __init__(self, path: str) -> None:
            self.path = path
            self.slides = fake_slides
            self.core_properties = SimpleNamespace(title="Course Deck")

    mod = types.ModuleType("pptx")
    mod.Presentation = _FakePresentation  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pptx", mod)


def test_assert_backend_passes() -> None:
    assert_backend(OutlineBackend())


def test_build_soffice_command_posix_and_windows(tmp_path: Path) -> None:
    profile = tmp_path / "lo_profile"
    deck = tmp_path / "lecture.pptx"
    outdir = tmp_path / "out"
    cmd = build_soffice_command("soffice", deck, outdir, profile)
    assert cmd == [
        "soffice",
        "--headless",
        f"-env:UserInstallation={profile.resolve().as_uri()}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(outdir),
        str(deck),
    ]

    win_profile = PureWindowsPath(r"C:\Temp\lo_profile")
    win_deck = PureWindowsPath(r"C:\Decks\demo.pptx")
    win_out = PureWindowsPath(r"C:\Cache\pdf")
    win_cmd = build_soffice_command(
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        win_deck,  # type: ignore[arg-type]
        win_out,  # type: ignore[arg-type]
        win_profile,  # type: ignore[arg-type]
    )
    assert win_cmd == [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        "--headless",
        "-env:UserInstallation=file:///C:/Temp/lo_profile",
        "--convert-to",
        "pdf",
        "--outdir",
        r"C:\Cache\pdf",
        r"C:\Decks\demo.pptx",
    ]

    posix_profile = PurePosixPath("/tmp/lo_profile")
    posix_cmd = build_soffice_command(
        "/usr/bin/soffice",
        PurePosixPath("/tmp/a.pptx"),  # type: ignore[arg-type]
        PurePosixPath("/tmp/out"),  # type: ignore[arg-type]
        posix_profile,  # type: ignore[arg-type]
    )
    assert posix_cmd[2] == "-env:UserInstallation=file:///tmp/lo_profile"


def test_pdf_cache_path(tmp_path: Path) -> None:
    assert pdf_cache_path(tmp_path, "abc123") == tmp_path / "pdf" / "abc123.pdf"


def test_outline_navigation_clamping_notes_and_end_of_show(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install_fake_pptx(monkeypatch)
    backend = OutlineBackend()
    info = backend.open_deck(tmp_path / "deck.pptx")
    assert info.slide_count == 3
    assert info.title == "Course Deck"
    assert info.hidden_slides == (2,)
    assert info.slides_with_media == (2,)
    assert info.slides_with_timed_advance == (2,)

    show = backend.start_show(from_slide=None, windowed=True)
    assert show.window_handle is None
    assert show.applied_settings == {"mode": "outline"}

    assert backend.speaker_notes(1) == "Intro note"
    assert backend.speaker_notes(2) is None
    assert backend.speaker_notes(3) is None

    backend.previous()
    assert backend.read_state().slide == 1
    assert backend.read_state().click_index is None

    backend.goto(99)
    assert backend.read_state().slide == 3
    backend.next()
    assert backend.read_state().end_of_show is True
    backend.previous()
    assert backend.read_state().end_of_show is False
    assert backend.read_state().slide == 3

    backend.first()
    assert backend.read_state().slide == 1
    backend.last()
    assert backend.read_state().slide == 3

    with pytest.raises(MissingDependencyError) as thumb_exc:
        backend.thumbnail(1, 160, 90, tmp_path / "t.png")
    assert thumb_exc.value.info.code == "NO_RENDERER"

    caps = backend.capabilities()
    assert caps[CapabilityName.SLIDE_SELECTION.value].status is CapabilityStatus.SUPPORTED
    assert caps[CapabilityName.SPEAKER_NOTES.value].status is CapabilityStatus.SUPPORTED
    assert caps[CapabilityName.NATIVE_RENDERING.value].status is CapabilityStatus.UNSUPPORTED
    backend.shutdown()


def test_missing_python_pptx_raises_missing_dependency(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "pptx":
            raise ImportError("No module named 'pptx'")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "pptx", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)

    backend = OutlineBackend()
    with pytest.raises(MissingDependencyError) as exc_info:
        backend.open_deck(tmp_path / "missing.pptx")
    assert exc_info.value.info.code == "NO_PYTHON_PPTX"


def _write_reordered_pptx(path: Path) -> None:
    import zipfile

    pres_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<p:sldIdLst>"
        '<p:sldId id="256" r:id="rId3"/>'
        '<p:sldId id="257" r:id="rId1"/>'
        '<p:sldId id="258" r:id="rId2"/>'
        '<p:sldId id="259" r:id="rIdEscape"/>'
        "</p:sldIdLst>"
        "</p:presentation>"
    )
    pres_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide3.xml"/>'
        '<Relationship Id="rIdEscape" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../../windows/win.ini"/>'
        "</Relationships>"
    )

    def _slide_xml(title: str, *, hidden: bool = False) -> str:
        show_attr = ' show="0"' if hidden else ""
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"{show_attr}>'
            "<p:cSld><p:spTree><p:sp><p:nvSpPr><p:nvPr><p:ph type=\"title\"/></p:nvPr></p:nvSpPr>"
            f"<p:txBody><a:p><a:r><a:t>{title}</a:t></a:r></a:p></p:txBody>"
            "</p:sp></p:spTree></p:cSld></p:sld>"
        )

    def _notes_xml(notes: str) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            "<p:cSld><p:spTree><p:sp><p:nvSpPr><p:nvPr><p:ph type=\"body\"/></p:nvPr></p:nvSpPr>"
            f"<p:txBody><a:p><a:r><a:t>{notes}</a:t></a:r></a:p></p:txBody>"
            "</p:sp></p:spTree></p:cSld></p:notes>"
        )

    def _slide_rels(notes_file: str) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/{notes_file}"/>'
            "</Relationships>"
        )

    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/presentation.xml", pres_xml)
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels)
        zf.writestr("ppt/slides/slide1.xml", _slide_xml("Alpha"))
        zf.writestr("ppt/slides/slide2.xml", _slide_xml("Beta", hidden=True))
        zf.writestr("ppt/slides/slide3.xml", _slide_xml("Gamma"))
        zf.writestr("ppt/slides/_rels/slide1.xml.rels", _slide_rels("notesSlide1.xml"))
        zf.writestr("ppt/slides/_rels/slide2.xml.rels", _slide_rels("notesSlide2.xml"))
        zf.writestr("ppt/slides/_rels/slide3.xml.rels", _slide_rels("notesSlide3.xml"))
        zf.writestr("ppt/notesSlides/notesSlide1.xml", _notes_xml("notes-alpha"))
        zf.writestr("ppt/notesSlides/notesSlide2.xml", _notes_xml("notes-beta"))
        zf.writestr("ppt/notesSlides/notesSlide3.xml", _notes_xml("notes-gamma"))


def test_stdlib_extract_respects_sldidlst_order_and_ignores_escaping_rels(tmp_path: Path) -> None:
    deck = tmp_path / "reordered.pptx"
    _write_reordered_pptx(deck)

    info, summaries = extract_pptx_slides_stdlib(deck)
    assert [s.title for s in summaries] == ["Gamma", "Alpha", "Beta"]
    assert [s.notes for s in summaries] == ["notes-gamma", "notes-alpha", "notes-beta"]
    assert info.slide_count == 3
    assert info.hidden_slides == (3,)
    assert summaries[2].hidden is True

    backend = StdlibOutlineBackend()
    backend.open_deck(deck)
    backend.start_show(from_slide=1, windowed=True)
    assert backend.speaker_notes(1) == "notes-gamma"
    assert backend.speaker_notes(2) == "notes-alpha"
    assert backend.speaker_notes(3) == "notes-beta"
    assert backend.read_state().slide == 1
    backend.next()
    assert backend.read_state().slide == 2
    backend.next()
    assert backend.read_state().slide == 3
    backend.previous()
    assert backend.read_state().slide == 2
