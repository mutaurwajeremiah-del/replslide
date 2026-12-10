"""AI Studio additions: attached files, pictures in the deck, Wikimedia search, image generation,
the free-account bridge, the feature advisor, key test/remove. No network: fake openers only."""
from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path

import pytest

from application.ai_studio.attachments import key_points, prompt_excerpt, read_attachment
from application.ai_studio.bridge import BRIDGE_PROVIDER_ID, CHATBOTS, bridge_prompt
from application.ai_studio.capabilities import CATALOGUE, catalogue_prompt, parse_advice, recommend
from application.ai_studio.consent import ConsentToken
from application.ai_studio.service import AIStudioService
from contracts.commands import ALL_COMMAND_IDS
from contracts.errors import PermissionDeniedError, ValidationError
from domain.ai_studio.deck_spec import DeckSpec, ImageSpec, SlideSpec
from domain.ai_studio.models import StudioRequest, StudioSettings
from infrastructure.ai_studio import media_search
from infrastructure.ai_studio.image_gen import generate_image, image_support
from infrastructure.ai_studio.provider_http import ProviderResult
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from infrastructure.powerpoint.pptx_builder import _minimal_png_bytes, build_pptx_from_deck_spec, image_size

PNG = _minimal_png_bytes(320, 180)


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    """Records requests; answers from a list of byte strings in order."""

    def __init__(self, *answers: bytes) -> None:
        self.answers = list(answers)
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        return _Resp(self.answers.pop(0))


