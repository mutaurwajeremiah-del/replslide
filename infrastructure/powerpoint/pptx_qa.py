"""Structural, layout, collision, accessibility, and editability QA for generated PPTX decks."""
from __future__ import annotations

import posixpath
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from domain.ai_studio.deck_spec import DeckSpec, validate_deck_spec
from domain.ai_studio.models import IssueSeverity, ValidationIssue
from infrastructure.powerpoint.pptx_builder import SLIDE_H_EMU, SLIDE_W_EMU
from infrastructure.powerpoint.static_backend import extract_pptx_slides_stdlib


@dataclass
class PptxQaReport:
    ok: bool
    pptx_path: str
    slide_count: int
    hidden_slides: Tuple[int, ...]
    media_slides: Tuple[int, ...]
    animated_slides: Tuple[int, ...]
    native_text_shapes: int
    native_tables: int
    native_charts: int
    notes_present_count: int
    shareable_notes_count: int
    visual_render_status: str  # rendered | unavailable_offline | skipped
    rendered_pages: List[str] = field(default_factory=list)
    issues: List[ValidationIssue] = field(default_factory=list)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[1] if "}" in tag else tag


def _rects_overlap(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    if aw <= 0 or ah <= 0 or bw <= 0 or bh <= 0:
        return False
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def inspect_pptx(
    pptx_path: Path,
    *,
    spec: Optional[DeckSpec] = None,
    render_dir: Optional[Path] = None,
    soffice_path: str = "",
    visual_renderer: Optional[object] = None,
) -> PptxQaReport:
    """Audit a .pptx package for OOXML validity, geometry bounds, collisions, notes, and editability."""
    path = Path(pptx_path)
    issues: List[ValidationIssue] = []

    if spec is not None:
        issues.extend(validate_deck_spec(spec))

    if not path.is_file():
        issues.append(ValidationIssue("PPTX_MISSING", f"File not found: {path}", IssueSeverity.ERROR))
        return PptxQaReport(
            ok=False,
            pptx_path=str(path),
            slide_count=0,
            hidden_slides=(),
            media_slides=(),
            animated_slides=(),
            native_text_shapes=0,
            native_tables=0,
            native_charts=0,
            notes_present_count=0,
            shareable_notes_count=0,
            visual_render_status="skipped",
            issues=issues,
        )

    try:
        info, summaries = extract_pptx_slides_stdlib(path)
    except Exception as exc:
        issues.append(ValidationIssue("PPTX_INVALID_OPEN", f"Cannot open PPTX: {exc}", IssueSeverity.ERROR))
        return PptxQaReport(
            ok=False,
            pptx_path=str(path),
            slide_count=0,
            hidden_slides=(),
            media_slides=(),
            animated_slides=(),
            native_text_shapes=0,
            native_tables=0,
            native_charts=0,
            notes_present_count=0,
            shareable_notes_count=0,
            visual_render_status="skipped",
            issues=issues,
        )

    if spec is not None and len(summaries) != len(spec.slides):
        issues.append(
            ValidationIssue(
                "PPTX_SLIDE_COUNT_MISMATCH",
                f"Expected {len(spec.slides)} slides, found {len(summaries)}.",
                IssueSeverity.ERROR,
            )
        )

    native_shapes = 0
    native_tables = 0
    native_charts = 0
    animated_slides: List[int] = []
    notes_count = 0
    shareable_count = 0

    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        for req in ("[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml", "ppt/slideMasters/slideMaster1.xml"):
            if req not in names:
                issues.append(ValidationIssue("PPTX_MISSING_PART", f"Missing required OOXML part {req}.", IssueSeverity.ERROR))
        if "[Content_Types].xml" in names:
            # PowerPoint refuses the whole file when .rels parts carry the wrong content type
            # (LibreOffice and zip readers do not mind, so this is easy to miss)
            ct = zf.read("[Content_Types].xml").decode("utf-8", "replace")
            if 'Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"' not in ct:
                issues.append(ValidationIssue(
                    "PPTX_BAD_CONTENT_TYPE",
                    "Relationship parts do not use the package content type; PowerPoint will refuse to open this file.",
                    IssueSeverity.ERROR,
                ))

        for s_idx, summary in enumerate(summaries, start=1):
            slide_entry = f"ppt/slides/slide{s_idx}.xml"
            if slide_entry not in names:
                continue
            root = ET.fromstring(zf.read(slide_entry))
            if summary.build_steps > 0:
                animated_slides.append(s_idx)
            if summary.notes.strip():
                notes_count += 1
                if "--- SHAREABLE NOTES ---" in summary.notes:
                    shareable_count += 1

            # Check rel targets exist inside archive (unless External)
            rels_entry = f"ppt/slides/_rels/slide{s_idx}.xml.rels"
            if rels_entry in names:
                rels_root = ET.fromstring(zf.read(rels_entry))
                for rel in rels_root.iter():
                    if _local(rel.tag) == "Relationship":
                        if (rel.get("TargetMode") or "").lower() == "external":
                            continue
                        tgt = rel.get("Target") or ""
                        resolved = posixpath.normpath(posixpath.join("ppt/slides", tgt))
                        if resolved not in names:
                            issues.append(
                                ValidationIssue(
                                    "PPTX_BROKEN_REL",
                                    f"Slide {s_idx} references missing internal part '{resolved}'.",
                                    IssueSeverity.ERROR,
                                    f"slide_{s_idx}",
                                )
                            )

            boxes: List[Tuple[str, Tuple[int, int, int, int]]] = []
            slide_pics = 0
            slide_text_boxes = 0

            for node in root.iter():
                ltag = _local(node.tag)
                if ltag == "sp":
                    native_shapes += 1
                    slide_text_boxes += 1
                    xfrm = None
                    name_attr = ""
                    for sub in node.iter():
                        if _local(sub.tag) == "cNvPr" and not name_attr:
                            name_attr = sub.get("name", "shape")
                        if _local(sub.tag) == "xfrm":
                            xfrm = sub
                            break
                    if xfrm is not None:
                        off = next((c for c in xfrm if _local(c.tag) == "off"), None)
                        ext = next((c for c in xfrm if _local(c.tag) == "ext"), None)
                        if off is not None and ext is not None:
                            x = int(off.get("x", 0))
                            y = int(off.get("y", 0))
                            cx = int(ext.get("cx", 0))
                            cy = int(ext.get("cy", 0))
                            if x < 0 or y < 0 or x + cx > SLIDE_W_EMU + 50_000 or y + cy > SLIDE_H_EMU + 50_000:
                                issues.append(
                                    ValidationIssue(
                                        "PPTX_OUT_OF_BOUNDS",
                                        f"Slide {s_idx} element '{name_attr}' extends beyond slide canvas.",
                                        IssueSeverity.ERROR,
                                        f"slide_{s_idx}",
                                    )
                                )
                            boxes.append((name_attr or f"sp_{len(boxes)}", (x, y, cx, cy)))

                    # Check font sizes and rough text overflow
                    text_chars = 0
                    for sub in node.iter():
                        if _local(sub.tag) == "rPr" and sub.get("sz"):
                            sz = int(sub.get("sz", "2000"))
                            if sz < 1200:
                                issues.append(
                                    ValidationIssue(
                                        "PPTX_SMALL_FONT",
                                        f"Slide {s_idx} has text below 12pt ({sz/100:.0f}pt).",
                                        IssueSeverity.WARNING,
                                        f"slide_{s_idx}",
                                    )
                                )
                        elif _local(sub.tag) == "t" and sub.text:
                            text_chars += len(sub.text)
                    if text_chars > 950:
                        issues.append(
                            ValidationIssue(
                                "PPTX_TEXT_OVERFLOW_RISK",
                                f"Slide {s_idx} shape '{name_attr}' holds {text_chars} chars (overflow risk).",
                                IssueSeverity.WARNING,
                                f"slide_{s_idx}",
                            )
                        )
                elif ltag == "tbl":
                    native_tables += 1
                elif ltag == "chart":
                    native_charts += 1
                elif ltag == "pic":
                    slide_pics += 1

            # Check non-flattened editability: if a slide has a picture and zero text shapes (other than media slide)
            if slide_pics > 0 and slide_text_boxes == 0:
                issues.append(
                    ValidationIssue(
                        "PPTX_FLATTENED_SLIDE",
                        f"Slide {s_idx} contains only an image and zero editable text shapes.",
                        IssueSeverity.ERROR,
                        f"slide_{s_idx}",
                    )
                )

            # Pairwise bounding-box collision check (excluding intentional diagram arrows/overlays)
            for i in range(len(boxes)):
                n1, r1 = boxes[i]
                for j in range(i + 1, len(boxes)):
                    n2, r2 = boxes[j]
                    if n1.startswith("Shape ") and n2.startswith("Shape "):
                        continue
                    if _rects_overlap(r1, r2):
                        issues.append(
                            ValidationIssue(
                                "PPTX_SHAPE_COLLISION",
                                f"Slide {s_idx}: '{n1}' overlaps '{n2}'.",
                                IssueSeverity.WARNING,
                                f"slide_{s_idx}",
                            )
                        )

    if spec is not None and len(summaries) == len(spec.slides):
        for s_idx, (sp, sm) in enumerate(zip(spec.slides, summaries), start=1):
            if sp.title.strip() and sp.title.strip() not in sm.title:
                issues.append(
                    ValidationIssue(
                        "PPTX_TITLE_OMITTED",
                        f"Slide {s_idx} title '{sp.title}' missing from PPTX output.",
                        IssueSeverity.ERROR,
                        f"slide_{s_idx}",
                    )
                )
            if sp.hidden != sm.hidden:
                issues.append(
                    ValidationIssue(
                        "PPTX_HIDDEN_MISMATCH",
                        f"Slide {s_idx} hidden state mismatch (expected {sp.hidden}, got {sm.hidden}).",
                        IssueSeverity.ERROR,
                        f"slide_{s_idx}",
                    )
                )

    visual_status = "unavailable_offline"
    rendered_pages: List[str] = []
    if render_dir is not None and callable(visual_renderer):
        try:
            rendered_pages = [str(p) for p in visual_renderer(path, render_dir, soffice_path)]
            if rendered_pages:
                visual_status = "rendered"
        except Exception as exc:
            issues.append(
                ValidationIssue(
                    "PPTX_VISUAL_RENDER_FAILED",
                    f"Visual slide rendering failed: {exc}",
                    IssueSeverity.WARNING,
                )
            )

    has_errors = any(i.severity == IssueSeverity.ERROR for i in issues)
    return PptxQaReport(
        ok=not has_errors,
        pptx_path=str(path),
        slide_count=info.slide_count,
        hidden_slides=info.hidden_slides,
        media_slides=info.slides_with_media,
        animated_slides=tuple(animated_slides),
        native_text_shapes=native_shapes,
        native_tables=native_tables,
        native_charts=native_charts,
        notes_present_count=notes_count,
        shareable_notes_count=shareable_count,
        visual_render_status=visual_status,
        rendered_pages=rendered_pages,
        issues=issues,
    )
