"""Versioned DeckSpec contract separating presentation content from PPTX geometry."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

from domain.ai_studio.models import IssueSeverity, ValidationIssue, _is_list

DECK_SPEC_SCHEMA_VERSION = 1


def _split_extra(raw: Mapping[str, Any], known: set[str]) -> Dict[str, Any]:
    return {k: v for k, v in raw.items() if k not in known}


def _hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    s = hex_color.strip().lstrip("#")
    if len(s) != 6:
        return (0.0, 0.0, 0.0)
    try:
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
    except ValueError:
        return (0.0, 0.0, 0.0)
    return (r, g, b)


# A deck spec comes from a chatbot reply or a hand-edited file: a field of the wrong type falls
# back to its default (the validators then report anything that matters, in plain words)
# instead of raising a Python error at the teacher (HPB-011 / HP-018).


def _as_list(value: Any) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def _as_float(value: Any, default: float) -> float:
    if isinstance(value, bool):
        return default
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return num if math.isfinite(num) else default


def _as_int(value: Any, default: int) -> int:
    num = _as_float(value, float("nan"))
    if not math.isfinite(num) or abs(num) > 1_000_000:
        return default
    return int(round(num))


def _rel_luminance(hex_color: str) -> float:
    def chan(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Compute WCAG 2.x contrast ratio between two #RRGGBB colors."""
    l1 = _rel_luminance(fg_hex)
    l2 = _rel_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


@dataclass
class DeckThemeTokens:
    name: str = "studio_light"
    bg_hex: str = "FFFFFF"
    surface_hex: str = "F4F6FA"
    text_hex: str = "141824"
    muted_hex: str = "556078"
    accent_hex: str = "2563EB"
    accent_alt_hex: str = "0E7C4B"
    warning_hex: str = "9A5B00"
    code_bg_hex: str = "F1F5F9"
    heading_font: str = "Segoe UI"
    body_font: str = "Segoe UI"
    code_font: str = "Cascadia Mono"
    title_size_pt: int = 30
    body_size_pt: int = 20
    code_size_pt: int = 14
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "name": self.name,
                "bg_hex": self.bg_hex,
                "surface_hex": self.surface_hex,
                "text_hex": self.text_hex,
                "muted_hex": self.muted_hex,
                "accent_hex": self.accent_hex,
                "accent_alt_hex": self.accent_alt_hex,
                "warning_hex": self.warning_hex,
                "code_bg_hex": self.code_bg_hex,
                "heading_font": self.heading_font,
                "body_font": self.body_font,
                "code_font": self.code_font,
                "title_size_pt": int(self.title_size_pt),
                "body_size_pt": int(self.body_size_pt),
                "code_size_pt": int(self.code_size_pt),
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "DeckThemeTokens":
        known = {
            "name",
            "bg_hex",
            "surface_hex",
            "text_hex",
            "muted_hex",
            "accent_hex",
            "accent_alt_hex",
            "warning_hex",
            "code_bg_hex",
            "heading_font",
            "body_font",
            "code_font",
            "title_size_pt",
            "body_size_pt",
            "code_size_pt",
        }
        return cls(
            name=str(raw.get("name", "studio_light")),
            bg_hex=str(raw.get("bg_hex", "FFFFFF")),
            surface_hex=str(raw.get("surface_hex", "F4F6FA")),
            text_hex=str(raw.get("text_hex", "141824")),
            muted_hex=str(raw.get("muted_hex", "556078")),
            accent_hex=str(raw.get("accent_hex", "2563EB")),
            accent_alt_hex=str(raw.get("accent_alt_hex", "0E7C4B")),
            warning_hex=str(raw.get("warning_hex", "9A5B00")),
            code_bg_hex=str(raw.get("code_bg_hex", "F1F5F9")),
            heading_font=str(raw.get("heading_font", "Segoe UI")),
            body_font=str(raw.get("body_font", "Segoe UI")),
            code_font=str(raw.get("code_font", "Cascadia Mono")),
            title_size_pt=_as_int(raw.get("title_size_pt", 30), 30),
            body_size_pt=_as_int(raw.get("body_size_pt", 20), 20),
            code_size_pt=_as_int(raw.get("code_size_pt", 14), 14),
            extra=_split_extra(raw, known),
        )