def _docx(path: Path) -> Path:
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = (
        f'<w:document {ns}><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Gradient descent</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>The learning rate controls the step size.</w:t></w:r></w:p>'
        '</w:body></w:document>'
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", body)
    return path


def _pptx(path: Path) -> Path:
    ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
    with zipfile.ZipFile(path, "w") as z:
        for i, text in ((2, "Second slide point"), (1, "First slide title")):
            z.writestr(f"ppt/slides/slide{i}.xml", f"<p:sld {ns}><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>")
    return path


# -- attachments -------------------------------------------------------------------------------


def test_reads_text_docx_pptx_and_reports_problems(tmp_path: Path) -> None:
    md = tmp_path / "notes.md"
    md.write_text("# Sorting\n- merge sort is O(n log n)\n- quicksort worst case O(n^2)\n", encoding="utf-8")
    a = read_attachment(md)
    assert a.ok and a.kind == "text" and a.key_points[:2] == ["Sorting", "merge sort is O(n log n)"]

    d = read_attachment(_docx(tmp_path / "h.docx"))
    assert d.ok and d.key_points[0] == "Gradient descent"  # Word heading leads
    p = read_attachment(_pptx(tmp_path / "s.pptx"))
    assert p.ok and p.text.index("First slide title") < p.text.index("Second slide point")  # slide order

    assert read_attachment(tmp_path / "nope.pdf").error == "file not found"
    assert not read_attachment(tmp_path / "x.exe").ok
    bad = tmp_path / "broken.docx"
    bad.write_bytes(b"not a zip")
    assert not read_attachment(bad).ok


def _pdf(path: Path, text: str) -> Path:
    stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(bytes(out))
    return path


def test_reads_pdf_text(tmp_path: Path) -> None:
    pytest.importorskip("pypdf")
    a = read_attachment(_pdf(tmp_path / "paper.pdf", "Dijkstra shortest paths"))
    assert a.ok and a.kind == "pdf" and "Dijkstra shortest paths" in a.text


def test_prompt_excerpt_is_bounded(tmp_path: Path) -> None:
    big = tmp_path / "big.txt"
    big.write_text("word " * 20000, encoding="utf-8")
    ex = prompt_excerpt([read_attachment(big)])
    assert "big.txt" in ex and len(ex) < 9000
    assert key_points("") == []


def test_manifest_lists_files_and_prompt_carries_excerpt(tmp_path: Path) -> None:
    md = tmp_path / "plan.md"
    md.write_text("# Recursion\n- base case first\n", encoding="utf-8")
    svc = AIStudioService()
    req = StudioRequest(prompt="Lecture on recursion", attached_files=[str(md)], settings=StudioSettings(provider_id="anthropic"))
    man = svc.prepare_transmission_manifest(req)
    assert man.file_names == ["plan.md"]
    assert "base case first" in svc.outbound_prompts(req)[1]
    # editing the file changes the bytes, so an old consent no longer matches
    md.write_text("# Recursion\n- something else\n", encoding="utf-8")
    assert svc.prepare_transmission_manifest(req).digest != man.digest


# -- deck pictures -----------------------------------------------------------------------------


def test_builder_embeds_picture_with_alt_text_and_credit(tmp_path: Path) -> None:
    pic = tmp_path / "p.png"
    pic.write_bytes(PNG)
    assert image_size(PNG) == (320, 180)
    deck = DeckSpec(
        title="T",
        slides=[
            SlideSpec(slide_id="a", layout="title", title="Title"),
            SlideSpec(slide_id="b", layout="bullets", title="Pic", bullets=["one"], image=ImageSpec(path_or_url=str(pic), alt_text="A blue box", provenance="test", caption="Credit line")),
            SlideSpec(slide_id="c", layout="bullets", title="Missing", image=ImageSpec(path_or_url=str(tmp_path / "gone.png"), alt_text="x", provenance="t")),
        ],
    )
    res = build_pptx_from_deck_spec(deck, tmp_path / "d.pptx")
    assert res.picture_count == 1 and len(res.missing_images) == 1
    with zipfile.ZipFile(res.pptx_path) as z:
        assert "ppt/media/picture_1.png" in z.namelist()
        xml = z.read("ppt/slides/slide2.xml").decode()
        assert 'descr="A blue box"' in xml and "Credit line" in xml


# -- Wikimedia Commons ----------------------------------------------------------------------------


def _commons_reply() -> bytes:
    def page(i, title, lic, mime="image/png"):
        return {
            "index": i,
            "title": f"File:{title}.png",
            "imageinfo": [
                {
                    "url": f"https://upload.wikimedia.org/{title}.png",
                    "thumburl": f"https://upload.wikimedia.org/thumb/{title}.png",
                    "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{title}.png",
                    "mime": mime,
                    "width": 800,
                    "height": 600,
                    "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": "<a href='x'>Ada</a>"}},
                }
            ],
        }

    return json.dumps({"query": {"pages": {"2": page(2, "Second", "All rights reserved"), "1": page(1, "Eigen", "CC BY-SA 4.0")}}}).encode()


def test_commons_search_parses_licences_and_downloads(tmp_path: Path) -> None:
    op = FakeOpener(_commons_reply(), PNG)
    res = media_search.search_commons("eigenvector", opener=op)
    assert [c.title for c in res] == ["Eigen", "Second"]
    assert res[0].licence_ok and not res[1].licence_ok
    assert res[0].author == "Ada" and "CC BY-SA 4.0" in res[0].attribution
    url = op.requests[0].full_url
    assert url.startswith("https://commons.wikimedia.org/") and "eigenvector" in url
    assert "@" not in op.requests[0].get_header("User-agent")  # generic client name, no contact details
    path = media_search.download_for_slide(res[0], tmp_path, opener=op)
    assert path.read_bytes() == PNG
    with pytest.raises(ValidationError):
        media_search.search_url("   ")


