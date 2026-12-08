from __future__ import annotations

from PySide6.QtTest import QSignalSpy

from ui.widgets.notes_view import NotesView, parse_front_matter, preview_markdown


def test_front_matter_parses_and_unterminated_is_preserved() -> None:
    metadata, body = parse_front_matter("---\nslide: 3\ntitle: Warmup\n---\nHello")
    assert metadata == {"slide": "3", "title": "Warmup"}
    assert body == "Hello"
    raw = "---\nslide: 3\nbody"
    assert parse_front_matter(raw) == ({}, raw)


def test_preview_formats_formulas_but_leaves_plain_numbers() -> None:
    preview = preview_markdown("---\nslide: 3\n---\nUse $x + y$ and $5$.\n$$\na^2 + b^2\n$$")
    assert "`x + y`" in preview
    assert "$5$" in preview
    assert "```text\na^2 + b^2\n```" in preview


def test_slide_link_follows_only_a_changed_slide_number(app) -> None:
    """B-04: typing notes must not yank the Stage back; only a new "slide: N" is followed."""
    view = NotesView()
    slides = QSignalSpy(view.slide_linked)
    changes = QSignalSpy(view.text_changed)
    view.set_text("---" + chr(10) + "slide: 8" + chr(10) + "---" + chr(10) + "Notes")
    view._check_slide_link()
    assert slides.count() == 0  # loading notes never moves the Stage
    revision = view.revision()
    view.editor.appendPlainText("More")
    view._check_slide_link()
    assert slides.count() == 0  # ordinary typing does not re-emit the same slide
    assert changes.count() == 2
    assert view.revision() > revision
    view.set_text("---" + chr(10) + "slide: 8" + chr(10) + "---" + chr(10) + "Notes")
    cursor = view.editor.textCursor()
    doc_text = view.editor.toPlainText()
    pos = doc_text.index("8")
    cursor.setPosition(pos)
    cursor.setPosition(pos + 1, cursor.MoveMode.KeepAnchor)
    cursor.insertText("9")
    assert view._link_timer.isActive()  # debounced, not emitted per keystroke
    view._check_slide_link()
    assert slides.count() == 1 and slides.at(0)[0] == 9


def test_front_matter_accepts_crlf(app) -> None:
    metadata, body = parse_front_matter("---" + chr(13) + chr(10) + "slide: 4" + chr(13) + chr(10) + "---" + chr(13) + chr(10) + "Hi")
    assert metadata.get("slide") == "4"


def test_front_matter_accepts_bom_and_trailing_delimiter_spaces() -> None:
    meta_bom, body_bom = parse_front_matter("\ufeff---\nslide: 3\n---\nBody")
    assert meta_bom == {"slide": "3"}
    assert body_bom == "Body"

    meta_open_ws, body_open_ws = parse_front_matter("--- \nslide: 5\n---\nBody")
    assert meta_open_ws == {"slide": "5"}
    assert body_open_ws == "Body"

    meta_close_ws, body_close_ws = parse_front_matter("---\nslide: 6\n--- \nBody")
    assert meta_close_ws == {"slide": "6"}
    assert body_close_ws == "Body"

    meta_both, body_both = parse_front_matter("\ufeff--- \r\nslide: 7\r\n--- \r\nBody")
    assert meta_both == {"slide": "7"}
    assert body_both == "Body"

    indented = " ---\nslide: 3\n---\nBody"
    assert parse_front_matter(indented) == ({}, indented)


def test_modes_switch_visibility_and_preview_debounce(app) -> None:
    view = NotesView()
    view.set_text("**hello**")
    view._refresh_preview()
    view.set_mode("edit")
    assert not view.editor.isHidden() and view.preview.isHidden()
    view.set_mode("preview")
    assert not view.preview.isHidden() and view.editor.isHidden()
    view.set_mode("split")
    assert not view.editor.isHidden() and not view.preview.isHidden()


def test_notes_preview_typesets_math_with_alt_text_and_inline_errors(app) -> None:
    """P1-5: $…$ / $$…$$ render as images from an offline renderer; errors stay copyable."""
    from application.math_notes import RenderedMath
    from PySide6.QtGui import QTextImageFormat

    png = None

    def fake(source, *, display, color, size_px):
        nonlocal png
        if source == "\\oops":
            return RenderedMath(None, "Unknown symbol: \\oops")
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImage

        img = QImage(30, 12, QImage.Format.Format_ARGB32)
        img.fill(0xFF000000)
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        png = bytes(data)
        return RenderedMath(png, "", 30, 12)

    view = NotesView()
    view.set_math_renderer(fake)
    view.set_text("Energy $E=mc^2$ and $\\oops$.\n$$\n\\int_0^1 x\\,dx\n$$")
    view._refresh_preview()
    titles = []
    block = view.preview.document().begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fmt = it.fragment().charFormat()
            if fmt.isImageFormat():
                titles.append(fmt.toImageFormat().toolTip())
                url = fmt.toImageFormat().name()
                assert url in view.preview.math_images
                assert not view.preview.math_images[url].isNull()
            it += 1
        block = block.next()
    assert titles == ["E=mc^2", "\\int_0^1 x\\,dx"]
    text = view.preview.toPlainText()
    assert "\\oops" in text and "LaTeX error" in text  # source stays copyable
    assert view.math_errors and "\\oops" in view.math_errors[0]
    view.set_math_renderer(None)
    view._refresh_preview()
    assert "E=mc^2" in view.preview.toPlainText()  # falls back to code spans