DECK_THEME_PRESETS: Dict[str, DeckThemeTokens] = {
    "studio_light": DeckThemeTokens(),
    "slate_clean": DeckThemeTokens(
        name="slate_clean",
        bg_hex="F8FAFC",
        surface_hex="E2E8F0",
        text_hex="0F172A",
        muted_hex="475569",
        accent_hex="0F766E",
        accent_alt_hex="1D4ED8",
        warning_hex="B45309",
        code_bg_hex="E2E8F0",
    ),
    "high_contrast": DeckThemeTokens(
        name="high_contrast",
        bg_hex="FFFFFF",
        surface_hex="F3F4F6",
        text_hex="000000",
        muted_hex="1F2937",
        accent_hex="0044CC",
        accent_alt_hex="006633",
        warning_hex="7C2D12",
        code_bg_hex="F3F4F6",
        title_size_pt=32,
        body_size_pt=22,
        code_size_pt=16,
    ),
    "chalk_dark": DeckThemeTokens(
        name="chalk_dark",
        bg_hex="111827",
        surface_hex="1F2937",
        text_hex="F9FAFB",
        muted_hex="CBD5E1",
        accent_hex="60A5FA",
        accent_alt_hex="34D399",
        warning_hex="FBBF24",
        code_bg_hex="0F172A",
    ),
}


@dataclass
class CodeBlockSpec:
    language: str
    code: str
    caption: str = ""
    highlight_lines: List[int] = field(default_factory=list)


@dataclass
class TableSpec:
    headers: List[str] = field(default_factory=list)
    rows: List[List[str]] = field(default_factory=list)
    caption: str = ""


@dataclass
class ChartSeries:
    name: str
    values: List[float] = field(default_factory=list)


@dataclass
class ChartSpec:
    title: str
    kind: str = "bar"  # bar | line
    categories: List[str] = field(default_factory=list)
    series: List[ChartSeries] = field(default_factory=list)
    x_axis_label: str = ""
    y_axis_label: str = ""


@dataclass
class ShapeSpec:
    kind: str = "roundRect"  # rect | roundRect | ellipse | rightArrow | line
    text: str = ""
    role: str = "card"  # card | accent | warning | equation | arrow | label | connector
    x_pct: float = 0.08
    y_pct: float = 0.25
    w_pct: float = 0.26
    h_pct: float = 0.22
    #: lines only: the box runs top-left to bottom-right; "h" mirrors it left-right, "v" top-bottom.
    #: A line with role "arrow" has its arrowhead at the end the flip leaves it at.
    flip: str = ""


@dataclass
class ImageSpec:
    path_or_url: str
    alt_text: str
    provenance: str = ""
    caption: str = ""


@dataclass
class VideoSlideSpec:
    title: str
    creator: str
    url: str = ""
    local_path: str = ""
    start_time: str = "00:00"
    end_time: str = ""
    is_external_link: bool = True
    requires_internet: bool = True
    playback_note: str = ""
    offline_fallback_summary: str = ""


@dataclass
class PresenterCueSpec:
    action: str  # switch_to_code | switch_to_board | start_poll | run_file
    target: str = ""
    note: str = ""