def test_service_media_needs_consent_and_adds_slide_and_source(tmp_path: Path) -> None:
    svc = AIStudioService()
    on = StudioRequest(prompt="x", settings=StudioSettings(allow_external_transmission=True))
    with pytest.raises(PermissionDeniedError):
        svc.search_media(on, "eigen", consent_token=None, opener=FakeOpener(_commons_reply()))
    man = svc.media_manifest(on, "eigen", "image")
    assert man.destination_host == media_search.COMMONS_HOST
    tok = ConsentToken(man.digest, "wikimedia_commons", confirmed_by_user=True)
    res = svc.search_media(on, "eigen", consent_token=tok, opener=FakeOpener(_commons_reply()))
    msg = svc.add_media(res[0], output_dir=tmp_path, opener=FakeOpener(PNG))
    assert "Picture added" in msg
    assert svc.state.extra["images"][0]["caption"].startswith("Eigen")
    assert any(s.id == "commons_1" and "CC BY-SA" in s.license_note for s in svc.state.sources)
    video = media_search.MediaCandidate(kind="video", title="Demo", page_url="https://commons.wikimedia.org/wiki/File:Demo.webm", file_url="https://upload.wikimedia.org/Demo.webm", licence="CC0")
    assert "Video added" in svc.add_media(video, output_dir=tmp_path)
    req = StudioRequest(prompt="Lecture on eigenvalues")
    svc.create_plan(req)
    svc.gather_research(req)
    assert any(v.url.endswith("Demo.webm") for v in svc.state.video_references)


# -- image generation -------------------------------------------------------------------------------


def test_image_support_matrix() -> None:
    assert image_support("openai_compatible").supported
    assert not image_support("openai_compatible", "https://my-proxy.example/v1").supported
    assert image_support("gemini").supported
    for pid in ("anthropic", "ollama_local", "local_offline"):
        assert not image_support(pid).supported and image_support(pid).note


def test_generate_image_openai_and_gemini_shapes() -> None:
    sec = MemorySecretStore()
    sec.set_secret("openai_api_key", "sk-test")
    sec.set_secret("gemini_api_key", "g-test")
    tok = ConsentToken("d", "x", confirmed_by_user=True)
    b64 = base64.b64encode(PNG).decode()
    op = FakeOpener(json.dumps({"data": [{"b64_json": b64}]}).encode())
    data, model = generate_image("openai_compatible", "a  grid", secrets=sec, consent_token=tok, opener=op)
    assert data == PNG and model
    body = json.loads(op.requests[0].data)
    assert body["prompt"] == "a grid" and op.requests[0].full_url.startswith("https://api.openai.com/")
    op2 = FakeOpener(json.dumps({"predictions": [{"bytesBase64Encoded": b64}]}).encode())
    assert generate_image("gemini", "grid", secrets=sec, consent_token=tok, opener=op2)[0] == PNG
    assert op2.requests[0].get_header("X-goog-api-key") == "g-test"
    with pytest.raises(PermissionDeniedError):
        generate_image("gemini", "grid", secrets=sec, consent_token=None, opener=op2)
    with pytest.raises(Exception):  # refused prompt: no picture in the answer
        generate_image("openai_compatible", "grid", secrets=sec, consent_token=tok, opener=FakeOpener(b'{"data": []}'))


def test_service_generate_image_saves_with_provenance(tmp_path: Path) -> None:
    sec = MemorySecretStore()
    sec.set_secret("openai_api_key", "sk-test")
    svc = AIStudioService(secrets=sec)
    req = StudioRequest(prompt="x", settings=StudioSettings(provider_id="openai_compatible", allow_external_transmission=True))
    man = svc.image_manifest(req, "matrix stretching a grid")
    tok = ConsentToken(man.digest, "openai_compatible", confirmed_by_user=True)
    op = FakeOpener(json.dumps({"data": [{"b64_json": base64.b64encode(PNG).decode()}]}).encode())
    path = svc.generate_image(req, "matrix stretching a grid", consent_token=tok, output_dir=tmp_path, opener=op)
    assert path.exists() and path.parent.name == "ai_images"
    assert "AI-generated" in svc.state.extra["images"][0]["provenance"]
    assert any(p.artifact_kind == "image" for p in svc.state.provenance)


# -- bridge, advisor, key test/remove ------------------------------------------------------------------


