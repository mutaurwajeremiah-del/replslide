"""Visual Explainer draws its chosen form; Research & Media Curator finds sources (fake network)."""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from application.ai_studio.consent import ConsentToken
from application.ai_studio.diagram_layouts import FORMS, canonical_form, diagram_for, node_count, shapes_for
from application.ai_studio.service import AIStudioService
from application.ai_studio.skills import SkillLibrary, bundled_skills_dir
from contracts.errors import PermissionDeniedError, ValidationError
from domain.ai_studio import json_schema_lite
from domain.ai_studio.deck_spec import DeckSpec, ShapeSpec, SlideSpec
from domain.ai_studio.models import StudioRequest, StudioSettings
from infrastructure.ai_studio import source_search
from infrastructure.powerpoint.pptx_builder import build_pptx_from_deck_spec
from infrastructure.powerpoint.pptx_qa import inspect_pptx

STEPS = [
    "Set low and high to the ends of the sorted array",
    "Pick the middle index",
    "Compare the middle value with the target",
    "Discard the half that cannot hold it",
    "Repeat until found or empty",
]
IDEAS = ["Explain why binary search needs sorted input", "Trace low, mid and high", "Compare O(log n) with O(n)"]


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, *answers: bytes) -> None:
        self.answers = list(answers)
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        return _Resp(self.answers.pop(0))


# -- Visual Explainer ------------------------------------------------------------------------


@pytest.mark.parametrize("form", FORMS)
def test_every_form_is_drawn_labelled_and_within_the_node_limit(form: str) -> None:
    d = diagram_for("Binary search", form, steps=STEPS, ideas=IDEAS, contrast="Linear search | Binary search")
    assert d.extra["form"] == form
    shapes = shapes_for(d)
    assert shapes and node_count(shapes) <= 9
    assert len(d.nodes) <= 9
    texts = [s for s in shapes if s.kind != "line"]
    assert all(s.text.strip() for s in texts), form
    ids = {n.id for n in d.nodes}
    assert all(e.source_id in ids and e.target_id in ids for e in d.edges)
    for s in shapes:  # everything sits on the slide
        assert 0.0 <= s.x_pct <= 1.0 and 0.0 <= s.y_pct <= 1.0
        assert s.x_pct + s.w_pct <= 1.0001 and s.y_pct + s.h_pct <= 1.0001, (form, s)


def test_labels_come_from_the_lesson_and_are_shortened() -> None:
    d = diagram_for("Binary search", "process flow", steps=STEPS + ["A sixth step", "A seventh step"])
    labels = [n.label for n in d.nodes]
    assert labels[0].startswith("1. Set low and high") and len(labels) == 6
    assert all(len(lbl) <= 44 for lbl in labels)
    assert diagram_for("X", "comparison", contrast="Case A fails | Case B works").nodes[0].label == "Case A fails"
    sub = diagram_for("X", "process flow", steps=["Subgoal 1 (Establish invariant): lo <= target <= hi", "Step 2: shrink the range"])
    assert [n.label for n in sub.nodes] == ["1. Establish invariant", "2. shrink the range"]
    assert canonical_form("graph") == "graph (line chart)" and canonical_form("nonsense") == "process flow"


def test_connectors_become_powerpoint_lines_with_arrowheads(tmp_path: Path) -> None:
    slides = []
    for form in FORMS:
        d = diagram_for("Binary search", form, steps=STEPS, ideas=IDEAS, contrast="A | B")
        slides.append(SlideSpec(slide_id=form.split()[0], layout="shapes_diagram", title=d.title, shapes=shapes_for(d)))
    deck = DeckSpec(title="Forms", slides=slides)
    # flip survives the JSON round trip and the bundled schema accepts the new kinds
    again = DeckSpec.from_dict(json.loads(json.dumps(deck.to_dict())))
    assert any(s.flip for sl in again.slides for s in sl.shapes)
    schema = json.loads((bundled_skills_dir() / "pptx-builder" / "schemas" / "deckspec.schema.json").read_text(encoding="utf-8"))
    assert json_schema_lite.check(deck.to_dict(), schema) == []
    out = build_pptx_from_deck_spec(deck, tmp_path / "forms.pptx").pptx_path
    report = inspect_pptx(out)
    assert report.ok, [i.message for i in report.issues if i.severity == "error"]
    with zipfile.ZipFile(out) as z:
        cycle = z.read("ppt/slides/slide5.xml").decode("utf-8")
        tree = z.read("ppt/slides/slide2.xml").decode("utf-8")
    assert cycle.count("<p:cxnSp>") == 5 and 'flipH="1"' in cycle and "tailEnd" in cycle
    assert tree.count("<p:cxnSp>") == 6 and 'anchor="ctr"' in tree


