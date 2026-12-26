"""v2.9.2: the right part of the teacher's files is found wherever it is, and labelled."""
from __future__ import annotations

import zipfile
from pathlib import Path

from application.ai_studio.attachments import (
    PROMPT_CHARS_TOTAL,
    AttachmentText,
    prompt_excerpt,
    read_attachment,
)
from application.ai_studio.file_search import passages, search
from application.ai_studio.service import AIStudioService
from domain.ai_studio.models import StudioRequest, StudioSettings
from infrastructure.ai_studio.secrets_store import MemorySecretStore

FILLER = "Photosynthesis turns light into sugar inside the chloroplast of a leaf cell.\n"
NEEDLE = "Binary search halves the sorted window each step, so it needs about log2 n comparisons."


def _book(name: str = "notes.txt", pages: int = 0, lines: int = 400) -> AttachmentText:
    if pages:
        body = [FILLER * 30 for _ in range(pages)]
        body[pages - 2] = NEEDLE + "\n" + FILLER * 5
        return AttachmentText(path=name, name=name, kind="pdf", text="\f".join(body))
    return AttachmentText(path=name, name=name, kind="text", text=FILLER * lines + NEEDLE + "\n" + FILLER * 20)


def test_the_right_part_of_a_long_file_is_sent_and_labelled():
    sent = prompt_excerpt([_book()], query="Teach binary search")
    assert NEEDLE in sent
    assert "[notes.txt, lines " in sent
    assert len(sent) < PROMPT_CHARS_TOTAL + 900


def test_a_pdf_passage_names_its_page():
    sent = prompt_excerpt([_book("book.pdf", pages=12)], query="binary search")
    assert NEEDLE in sent and "[book.pdf, page 11]" in sent
    assert "\f" not in sent


def test_a_slide_passage_names_its_slide():
    text = "\n".join(f"# Slide {n}: Topic {n}\n- " + FILLER.strip() for n in range(1, 60))
    text += f"\n# Slide 60: Searching\n- {NEEDLE}"
    deck = AttachmentText(path="d.pptx", name="d.pptx", kind="pptx", text=text)
    found = search(passages([deck]), "binary search", limit=1)
    assert found[0].where == "slide 60" and NEEDLE in found[0].text


def test_a_short_file_is_still_sent_whole():
    att = AttachmentText(path="a.md", name="a.md", kind="text", text="# Heaps\n- push\n- pop")
    sent = prompt_excerpt([att], query="binary search")
    assert "# Heaps\n- push\n- pop" in sent


def test_every_file_is_heard_even_when_one_is_far_more_relevant():
    other = AttachmentText(path="b.txt", name="b.txt", kind="text", text=FILLER * 200)
    sent = prompt_excerpt([_book(), other], query="binary search")
    assert NEEDLE in sent and "[b.txt, " in sent


def test_the_file_reader_keeps_a_whole_chapter(tmp_path: Path):
    big = tmp_path / "chapter.txt"
    big.write_text(FILLER * 2000 + NEEDLE, encoding="utf-8")  # about 150,000 characters
    att = read_attachment(big)
    assert NEEDLE in att.text and not att.truncated
    assert NEEDLE in prompt_excerpt([att], query="binary search")


def test_slide_numbers_come_from_the_powerpoint_file(tmp_path: Path):
    path = tmp_path / "deck.pptx"
    slide = '<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:sld>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ppt/slides/slide7.xml", slide.format(NEEDLE))
    found = search(passages([read_attachment(path)]), "binary search", limit=1)
    assert found[0].where == "slide 7"


def test_the_consent_preview_shows_the_passages_that_will_be_sent(tmp_path: Path):
    big = tmp_path / "notes.txt"
    big.write_text(FILLER * 400 + NEEDLE + "\n", encoding="utf-8")
    svc = AIStudioService(secrets=MemorySecretStore({}))
    request = StudioRequest(
        "Teach binary search",
        settings=StudioSettings(provider_id="openai_compatible", allow_external_transmission=True),
        attached_files=[str(big)],
    )
    first = svc.prepare_transmission_manifest(request)
    assert NEEDLE in first.preview
    assert svc.prepare_transmission_manifest(request).digest == first.digest