def test_bridge_prompt_and_build_from_pasted_reply(tmp_path: Path) -> None:
    assert set(CHATBOTS) == {"ChatGPT", "Claude", "Gemini"} and all(u.startswith("https://") for u in CHATBOTS.values())
    assert "SYSTEM" in bridge_prompt("SYSTEM", "USER") and "USER" in bridge_prompt("SYSTEM", "USER")
    svc = AIStudioService()
    req = StudioRequest(prompt="Prepare a 50-minute lecture on eigenvalues")
    svc.create_plan(req)
    svc.gather_research(req)
    reply = 'Sure!\n```json\n{"schema": 1, "objectives": ["Compute eigenvalues of a 2x2 matrix"], "misconceptions": [], "polls": [], "sources": []}\n```'
    st = svc.build_artifacts(tmp_path / "o", bridge_reply=reply)
    assert {p.provider_id for p in st.provenance} == {BRIDGE_PROVIDER_ID}
    with pytest.raises(ValueError):
        svc.build_artifacts(tmp_path / "o2", bridge_reply="I can't help with that")


# What ChatGPT's Copy button put on the clipboard in the live round-trip (2026-12-10), shortened:
# indents as &#x20;, a Markdown line break (backslash) after every line, and "https\://".
CHATGPT_COPIED_REPLY = (
    '{\\\n'
    '&#x20; "schema": 1,\\\n'
    '&#x20; "objectives": [\\\n'
    '&#x20;   "4\u201310 min | Trace both algorithms on [5, 2, 9, 1, 7]. Check: predict the array after one pass.",\\\n'
    '&#x20;   "Explain why Bubble Sort is O(n\u00b2) and Quick Sort O(n log n) on average."\\\n'
    '&#x20; ],\\\n'
    '&#x20; "misconceptions": [],\\\n'
    '&#x20; "polls": [\\\n'
    '&#x20;   {\\\n'
    '&#x20;     "question": "Quick Sort on [1, 2, 3, 4, 5] with the last element as pivot: what is the time?",\\\n'
    '&#x20;     "options": ["O(n)", "O(n log n)", "O(n\u00b2)"],\\\n'
    '&#x20;     "correct_option": "O(n\u00b2)",\\\n'
    '&#x20;     "explanation": "Every partition is lopsided.",\\\n'
    '&#x20;     "distractor_tags": {"O(n log n)": "Assumes balanced partitions."}\\\n'
    '&#x20;   }\\\n'
    '&#x20; ],\\\n'
    '&#x20; "sources": [\\\n'
    '&#x20;   {"title": "Python Sorting HOWTO", "author_or_institution": "Python Software Foundation", "year": "2026", "url": "https\\://docs.python.org/3/howto/sorting.html"}\\\n'
    '&#x20; ]\\\n'
    '}'
)


def test_reply_copied_with_a_chatbots_copy_button_still_reads() -> None:
    """The live round-trip failed with 'no JSON object': the copy had turned the JSON into Markdown."""
    from application.ai_studio.outline import payload_from_text

    p = payload_from_text(CHATGPT_COPIED_REPLY)
    assert len(p["objectives"]) == 2 and p["objectives"][1].endswith("on average.")
    assert p["polls"][0]["correct_option"] == "O(n\u00b2)"
    assert p["sources"][0]["url"] == "https://docs.python.org/3/howto/sorting.html"


def test_valid_json_escapes_are_left_alone() -> None:
    from application.ai_studio.outline import payload_from_text, repair_copied_json

    raw = '{"path": "C:\\\\temp\\\\new", "quote": "say \\"hi\\"", "lines": "a\\nb", "amp": "R&amp;D"}'
    assert payload_from_text(raw) == json.loads(raw)  # parses as is: never repaired, &amp; kept
    assert repair_copied_json('"C:\\\\temp \\" \\n \\u00e9 \\/"') == '"C:\\\\temp \\" \\n \\u00e9 \\/"'