def test_line_role_label_has_no_box(tmp_path: Path) -> None:
    deck = DeckSpec(title="L", slides=[SlideSpec(slide_id="a", layout="shapes_diagram", title="A", shapes=[
        ShapeSpec("rect", "a caption", "label", 0.2, 0.7, 0.5, 0.08),
        ShapeSpec("line", "", "connector", 0.1, 0.5, 0.8, 0.0),
    ])])
    out = build_pptx_from_deck_spec(deck, tmp_path / "l.pptx").pptx_path
    with zipfile.ZipFile(out) as z:
        xml = z.read("ppt/slides/slide1.xml").decode("utf-8")
    label = xml[xml.index("a caption") - 1200 : xml.index("a caption")]
    assert "<a:noFill/>" in label and "tailEnd" not in xml  # plain connector: no arrowhead


def _build(tmp_path: Path, prompt: str, lib: SkillLibrary | None = None) -> AIStudioService:
    svc = AIStudioService(skills=lib or SkillLibrary(user_dir=None))
    req = StudioRequest(prompt=prompt, settings=StudioSettings())
    svc.create_plan(req)
    svc.gather_research(req)
    svc.build_artifacts(tmp_path)
    return svc


LECTURE = "Prepare a 50-minute academic lecture on recursion for second-year students as an editable PPTX with a poll"


def _diagram_shapes(svc: AIStudioService) -> list:
    spec = json.loads(Path(svc.state.built_files["deckspec"]).read_text(encoding="utf-8"))
    return next(s for s in spec["slides"] if s["layout"] == "shapes_diagram")["shapes"]


def test_build_draws_the_form_the_visual_explainer_picks(tmp_path: Path) -> None:
    svc = _build(tmp_path, LECTURE)
    d = svc.state.diagrams[0]
    assert d.extra.get("form") == "tree", d.extra
    assert "Visual Explainer chose a tree" in d.caption
    assert any(n.label == "Base case" for n in d.nodes) and len(d.edges) == 6
    assert sum(1 for s in _diagram_shapes(svc) if s["kind"] == "line") == 6


def test_visual_explainer_off_keeps_the_classic_flow(tmp_path: Path) -> None:
    lib = SkillLibrary(user_dir=tmp_path / "skills")
    lib.set_enabled("replslide.visual-explainer", False)
    svc = _build(tmp_path / "out", LECTURE, lib)
    assert not svc.state.diagrams[0].extra.get("form")
    assert [s["kind"] for s in _diagram_shapes(svc)].count("rightArrow") == 2


# -- Research & Media Curator: source search -------------------------------------------------


def _openalex_reply() -> bytes:
    return json.dumps({"results": [
        {
            "id": "https://openalex.org/W1", "doi": "https://doi.org/10.1000/xyz",
            "display_name": "An <i>Analysis</i> of Binary Search", "publication_year": 1998,
            "authorships": [{"author": {"display_name": n}} for n in ("A. One", "B. Two", "C. Three", "D. Four")],
            "primary_location": {"source": {"display_name": "Journal of Algorithms"}, "landing_page_url": "https://example.org/w1"},
            "open_access": {"is_oa": True, "oa_url": "https://example.org/w1.pdf"}, "cited_by_count": 42,
        },
        {"id": "https://openalex.org/W2", "display_name": "", "publication_year": 2001},  # no title: dropped
    ]}).encode("utf-8")


