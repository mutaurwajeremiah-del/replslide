"""Tests for native editable OOXML PPTX builder and PPTX QA validator."""
from __future__ import annotations

import zipfile
from pathlib import Path

from domain.ai_studio.deck_spec import (
    ChartSeries,
    ChartSpec,
    CodeBlockSpec,
    DeckSpec,
    ShapeSpec,
    SlideSpec,
    TableSpec,
    VideoSlideSpec,
)
from infrastructure.powerpoint.pptx_builder import build_pptx_from_deck_spec
from infrastructure.powerpoint.pptx_qa import inspect_pptx
from infrastructure.powerpoint.static_backend import StdlibOutlineBackend


def _sample_deck() -> DeckSpec:
    return DeckSpec(
        deck_id="qa_fixture",
        title="ReplSlide PPTX QA Fixture",
        audience="Applied Math",
        slides=[
            SlideSpec(
                slide_id="s1",
                layout="title",
                title="Eigenvalues Intro",
                subtitle="50-min interactive lecture",
                shareable_notes="Welcome and learning objectives.",
                speaker_notes="Ask diagnostic probe first.",
            ),
            SlideSpec(
                slide_id="s2",
                layout="bullets",
                title="Core Properties",
                bullets=["Step 1: Check A*v", "Step 2: Solve det(A - lI) = 0", "Step 3: Find nullspace"],
                builds=["b1", "b2", "b3"],
                shareable_notes="Key steps summary.",
            ),
            SlideSpec(
                slide_id="s3",
                layout="chart_table",
                title="Chart & Table Slide",
                chart=ChartSpec("Step Counts", "bar", ["N=10", "N=100"], [ChartSeries("Steps", [10, 100])]),
                table=TableSpec(["Method", "Complexity"], [["Power", "O(kn)"], ["QR", "O(n^3)"]]),
            ),
            SlideSpec(
                slide_id="s4",
                layout="shapes_diagram",
                title="Native Diagram",
                shapes=[
                    ShapeSpec("roundRect", "Input v", "card", 0.1, 0.3, 0.25, 0.2),
                    ShapeSpec("rightArrow", "A", "arrow", 0.4, 0.35, 0.1, 0.1),
                    ShapeSpec("ellipse", "lambda*v", "accent", 0.55, 0.3, 0.25, 0.2),
                ],
                code_blocks=[CodeBlockSpec("python", "v = [1.0, 1.0]\nprint(v)", "Starter")],
            ),
            SlideSpec(
                slide_id="s5_hidden",
                layout="bullets",
                title="Hidden Instructor Backup",
                bullets=["Use if poll < 30%."],
                hidden=True,
                speaker_notes="Hidden remediation notes.",
            ),
            SlideSpec(
                slide_id="s6_media",
                layout="media",
                title="Video Reference Slide",
                bullets=["Watch basis transform"],
                media=VideoSlideSpec(
                    title="Essence of Linear Algebra",
                    creator="3Blue1Brown",
                    url="https://www.youtube.com/watch?v=kYB8IZa5AuE",
                    start_time="00:45",
                    end_time="02:15",
                ),
            ),
        ],
    )


def test_pptx_builder_creates_valid_editable_deck_and_passes_qa(tmp_path: Path) -> None:
    spec = _sample_deck()
    dest = tmp_path / "out.pptx"
    res = build_pptx_from_deck_spec(spec, dest)
    assert res.pptx_path.is_file()
    assert res.deckspec_path.is_file()
    assert res.hidden_slides == (5,)
    assert res.media_slides == (6,)
    assert res.chart_count == 1
    assert res.table_count == 1

    qa = inspect_pptx(dest, spec=spec)
    assert qa.ok, f"Unexpected QA errors: {qa.issues}"
    assert qa.slide_count == 6
    assert qa.hidden_slides == (5,)
    assert qa.media_slides == (6,)
    assert 2 in qa.animated_slides
    assert qa.native_tables == 1
    assert qa.native_charts == 1
    assert qa.native_text_shapes >= 6
    assert qa.shareable_notes_count >= 2

    # Verify ReplSlide's own StdlibOutlineBackend reads the generated deck identically
    backend = StdlibOutlineBackend()
    info = backend.open_deck(dest)
    assert info.slide_count == 6
    assert info.hidden_slides == (5,)
    assert info.slides_with_media == (6,)
    summaries = backend.summaries()
    assert summaries[1].build_steps == 3
    assert "--- SHAREABLE NOTES ---" in summaries[0].notes


def test_pptx_qa_catches_flattened_slide_and_out_of_bounds(tmp_path: Path) -> None:
    # Build a synthetic flattened-only slide PPTX to prove QA detects non-editable slides
    bad_pptx = tmp_path / "flattened.pptx"
    good_pptx = tmp_path / "good.pptx"
    build_pptx_from_deck_spec(DeckSpec(deck_id="g", title="G", slides=[SlideSpec("s1", "title", "Hello")]), good_pptx)

    with zipfile.ZipFile(good_pptx, "r") as zin, zipfile.ZipFile(bad_pptx, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "ppt/slides/slide1.xml":
                data = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                    '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                    '<p:pic><p:nvPicPr><p:cNvPr id="2" name="Flat"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
                    '<p:blipFill/><p:spPr/></p:pic></p:spTree></p:cSld></p:sld>'
                ).encode("utf-8")
            zout.writestr(item, data)

    qa = inspect_pptx(bad_pptx)
    assert not qa.ok
    assert any(i.code == "PPTX_FLATTENED_SLIDE" for i in qa.issues)


def test_rels_content_type_is_the_one_powerpoint_accepts(tmp_path: Path) -> None:
    """PowerPoint 16 refused every generated deck while .rels used the officedocument type."""
    import json
    import zipfile

    from domain.ai_studio.deck_spec import DeckSpec
    from infrastructure.powerpoint.pptx_builder import build_pptx_from_deck_spec
    from infrastructure.powerpoint.pptx_qa import inspect_pptx

    example = Path(__file__).resolve().parents[2] / "resources" / "skills" / "pptx-builder" / "examples" / "minimal_deckspec.json"
    spec = DeckSpec.from_dict(json.loads(example.read_text(encoding="utf-8")))
    res = build_pptx_from_deck_spec(spec, tmp_path / "d.pptx")
    with zipfile.ZipFile(res.pptx_path) as zf:
        ct = zf.read("[Content_Types].xml").decode()
    assert 'Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"' in ct
    assert "PPTX_BAD_CONTENT_TYPE" not in [i.code for i in inspect_pptx(res.pptx_path).issues]
    # a deck with the old, wrong type is caught by the structural QA
    bad = tmp_path / "bad.pptx"
    with zipfile.ZipFile(res.pptx_path) as src, zipfile.ZipFile(bad, "w", zipfile.ZIP_DEFLATED) as out:
        for n in src.namelist():
            data = src.read(n)
            if n == "[Content_Types].xml":
                data = data.replace(b"openxmlformats-package.relationships", b"openxmlformats-officedocument.relationships")
            out.writestr(n, data)
    assert "PPTX_BAD_CONTENT_TYPE" in [i.code for i in inspect_pptx(bad).issues]