def test_build_from_a_copy_button_reply_and_a_clear_error_for_a_broken_one(tmp_path: Path) -> None:
    svc = AIStudioService()
    req = StudioRequest(prompt="Prepare a 20-minute lecture comparing Bubble Sort and Quick Sort")
    svc.create_plan(req)
    svc.gather_research(req)
    svc.build_artifacts(tmp_path / "o", bridge_reply=CHATGPT_COPIED_REPLY)
    got = svc.state.extra["provider_outline"]
    assert (got["objectives"], got["polls"], got["sources"]) == (2, 1, 1)
    with pytest.raises(ValueError, match="couldn't read the JSON"):
        svc.build_artifacts(tmp_path / "o2", bridge_reply='{"schema": 1, "objectives": ["cut off here')
    with pytest.raises(ValueError, match="no JSON object"):
        svc.build_artifacts(tmp_path / "o3", bridge_reply="I can't help with that")


def test_capabilities_are_real_commands_and_advice_is_filtered() -> None:
    for cap in CATALOGUE:
        assert cap.command_id in ALL_COMMAND_IDS, cap.command_id
    got = [c.id for c, _ in recommend("binary search lecture with a live python demo and a poll")]
    assert "slides" in got and "live_code" in got
    assert "binary" in catalogue_prompt("binary search")
    advice = parse_advice({"recommendations": [{"id": "live_code", "why": "demo"}, {"id": "teleporter", "why": "?"}]})
    assert [c.id for c, _ in advice] == ["live_code"]


class _FakeProvider:
    provider_id = "anthropic"
    destination_host = "api.anthropic.com"
    requires_network = True

    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def health_check(self):
        return True, "ok"

    def generate_structured(self, **_kw):
        self.calls += 1
        return ProviderResult(provider_id="anthropic", payload=self.payload, model_id="fake-model", raw_text=json.dumps(self.payload), used_network=True)


def test_test_provider_and_ask_ai_need_consent() -> None:
    svc = AIStudioService()
    req = StudioRequest(prompt="sorting lecture", settings=StudioSettings(provider_id="anthropic", allow_external_transmission=True))
    fake = _FakeProvider({"ok": True, "model": "fake-model"})
    svc.get_provider = lambda _r: fake  # type: ignore[assignment]
    with pytest.raises(PermissionDeniedError):
        svc.test_provider(req, consent_token=None)
    tok = ConsentToken(svc.test_manifest(req).digest, "anthropic", confirmed_by_user=True)
    rep = svc.test_provider(req, consent_token=tok)
    assert rep["text"] and rep["json"] and rep["model"] == "fake-model" and rep["images"] is False

    fake.payload = {"recommendations": [{"id": "complexity", "why": "measure it"}]}
    tok2 = ConsentToken(svc.advisor_manifest(req, "sorting lecture").digest, "anthropic", confirmed_by_user=True)
    advice, who = svc.ask_ai(req, "sorting lecture", consent_token=tok2)
    assert [c.id for c, _ in advice] == ["complexity"] and "fake-model" in who
    fake.payload = {"nonsense": 1}  # unusable answer -> offline advice, and it says so
    advice, who = svc.ask_ai(req, "sorting lecture", consent_token=tok2)
    assert advice and "offline" in who


def test_offline_ask_ai_and_remove_key() -> None:
    sec = MemorySecretStore()
    sec.set_secret("gemini_api_key", "g")
    svc = AIStudioService(secrets=sec)
    advice, who = svc.ask_ai(StudioRequest(prompt="x"), "recursion lecture with code")
    assert advice and "offline" in who
    assert svc.has_api_key("gemini")
    assert svc.remove_api_key("gemini") == "gemini_api_key"
    assert not svc.has_api_key("gemini") and svc.remove_api_key("gemini") is None
    assert svc.remove_api_key("local_offline") is None