def _wiki_reply() -> bytes:
    return json.dumps({"query": {"search": [
        {"title": "Binary search", "snippet": "In <span>computer science</span>, binary search…", "timestamp": "2026-11-02T10:00:00Z"},
    ]}}).encode("utf-8")


def test_parsers_and_urls() -> None:
    a = source_search.parse_openalex(_openalex_reply())
    assert len(a) == 1 and a[0].title == "An Analysis of Binary Search"
    assert a[0].authors == "A. One, B. Two, C. Three et al." and a[0].doi == "10.1000/xyz" and a[0].open_access
    assert a[0].url == "https://example.org/w1.pdf" and a[0].cited_by == 42
    assert "https://doi.org/10.1000/xyz" in a[0].citation and "(1998)" in a[0].citation
    w = source_search.parse_wikipedia(_wiki_reply())
    assert w[0].url == "https://en.wikipedia.org/wiki/Binary_search" and "computer science" in w[0].summary
    assert source_search.search_url("binary search", "openalex").startswith("https://api.openalex.org/works?search=binary+search")
    assert source_search.search_url("x", "wikipedia").startswith("https://en.wikipedia.org/w/api.php?")
    with pytest.raises(ValidationError):
        source_search.search_url("  ")
    with pytest.raises(ValidationError):
        source_search.search_url("x", "google")
    with pytest.raises(Exception):
        source_search.parse_openalex(b"not json")


def test_source_search_needs_consent_and_records_sources_unverified(tmp_path: Path) -> None:
    svc = AIStudioService()
    on = StudioRequest(prompt="Teach binary search", settings=StudioSettings(allow_external_transmission=True))
    with pytest.raises(PermissionDeniedError):
        svc.search_sources(on, "binary search", "openalex", consent_token=None, opener=FakeOpener(_openalex_reply()))
    man = svc.source_manifest(on, "binary search", "openalex")
    assert man.destination_host == "api.openalex.org" and "binary" in man.preview
    tok = ConsentToken(man.digest, "source_search_openalex", confirmed_by_user=True)
    op = FakeOpener(_openalex_reply())
    found = svc.search_sources(on, "binary search", "openalex", consent_token=tok, opener=op)
    ua = op.requests[0].get_header("User-agent")
    assert "@" not in ua and "ReplSlide" in ua  # generic client name only
    assert "Added" in svc.add_source(found[0])
    assert "Already" in svc.add_source(found[0])
    src = next(s for s in svc.state.sources if s.id == "web_1")
    assert src.verified is False and src.url == "https://doi.org/10.1000/xyz" and src.year_or_date == "1998"
    # a rebuild of the research keeps it, and the teacher can mark it read
    svc.gather_research(on)
    assert any(s.id == "web_1" for s in svc.state.sources)
    svc.verify_source("web_1")
    assert next(s for s in svc.state.sources if s.id == "web_1").verified is True
    # sending is off → refused even with a token
    off = StudioRequest(prompt="x", settings=StudioSettings(allow_external_transmission=False))
    with pytest.raises(PermissionDeniedError):
        svc.search_sources(off, "binary search", "openalex", consent_token=tok, opener=FakeOpener(_openalex_reply()))


def test_found_sources_reach_the_source_register(tmp_path: Path) -> None:
    svc = AIStudioService(skills=SkillLibrary(user_dir=None))
    req = StudioRequest(prompt="An academic lecture on binary search with sources", settings=StudioSettings(allow_external_transmission=True))
    svc.create_plan(req)
    man = svc.source_manifest(req, "binary search", "wikipedia")
    tok = ConsentToken(man.digest, "source_search_wikipedia", confirmed_by_user=True)
    for c in svc.search_sources(req, "binary search", "wikipedia", consent_token=tok, opener=FakeOpener(_wiki_reply())):
        svc.add_source(c)
    svc.gather_research(req)
    svc.build_artifacts(tmp_path)
    reg = next(tmp_path.rglob("source_register.md"), None)
    assert reg is not None
    text = reg.read_text(encoding="utf-8")
    assert "Binary search" in text and "en.wikipedia.org/wiki/Binary_search" in text