@dataclass
class SlideSpec:
    slide_id: str
    layout: str  # title | bullets | two_column | code_compare | chart_table | shapes_diagram | media | poll | citations
    title: str
    subtitle: str = ""
    bullets: List[str] = field(default_factory=list)
    right_bullets: List[str] = field(default_factory=list)
    code_blocks: List[CodeBlockSpec] = field(default_factory=list)
    table: Optional[TableSpec] = None
    chart: Optional[ChartSpec] = None
    shapes: List[ShapeSpec] = field(default_factory=list)
    equations: List[str] = field(default_factory=list)
    image: Optional[ImageSpec] = None
    media: Optional[VideoSlideSpec] = None
    speaker_notes: str = ""
    shareable_notes: str = ""
    builds: List[str] = field(default_factory=list)  # click-triggered steps
    hidden: bool = False
    citations: List[str] = field(default_factory=list)
    presenter_cues: List[PresenterCueSpec] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def prose_word_count(self) -> int:
        chunks = [self.title, self.subtitle, *self.bullets, *self.right_bullets]
        return sum(len(str(c).split()) for c in chunks if c)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "slide_id": self.slide_id,
                "layout": self.layout,
                "title": self.title,
                "subtitle": self.subtitle,
                "bullets": list(self.bullets),
                "right_bullets": list(self.right_bullets),
                "code_blocks": [
                    {
                        "language": cb.language,
                        "code": cb.code,
                        "caption": cb.caption,
                        "highlight_lines": list(cb.highlight_lines),
                    }
                    for cb in self.code_blocks
                ],
                "table": (
                    {"headers": list(self.table.headers), "rows": [list(r) for r in self.table.rows], "caption": self.table.caption}
                    if self.table
                    else None
                ),
                "chart": (
                    {
                        "title": self.chart.title,
                        "kind": self.chart.kind,
                        "categories": list(self.chart.categories),
                        "series": [{"name": s.name, "values": list(s.values)} for s in self.chart.series],
                        "x_axis_label": self.chart.x_axis_label,
                        "y_axis_label": self.chart.y_axis_label,
                    }
                    if self.chart
                    else None
                ),
                "shapes": [
                    {
                        "kind": sh.kind,
                        "text": sh.text,
                        "role": sh.role,
                        "x_pct": sh.x_pct,
                        "y_pct": sh.y_pct,
                        "w_pct": sh.w_pct,
                        "h_pct": sh.h_pct,
                        **({"flip": sh.flip} if sh.flip else {}),
                    }
                    for sh in self.shapes
                ],
                "equations": list(self.equations),
                "image": (
                    {
                        "path_or_url": self.image.path_or_url,
                        "alt_text": self.image.alt_text,
                        "provenance": self.image.provenance,
                        "caption": self.image.caption,
                    }
                    if self.image
                    else None
                ),
                "media": (
                    {
                        "title": self.media.title,
                        "creator": self.media.creator,
                        "url": self.media.url,
                        "local_path": self.media.local_path,
                        "start_time": self.media.start_time,
                        "end_time": self.media.end_time,
                        "is_external_link": self.media.is_external_link,
                        "requires_internet": self.media.requires_internet,
                        "playback_note": self.media.playback_note,
                        "offline_fallback_summary": self.media.offline_fallback_summary,
                    }
                    if self.media
                    else None
                ),
                "speaker_notes": self.speaker_notes,
                "shareable_notes": self.shareable_notes,
                "builds": list(self.builds),
                "hidden": bool(self.hidden),
                "citations": list(self.citations),
                "presenter_cues": [
                    {"action": c.action, "target": c.target, "note": c.note} for c in self.presenter_cues
                ],
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "SlideSpec":
        known = {
            "slide_id",
            "layout",
            "title",
            "subtitle",
            "bullets",
            "right_bullets",
            "code_blocks",
            "table",
            "chart",
            "shapes",
            "equations",
            "image",
            "media",
            "speaker_notes",
            "shareable_notes",
            "builds",
            "hidden",
            "citations",
            "presenter_cues",
        }
        code_blocks = [
            CodeBlockSpec(
                language=str(cb.get("language", "python")),
                code=str(cb.get("code", "")),
                caption=str(cb.get("caption", "")),
                highlight_lines=[
                    _as_int(x, 0) for x in _as_list(cb.get("highlight_lines")) if _as_int(x, 0) > 0
                ],
            )
            for cb in _as_list(raw.get("code_blocks"))
            if isinstance(cb, Mapping)
        ]
        tbl_raw = raw.get("table")
        table = (
            TableSpec(
                headers=[str(h) for h in _as_list(tbl_raw.get("headers"))],
                rows=[[str(c) for c in _as_list(r)] for r in _as_list(tbl_raw.get("rows"))],
                caption=str(tbl_raw.get("caption", "")),
            )
            if isinstance(tbl_raw, Mapping)
            else None
        )
        ch_raw = raw.get("chart")
        chart = (
            ChartSpec(
                title=str(ch_raw.get("title", "")),
                kind=str(ch_raw.get("kind", "bar")),
                categories=[str(c) for c in _as_list(ch_raw.get("categories"))],
                series=[
                    ChartSeries(
                        name=str(s.get("name", "")),
                        values=[_as_float(v, 0.0) for v in _as_list(s.get("values"))],
                    )
                    for s in _as_list(ch_raw.get("series"))
                    if isinstance(s, Mapping)
                ],
                x_axis_label=str(ch_raw.get("x_axis_label", "")),
                y_axis_label=str(ch_raw.get("y_axis_label", "")),
            )
            if isinstance(ch_raw, Mapping)
            else None
        )
        shapes = [
            ShapeSpec(
                kind=str(sh.get("kind", "roundRect")),
                text=str(sh.get("text", "")),
                role=str(sh.get("role", "card")),
                x_pct=_as_float(sh.get("x_pct", 0.08), 0.08),
                y_pct=_as_float(sh.get("y_pct", 0.25), 0.25),
                w_pct=_as_float(sh.get("w_pct", 0.26), 0.26),
                h_pct=_as_float(sh.get("h_pct", 0.22), 0.22),
                flip=str(sh.get("flip", "")),
            )
            for sh in _as_list(raw.get("shapes"))
            if isinstance(sh, Mapping)
        ]
        img_raw = raw.get("image")
        image = (
            ImageSpec(
                path_or_url=str(img_raw.get("path_or_url", "")),
                alt_text=str(img_raw.get("alt_text", "")),
                provenance=str(img_raw.get("provenance", "")),
                caption=str(img_raw.get("caption", "")),
            )
            if isinstance(img_raw, Mapping)
            else None
        )
        med_raw = raw.get("media")
        media = (
            VideoSlideSpec(
                title=str(med_raw.get("title", "")),
                creator=str(med_raw.get("creator", "")),
                url=str(med_raw.get("url", "")),
                local_path=str(med_raw.get("local_path", "")),
                start_time=str(med_raw.get("start_time", "00:00")),
                end_time=str(med_raw.get("end_time", "")),
                is_external_link=bool(med_raw.get("is_external_link", True)),
                requires_internet=bool(med_raw.get("requires_internet", True)),
                playback_note=str(med_raw.get("playback_note", "")),
                offline_fallback_summary=str(med_raw.get("offline_fallback_summary", "")),
            )
            if isinstance(med_raw, Mapping)
            else None
        )
        cues = [
            PresenterCueSpec(
                action=str(c.get("action", "")),
                target=str(c.get("target", "")),
                note=str(c.get("note", "")),
            )
            for c in _as_list(raw.get("presenter_cues"))
            if isinstance(c, Mapping)
        ]
        return cls(
            slide_id=str(raw.get("slide_id", "")),
            layout=str(raw.get("layout", "bullets")),
            title=str(raw.get("title", "")),
            subtitle=str(raw.get("subtitle", "")),
            bullets=[str(b) for b in raw.get("bullets", [])] if _is_list(raw.get("bullets")) else [],
            right_bullets=[str(b) for b in raw.get("right_bullets", [])] if _is_list(raw.get("right_bullets")) else [],
            code_blocks=code_blocks,
            table=table,
            chart=chart,
            shapes=shapes,
            equations=[str(e) for e in raw.get("equations", [])] if _is_list(raw.get("equations")) else [],
            image=image,
            media=media,
            speaker_notes=str(raw.get("speaker_notes", "")),
            shareable_notes=str(raw.get("shareable_notes", "")),
            builds=[str(b) for b in raw.get("builds", [])] if _is_list(raw.get("builds")) else [],
            hidden=bool(raw.get("hidden", False)),
            citations=[str(c) for c in raw.get("citations", [])] if _is_list(raw.get("citations")) else [],
            presenter_cues=cues,
            extra=_split_extra(raw, known),
        )


@dataclass
class DeckSpec:
    schema_version: int = DECK_SPEC_SCHEMA_VERSION
    deck_id: str = ""
    title: str = ""
    audience: str = ""
    author: str = "ReplSlide AI Studio"
    theme: DeckThemeTokens = field(default_factory=DeckThemeTokens)
    slides: List[SlideSpec] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "schema_version": int(self.schema_version),
                "deck_id": self.deck_id,
                "title": self.title,
                "audience": self.audience,
                "author": self.author,
                "theme": self.theme.to_dict(),
                "slides": [s.to_dict() for s in self.slides],
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "DeckSpec":
        migrated = migrate_deck_spec(dict(raw))
        known = {"schema_version", "deck_id", "title", "audience", "author", "theme", "slides"}
        theme_raw = migrated.get("theme")
        theme = DeckThemeTokens.from_dict(theme_raw) if isinstance(theme_raw, Mapping) else DeckThemeTokens()
        slides = [SlideSpec.from_dict(s) for s in _as_list(migrated.get("slides")) if isinstance(s, Mapping)]
        return cls(
            schema_version=_as_int(migrated.get("schema_version"), DECK_SPEC_SCHEMA_VERSION),
            deck_id=str(migrated.get("deck_id", "")),
            title=str(migrated.get("title", "")),
            audience=str(migrated.get("audience", "")),
            author=str(migrated.get("author", "ReplSlide AI Studio")),
            theme=theme,
            slides=slides,
            extra=_split_extra(migrated, known),
        )


def migrate_deck_spec(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Migrate older DeckSpec dictionaries forward safely while preserving unknown fields."""
    out = dict(raw)
    ver = out.get("schema_version", 1)
    if not isinstance(ver, int) or ver < 1:
        ver = 1
    out["schema_version"] = max(ver, DECK_SPEC_SCHEMA_VERSION)
    return out


def validate_deck_spec(spec: DeckSpec) -> List[ValidationIssue]:
    """Validate DeckSpec schema, accessibility, density budgets, and provenance."""
    issues: List[ValidationIssue] = []
    if spec.schema_version < 1:
        issues.append(ValidationIssue("DECK_SCHEMA_VERSION", "Invalid schema_version.", IssueSeverity.ERROR, spec.deck_id))
    if not spec.title.strip():
        issues.append(ValidationIssue("DECK_EMPTY_TITLE", "Deck title must not be empty.", IssueSeverity.ERROR, spec.deck_id))
    if not spec.slides:
        issues.append(ValidationIssue("DECK_NO_SLIDES", "Deck must contain at least one slide.", IssueSeverity.ERROR, spec.deck_id))
        return issues

    if spec.theme.body_size_pt < 14:
        issues.append(
            ValidationIssue(
                "DECK_FONT_TOO_SMALL",
                f"Body font size {spec.theme.body_size_pt}pt is below 14pt readability minimum.",
                IssueSeverity.ERROR,
                spec.deck_id,
                "theme.body_size_pt",
            )
        )
    cr = contrast_ratio(spec.theme.text_hex, spec.theme.bg_hex)
    if cr < 4.5:
        issues.append(
            ValidationIssue(
                "DECK_LOW_CONTRAST",
                f"Text/background contrast ratio {cr:.2f}:1 is below WCAG AA 4.5:1.",
                IssueSeverity.ERROR,
                spec.deck_id,
                "theme",
            )
        )

    seen_ids: set[str] = set()
    prev_layout = ""
    layout_run = 0
    for idx, s in enumerate(spec.slides, start=1):
        sid = s.slide_id or f"slide_{idx}"
        if s.slide_id in seen_ids:
            issues.append(
                ValidationIssue("SLIDE_DUP_ID", f"Duplicate slide_id '{s.slide_id}'.", IssueSeverity.ERROR, sid)
            )
        if s.slide_id:
            seen_ids.add(s.slide_id)
        if not s.title.strip():
            issues.append(
                ValidationIssue("SLIDE_EMPTY_TITLE", f"Slide {idx} has an empty title.", IssueSeverity.ERROR, sid)
            )
        if s.prose_word_count() > 65:
            issues.append(
                ValidationIssue(
                    "SLIDE_DENSITY_HIGH",
                    f"Slide {idx} ('{s.title}') has {s.prose_word_count()} prose words (target <= 40-65).",
                    IssueSeverity.WARNING,
                    sid,
                )
            )
        for cb in s.code_blocks:
            if len(cb.code.splitlines()) > 16:
                issues.append(
                    ValidationIssue(
                        "SLIDE_CODE_TOO_LONG",
                        f"Slide {idx} has a {len(cb.code.splitlines())}-line code block (route >12-16 lines to editor).",
                        IssueSeverity.WARNING,
                        sid,
                    )
                )
        if s.image is not None:
            if not s.image.alt_text.strip():
                issues.append(
                    ValidationIssue("SLIDE_MISSING_ALT", f"Slide {idx} image lacks alt_text.", IssueSeverity.ERROR, sid)
                )
            if not s.image.provenance.strip():
                issues.append(
                    ValidationIssue("SLIDE_MISSING_PROVENANCE", f"Slide {idx} image lacks provenance.", IssueSeverity.WARNING, sid)
                )
        if s.media is not None and not (s.media.url.strip() or s.media.local_path.strip()):
            issues.append(
                ValidationIssue("SLIDE_MEDIA_MISSING_SOURCE", f"Slide {idx} media lacks url or local_path.", IssueSeverity.ERROR, sid)
            )
        if s.layout == prev_layout:
            layout_run += 1
            if layout_run == 4:  # once per run, not again for every slide after it
                issues.append(
                    ValidationIssue(
                        "SLIDE_LAYOUT_MONOTONY",
                        f"Slide {idx} is the 4th '{s.layout}' slide in a row; consider a different layout.",
                        IssueSeverity.WARNING,
                        sid,
                    )
                )
        else:
            prev_layout = s.layout
            layout_run = 1

    return issues
