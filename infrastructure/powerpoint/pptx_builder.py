"""Deterministic stdlib ECMA-376 OOXML PPTX builder from validated DeckSpec."""
from __future__ import annotations

import os
import tempfile
import zipfile
import zlib
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from core.xmltext import xml_escape, xml_number

from core.atomicio import atomic_write_text, replace_with_retry
from domain.ai_studio.deck_spec import (
    ChartSpec,
    DeckSpec,
    DeckThemeTokens,
    ShapeSpec,
    SlideSpec,
    TableSpec,
)
from infrastructure.powerpoint import pptx_parts

SLIDE_W_EMU = 12_192_000  # 13.333 in (16:9)
SLIDE_H_EMU = 6_858_000   # 7.5 in
MARGIN_X = 685_800
CONTENT_W = SLIDE_W_EMU - 2 * MARGIN_X

_PPTX_NS = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
)


@dataclass(frozen=True)
class PptxBuildResult:
    pptx_path: Path
    deckspec_path: Path
    slide_count: int
    hidden_slides: Tuple[int, ...]
    media_slides: Tuple[int, ...]
    chart_count: int
    table_count: int
    picture_count: int = 0
    missing_images: Tuple[str, ...] = ()  # slide ids whose image file was missing or not PNG/JPEG


def _clean_hex(hex_str: str, default: str = "141824") -> str:
    s = hex_str.strip().lstrip("#").upper()
    if len(s) == 6 and all(c in "0123456789ABCDEF" for c in s):
        return s
    return default


def _minimal_png_bytes(width: int = 320, height: int = 180, rgb: Tuple[int, int, int] = (37, 99, 235)) -> bytes:
    """Create a valid RGB PNG image without external dependencies for video poster frames."""
    r, g, b = rgb
    row = b"\x00" + bytes([r, g, b]) * width
    raw = row * height
    compressed = zlib.compress(raw, level=6)

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", compressed)
        + chunk(b"IEND", b"")
    )


def _themed_theme_xml(theme: DeckThemeTokens) -> str:
    bg = _clean_hex(theme.bg_hex, "FFFFFF")
    tx = _clean_hex(theme.text_hex, "141824")
    sf = _clean_hex(theme.surface_hex, "F4F6FA")
    mt = _clean_hex(theme.muted_hex, "556078")
    ac1 = _clean_hex(theme.accent_hex, "2563EB")
    ac2 = _clean_hex(theme.accent_alt_hex, "0E7C4B")
    ac3 = _clean_hex(theme.warning_hex, "9A5B00")
    line = (
        '<a:ln w="{w}" cap="flat" cmpd="sng" algn="ctr">'
        '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        '<a:prstDash val="solid"/><a:miter lim="800000"/></a:ln>'
    )
    solid = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="{xml_escape(theme.name)}">'
        "<a:themeElements>"
        f'<a:clrScheme name="{xml_escape(theme.name)}">'
        f'<a:dk1><a:srgbClr val="{tx}"/></a:dk1><a:lt1><a:srgbClr val="{bg}"/></a:lt1>'
        f'<a:dk2><a:srgbClr val="{mt}"/></a:dk2><a:lt2><a:srgbClr val="{sf}"/></a:lt2>'
        f'<a:accent1><a:srgbClr val="{ac1}"/></a:accent1><a:accent2><a:srgbClr val="{ac2}"/></a:accent2>'
        f'<a:accent3><a:srgbClr val="{ac3}"/></a:accent3><a:accent4><a:srgbClr val="CC2236"/></a:accent4>'
        f'<a:accent5><a:srgbClr val="7C3AED"/></a:accent5><a:accent6><a:srgbClr val="0891B2"/></a:accent6>'
        f'<a:hlink><a:srgbClr val="{ac1}"/></a:hlink><a:folHlink><a:srgbClr val="7C3AED"/></a:folHlink>'
        "</a:clrScheme>"
        f'<a:fontScheme name="{xml_escape(theme.name)}">'
        f'<a:majorFont><a:latin typeface="{xml_escape(theme.heading_font)}"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
        f'<a:minorFont><a:latin typeface="{xml_escape(theme.body_font)}"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont>'
        "</a:fontScheme>"
        '<a:fmtScheme name="Studio">'
        f"<a:fillStyleLst>{solid * 3}</a:fillStyleLst>"
        f"<a:lnStyleLst>{line.format(w=6350)}{line.format(w=12700)}{line.format(w=19050)}</a:lnStyleLst>"
        '<a:effectStyleLst>' + '<a:effectStyle><a:effectLst/></a:effectStyle>' * 3 + "</a:effectStyleLst>"
        f"<a:bgFillStyleLst>{solid * 3}</a:bgFillStyleLst>"
        "</a:fmtScheme>"
        "</a:themeElements>"
        "<a:objectDefaults/><a:extraClrSchemeLst/>"
        "</a:theme>\n"
    )


def _para_xml(
    text: str,
    *,
    font: str,
    size_pt: int,
    color_hex: str,
    bold: bool = False,
    italic: bool = False,
    align: str = "l",
    space_after_pt: int = 6,
) -> str:
    sz = max(1000, int(size_pt) * 100)
    b_attr = ' b="1"' if bold else ""
    i_attr = ' i="1"' if italic else ""
    clr = _clean_hex(color_hex)
    return (
        f'<a:p><a:pPr algn="{align}"><a:spcAft><a:spcPts val="{space_after_pt * 100}"/></a:spcAft></a:pPr>'
        f'<a:r><a:rPr lang="en-US" sz="{sz}"{b_attr}{i_attr} dirty="0">'
        f'<a:solidFill><a:srgbClr val="{clr}"/></a:solidFill>'
        f'<a:latin typeface="{xml_escape(font)}"/></a:rPr>'
        f"<a:t>{xml_escape(text)}</a:t></a:r></a:p>"
    )


def _textbox_xml(
    spid: int,
    name: str,
    x: int,
    y: int,
    cx: int,
    cy: int,
    paragraphs_xml: Sequence[str],
    *,
    fill_hex: Optional[str] = None,
    border_hex: Optional[str] = None,
    geom: str = "rect",
    ph_type: str = "",
    tight: bool = False,
    anchor: str = "",
) -> str:
    """``tight``: no inner margins and no wrapping (short labels inside arrows); ``anchor``: ctr centres text vertically."""
    ph = f'<p:ph type="{ph_type}"/>' if ph_type else ""
    fill = f'<a:solidFill><a:srgbClr val="{_clean_hex(fill_hex)}"/></a:solidFill>' if fill_hex else "<a:noFill/>"
    ln = (
        f'<a:ln w="12700"><a:solidFill><a:srgbClr val="{_clean_hex(border_hex)}"/></a:solidFill></a:ln>'
        if border_hex
        else '<a:ln><a:noFill/></a:ln>'
    )
    body = "\n          ".join(paragraphs_xml) or '<a:p><a:endParaRPr lang="en-US"/></a:p>'
    return (
        "      <p:sp>\n"
        f'        <p:nvSpPr><p:cNvPr id="{spid}" name="{xml_escape(name)}"/><p:cNvSpPr txBox="1"/><p:nvPr>{ph}</p:nvPr></p:nvSpPr>\n'
        "        <p:spPr>\n"
        f'          <a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>\n'
        f'          <a:prstGeom prst="{geom}"><a:avLst/></a:prstGeom>\n'
        f"          {fill}\n          {ln}\n"
        "        </p:spPr>\n"
        + (
            '        <p:txBody><a:bodyPr wrap="none" lIns="0" tIns="0" rIns="0" bIns="0" anchor="ctr"/><a:lstStyle/>\n'
            if tight
            else f'        <p:txBody><a:bodyPr wrap="square" lIns="91440" tIns="68580" rIns="91440" bIns="68580"{f" anchor={chr(34)}{anchor}{chr(34)}" if anchor else ""}/><a:lstStyle/>\n'
        )
        + f"          {body}\n"
        "        </p:txBody>\n"
        "      </p:sp>"
    )


def _table_xml(
    frame_id: int,
    name: str,
    table: TableSpec,
    x: int,
    y: int,
    cx: int,
    cy: int,
    theme: DeckThemeTokens,
) -> str:
    ncols = max(1, len(table.headers) if table.headers else (len(table.rows[0]) if table.rows else 1))
    col_w = cx // ncols
    all_rows: List[Tuple[bool, List[str]]] = []
    if table.headers:
        all_rows.append((True, list(table.headers)))
    for r in table.rows:
        padded = list(r[:ncols]) + [""] * max(0, ncols - len(r))
        all_rows.append((False, padded))
    if not all_rows:
        all_rows.append((False, [""] * ncols))
    row_h = max(360_000, cy // len(all_rows))
    grid_cols = "".join(f'<a:gridCol w="{col_w}"/>' for _ in range(ncols))

    rows_xml: List[str] = []
    for r_idx, (is_hdr, cells) in enumerate(all_rows):
        bg = theme.accent_hex if is_hdr else (theme.surface_hex if r_idx % 2 == 1 else theme.bg_hex)
        fg = theme.bg_hex if is_hdr else theme.text_hex
        tcs: List[str] = []
        for cell in cells:
            p = _para_xml(
                str(cell),
                font=theme.body_font,
                size_pt=max(14, theme.body_size_pt - 4),
                color_hex=fg,
                bold=is_hdr,
                space_after_pt=2,
            )
            tcs.append(
                "<a:tc>"
                f"<a:txBody><a:bodyPr/><a:lstStyle/>{p}</a:txBody>"
                '<a:tcPr marL="68580" marR="68580" marT="45720" marB="45720">'
                f'<a:solidFill><a:srgbClr val="{_clean_hex(bg)}"/></a:solidFill>'
                "</a:tcPr>"
                "</a:tc>"
            )
        rows_xml.append(f'<a:tr h="{row_h}">{"".join(tcs)}</a:tr>')

    return (
        "      <p:graphicFrame>\n"
        f'        <p:nvGraphicFramePr><p:cNvPr id="{frame_id}" name="{xml_escape(name)}"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>\n'
        f'        <p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></p:xfrm>\n'
        '        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">\n'
        f'          <a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>{grid_cols}</a:tblGrid>{"".join(rows_xml)}</a:tbl>\n'
        "        </a:graphicData></a:graphic>\n"
        "      </p:graphicFrame>"
    )


def _title_slide_size(title: str, base_pt: int) -> int:
    """Point size for a title-slide heading that keeps it inside its box.

    The box holds two lines at base+8; a question-length title would wrap to a third line and run into the
    subtitle, so longer titles step down in size.
    """
    n = len(title or "")
    if n <= 48:
        return base_pt + 8
    if n <= 80:
        return base_pt + 2
    return max(base_pt - 4, 20)


def _chart_xml(chart: ChartSpec, theme: DeckThemeTokens) -> str:
    cats = chart.categories or [f"Item {i + 1}" for i in range(max((len(s.values) for s in chart.series), default=1))]
    palette = [
        _clean_hex(theme.accent_hex, "2563EB"),
        _clean_hex(theme.accent_alt_hex, "0E7C4B"),
        _clean_hex(theme.warning_hex, "9A5B00"),
        "7C3AED",
    ]
    cat_pts = "".join(f'<c:pt idx="{i}"><c:v>{xml_escape(c)}</c:v></c:pt>' for i, c in enumerate(cats))
    cat_cache = f'<c:cat><c:strRef><c:f>Sheet1!$A$2:$A${len(cats) + 1}</c:f><c:strCache><c:ptCount val="{len(cats)}"/>{cat_pts}</c:strCache></c:strRef></c:cat>'

    series_xml: List[str] = []
    for s_idx, ser in enumerate(chart.series):
        clr = palette[s_idx % len(palette)]
        vals = [ser.values[i] if i < len(ser.values) else 0.0 for i in range(len(cats))]
        val_pts = "".join(f'<c:pt idx="{i}"><c:v>{xml_number(v)}</c:v></c:pt>' for i, v in enumerate(vals))
        col_letter = chr(ord("B") + s_idx)
        series_xml.append(
            "<c:ser>"
            f'<c:idx val="{s_idx}"/><c:order val="{s_idx}"/>'
            f'<c:tx><c:strRef><c:f>Sheet1!${col_letter}$1</c:f><c:strCache><c:ptCount val="1"/><c:pt idx="0"><c:v>{xml_escape(ser.name)}</c:v></c:pt></c:strCache></c:strRef></c:tx>'
            f'<c:spPr><a:solidFill><a:srgbClr val="{clr}"/></a:solidFill></c:spPr>'
            f"{cat_cache}"
            f'<c:val><c:numRef><c:f>Sheet1!${col_letter}$2:${col_letter}${len(cats) + 1}</c:f><c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="{len(cats)}"/>{val_pts}</c:numCache></c:numRef></c:val>'
            # Straight segments: PowerPoint's smoothing overshoots steep data and draws values below zero.
            + ('<c:smooth val="0"/>' if chart.kind == "line" else "")
            + "</c:ser>"
        )

    if chart.kind == "line":
        plot_elem = (
            "<c:lineChart><c:grouping val=\"standard\"/><c:varyColors val=\"0\"/>"
            + "".join(series_xml)
            + '<c:marker val="1"/><c:axId val="101"/><c:axId val="102"/></c:lineChart>'
        )
    else:
        plot_elem = (
            '<c:barChart><c:barDir val="col"/><c:grouping val="clustered"/><c:varyColors val="0"/>'
            + "".join(series_xml)
            + '<c:axId val="101"/><c:axId val="102"/></c:barChart>'
        )

    title_xml = (
        "<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/>"
        f"{_para_xml(chart.title, font=theme.heading_font, size_pt=14, color_hex=theme.text_hex, bold=True, align='ctr', space_after_pt=0)}"
        "</c:rich></c:tx><c:overlay val=\"0\"/></c:title>"
    )

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<c:lang val=\"en-US\"/><c:roundedCorners val=\"0\"/>"
        "<c:chart>"
        f"{title_xml}"
        "<c:autoTitleDeleted val=\"0\"/>"
        "<c:plotArea><c:layout/>"
        f"{plot_elem}"
        '<c:catAx><c:axId val="101"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/>'
        '<c:axPos val="b"/><c:crossAx val="102"/><c:crosses val="autoZero"/></c:catAx>'
        '<c:valAx><c:axId val="102"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/>'
        '<c:axPos val="l"/><c:majorGridlines/><c:crossAx val="101"/><c:crosses val="autoZero"/></c:valAx>'
        "</c:plotArea>"
        '<c:legend><c:legendPos val="b"/><c:overlay val="0"/></c:legend>'
        '<c:plotVisOnly val="1"/>'
        "</c:chart></c:chartSpace>\n"
    )


def _chart_frame_xml(frame_id: int, name: str, rel_id: str, x: int, y: int, cx: int, cy: int) -> str:
    return (
        "      <p:graphicFrame>\n"
        f'        <p:nvGraphicFramePr><p:cNvPr id="{frame_id}" name="{xml_escape(name)}"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>\n'
        f'        <p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></p:xfrm>\n'
        '        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">\n'
        f'          <c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="{rel_id}"/>\n'
        "        </a:graphicData></a:graphic>\n"
        "      </p:graphicFrame>"
    )


def image_size(data: bytes) -> Optional[Tuple[int, int]]:
    """(width, height) of a PNG or JPEG from its header, or None for anything else."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return (w, h) if w and h else None
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            seg = struct.unpack(">H", data[i + 2 : i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return (w, h) if w and h else None
            i += 2 + seg
    return None


def _fit_box(img_w: int, img_h: int, x: int, y: int, cx: int, cy: int) -> Tuple[int, int, int, int]:
    k = min(cx / img_w, cy / img_h)
    w, h = int(img_w * k), int(img_h * k)
    return x + (cx - w) // 2, y + (cy - h) // 2, w, h


def _picture_xml(pic_id: int, name: str, descr: str, rel_id: str, x: int, y: int, cx: int, cy: int) -> str:
    """An embedded, editable picture with alt text (descr) for screen readers."""
    return (
        "      <p:pic>\n"
        "        <p:nvPicPr>\n"
        f'          <p:cNvPr id="{pic_id}" name="{xml_escape(name)}" descr="{xml_escape(descr, {chr(34): "&quot;"})}"/>\n'
        '          <p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>\n'
        "          <p:nvPr/>\n"
        "        </p:nvPicPr>\n"
        f'        <p:blipFill><a:blip r:embed="{rel_id}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>\n'
        "        <p:spPr>\n"
        f'          <a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>\n'
        '          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>\n'
        "        </p:spPr>\n"
        "      </p:pic>"
    )


def _video_pic_xml(
    pic_id: int,
    name: str,
    poster_rel_id: str,
    video_rel_id: str,
    x: int,
    y: int,
    cx: int,
    cy: int,
) -> str:
    return (
        "      <p:pic>\n"
        "        <p:nvPicPr>\n"
        f'          <p:cNvPr id="{pic_id}" name="{xml_escape(name)}"/>\n'
        '          <p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>\n'
        f'          <p:nvPr><a:videoFile r:link="{video_rel_id}"/></p:nvPr>\n'
        "        </p:nvPicPr>\n"
        f'        <p:blipFill><a:blip r:embed="{poster_rel_id}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>\n'
        "        <p:spPr>\n"
        f'          <a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>\n'
        '          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>\n'
        "        </p:spPr>\n"
        "      </p:pic>"
    )


def _bullet_build_timing(shape_id: int, count: int) -> str:
    if count <= 0:
        return ""
    ids = iter(range(3, 10_000))
    clicks: List[str] = []
    for para in range(count):
        outer, group, effect, setter, fade = (next(ids) for _ in range(5))
        target = f'<p:tgtEl><p:spTgt spid="{shape_id}"><p:txEl><p:pRg st="{para}" end="{para}"/></p:txEl></p:spTgt></p:tgtEl>'
        clicks.append(
            f'<p:par><p:cTn id="{outer}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst>'
            f'<p:par><p:cTn id="{group}" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
            f'<p:par><p:cTn id="{effect}" presetID="10" presetClass="entr" presetSubtype="0" fill="hold" grpId="0" nodeType="clickEffect">'
            '<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
            f'<p:set><p:cBhvr><p:cTn id="{setter}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>{target}'
            '<p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>'
            f'<p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="{fade}" dur="350"/>{target}</p:cBhvr></p:animEffect>'
            "</p:childTnLst></p:cTn></p:par>"
            "</p:childTnLst></p:cTn></p:par>"
            "</p:childTnLst></p:cTn></p:par>"
        )
    return (
        '  <p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
        '<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>'
        + "".join(clicks)
        + "</p:childTnLst></p:cTn>"
        '<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        '<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        "</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst>"
        f'<p:bldLst><p:bldP spid="{shape_id}" grpId="0" build="p"/></p:bldLst></p:timing>\n'
    )


def _format_notes_text(slide: SlideSpec) -> str:
    parts: List[str] = []
    if slide.shareable_notes.strip():
        parts.append("--- SHAREABLE NOTES ---\n" + slide.shareable_notes.strip())
    if slide.speaker_notes.strip():
        parts.append("--- PRESENTER ONLY ---\n" + slide.speaker_notes.strip())
    if slide.presenter_cues:
        cue_lines = [f"[Cue] {c.action}: {c.target} {c.note}".strip() for c in slide.presenter_cues]
        parts.append("--- PRESENTER CUES ---\n" + "\n".join(cue_lines))
    return "\n\n".join(parts)


def _fit_code_lines(code: str, width_emu: int, height_emu: int, size_pt: float, *, has_caption: bool) -> List[str]:
    """The code lines that fit the box once long lines wrap; the rest is replaced by a pointer line.

    Monospace glyphs are about 0.6 em wide and each line takes about 1.2 em plus 2 pt spacing.
    Without this a half-width Python block ran off the bottom of the slide (seen in a
    PowerPoint render of a generated lecture deck).
    """
    size = max(6.0, float(size_pt))
    inner_w_pt = max(1.0, (width_emu - 2 * 91440) / 12700)
    inner_h_pt = max(1.0, (height_emu - 2 * 68580) / 12700)
    cols = max(8, int(inner_w_pt / (0.64 * size)))
    line_h = 1.2 * size + 2
    budget = int(inner_h_pt / line_h) - (2 if has_caption else 0) - 1  # one row spare for rounding
    lines = code.splitlines()
    out: List[str] = []
    used = 0
    for i, line in enumerate(lines):
        rows = max(1, -(-len(line.expandtabs(4)) // cols))
        if used + rows > budget - (1 if i < len(lines) - 1 else 0):
            out.append(f"… +{len(lines) - i} lines in the editor")
            break
        out.append(line)
        used += rows
    return out


def _line_xml(spid: int, name: str, x: int, y: int, cx: int, cy: int, color_hex: str, *, flip: str = "", arrow: bool = False, width_emu: int = 22225) -> str:
    """A straight connector across its box: top-left to bottom-right, mirrored by ``flip``."""
    flips = ("" if "h" not in flip else ' flipH="1"') + ("" if "v" not in flip else ' flipV="1"')
    head = '<a:tailEnd type="triangle" w="med" len="med"/>' if arrow else ""
    return (
        "      <p:cxnSp>\n"
        f'        <p:nvCxnSpPr><p:cNvPr id="{spid}" name="{xml_escape(name)}"/><p:cNvCxnSpPr/><p:nvPr/></p:nvCxnSpPr>\n'
        "        <p:spPr>\n"
        f'          <a:xfrm{flips}><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>\n'
        '          <a:prstGeom prst="line"><a:avLst/></a:prstGeom>\n'
        f'          <a:ln w="{width_emu}"><a:solidFill><a:srgbClr val="{_clean_hex(color_hex)}"/></a:solidFill>{head}</a:ln>\n'
        "        </p:spPr>\n"
        "      </p:cxnSp>"
    )


def _shape_role_colors(sh: ShapeSpec, theme: DeckThemeTokens) -> Tuple[str, str, str]:
    if sh.role == "accent":
        return theme.accent_hex, theme.bg_hex, theme.accent_hex
    if sh.role == "warning":
        return theme.surface_hex, theme.warning_hex, theme.warning_hex
    if sh.role == "arrow":
        return theme.accent_alt_hex, theme.bg_hex, theme.accent_alt_hex
    return theme.surface_hex, theme.text_hex, theme.accent_hex


def build_pptx_from_deck_spec(
    spec: DeckSpec,
    dest_pptx: Path,
    *,
    deckspec_out: Optional[Path] = None,
) -> PptxBuildResult:
    """Convert a DeckSpec into a real, editable OOXML .pptx archive using pure stdlib."""
    import json

    dest = Path(dest_pptx)
    dest.parent.mkdir(parents=True, exist_ok=True)
    spec_path = deckspec_out or dest.with_suffix(".deckspec.json")
    atomic_write_text(spec_path, json.dumps(spec.to_dict(), indent=2, ensure_ascii=False))

    theme = spec.theme
    slides = spec.slides or [
        SlideSpec(slide_id="s1", layout="title", title=spec.title or "Untitled Deck", subtitle=spec.audience)
    ]

    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '  <Default Extension="xml" ContentType="application/xml"/>',
        '  <Default Extension="png" ContentType="image/png"/>',
        '  <Default Extension="jpeg" ContentType="image/jpeg"/>',
        '  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '  <Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '  <Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>',
    ]

    pres_rels = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        '  <Relationship Id="rIdMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>',
        '  <Relationship Id="rIdNotesMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="notesMasters/notesMaster1.xml"/>',
        '  <Relationship Id="rIdTheme1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>',
    ]

    sld_ids: List[str] = []
    chart_files: Dict[str, str] = {}
    media_files: Dict[str, bytes] = {}
    slide_payloads: List[Tuple[int, str, str, str]] = []  # (idx, slide_xml, slide_rels_xml, notes_xml)
    hidden_indices: List[int] = []
    media_indices: List[int] = []
    chart_counter = 0
    table_counter = 0
    poster_counter = 0
    picture_counter = 0
    missing_images: List[str] = []

    for idx, slide in enumerate(slides, start=1):
        content_types.append(
            f'  <Override PartName="/ppt/slides/slide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )
        content_types.append(
            f'  <Override PartName="/ppt/notesSlides/notesSlide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
        )
        pres_rels.append(
            f'  <Relationship Id="rId{idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{idx}.xml"/>'
        )
        sld_ids.append(f'    <p:sldId id="{255 + idx}" r:id="rId{idx}"/>')

        if slide.hidden:
            hidden_indices.append(idx)
        if slide.media is not None:
            media_indices.append(idx)

        sp_id = 2
        elements: List[str] = []
        s_rels: List[str] = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
            '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>',
            f'  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/>',
        ]
        next_rid = 3

        # Title box
        if slide.layout == "title":
            title_p = _para_xml(
                slide.title,
                font=theme.heading_font,
                size_pt=_title_slide_size(slide.title, theme.title_size_pt),
                color_hex=theme.text_hex,
                bold=True,
                align="ctr",
            )
            elements.append(
                _textbox_xml(sp_id, "Title", MARGIN_X, 1_750_000, CONTENT_W, 1_300_000, [title_p], ph_type="ctrTitle")
            )
            sp_id += 1
            sub_lines = [slide.subtitle] if slide.subtitle else []
            sub_lines.extend(slide.bullets[:3])
            if sub_lines:
                sub_ps = [
                    _para_xml(line, font=theme.body_font, size_pt=theme.body_size_pt, color_hex=theme.muted_hex, align="ctr")
                    for line in sub_lines
                ]
                elements.append(
                    _textbox_xml(sp_id, "Subtitle", MARGIN_X + 600_000, 3_300_000, CONTENT_W - 1_200_000, 1_800_000, sub_ps, ph_type="subTitle")
                )
                sp_id += 1
        else:
            title_p = _para_xml(
                slide.title,
                font=theme.heading_font,
                size_pt=theme.title_size_pt,
                color_hex=theme.text_hex,
                bold=True,
            )
            elements.append(_textbox_xml(sp_id, "Title", MARGIN_X, 420_000, CONTENT_W, 880_000, [title_p], ph_type="title"))
            sp_id += 1

        body_spid_for_build: Optional[int] = None
        build_count = 0

        if slide.layout != "title":
            # A content slide's subtitle (a poll's question, a lead-in line) sits under the title and pushes the
            # content down; before this it was dropped, so a poll slide showed its answers with no question.
            sub_shift = 0
            if slide.subtitle.strip() and not slide.shapes and slide.media is None:
                sub_p = _para_xml(slide.subtitle, font=theme.body_font, size_pt=theme.body_size_pt, color_hex=theme.text_hex, bold=True)
                elements.append(_textbox_xml(sp_id, "Subtitle", MARGIN_X, 1_300_000, CONTENT_W, 640_000, [sub_p]))
                sp_id += 1
                sub_shift = 450_000
            top = 1_550_000 + sub_shift
            # Left/Primary bullets
            img_data: Optional[bytes] = None
            img_dims: Optional[Tuple[int, int]] = None
            if slide.image is not None and slide.image.path_or_url and not slide.media:
                ip = Path(slide.image.path_or_url)
                try:
                    img_data = ip.read_bytes() if ip.is_file() else None
                except OSError:
                    img_data = None
                img_dims = image_size(img_data) if img_data else None
                if img_dims is None:
                    img_data = None
                    missing_images.append(slide.slide_id)
            has_right = bool(slide.right_bullets or slide.code_blocks or slide.chart or slide.table or slide.media or img_data)
            if slide.bullets and not slide.shapes:
                bx = MARGIN_X
                bw = (CONTENT_W // 2 - 180_000) if has_right else CONTENT_W
                by = top
                bh = (4_400_000 - sub_shift)
                bps = [
                    _para_xml(f"• {b}", font=theme.body_font, size_pt=theme.body_size_pt, color_hex=theme.text_hex)
                    for b in slide.bullets
                ]
                body_spid_for_build = sp_id
                build_count = len(slide.builds) if slide.builds else 0
                elements.append(_textbox_xml(sp_id, "Body", bx, by, bw, bh, bps, ph_type="body"))
                sp_id += 1

            # Picture (generated or licensed image): right half beside bullets, else centred
            if img_data is not None and img_dims is not None:
                picture_counter += 1
                ext = "png" if img_data[:4] == b"\x89PNG" else "jpeg"
                pic_rel = f"rId{next_rid}"
                next_rid += 1
                media_files[f"ppt/media/picture_{picture_counter}.{ext}"] = img_data
                s_rels.append(
                    f'  <Relationship Id="{pic_rel}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/picture_{picture_counter}.{ext}"/>'
                )
                cap_h = 420_000 if slide.image.caption else 0
                if slide.bullets:
                    box = (MARGIN_X + CONTENT_W // 2 + 180_000, top, CONTENT_W // 2 - 180_000, (4_400_000 - sub_shift) - cap_h)
                else:
                    box = (MARGIN_X, 1_450_000 + sub_shift, CONTENT_W, (4_700_000 - sub_shift) - cap_h)
                px, py, pw, ph = _fit_box(img_dims[0], img_dims[1], *box)
                elements.append(_picture_xml(sp_id, f"Picture {picture_counter}", slide.image.alt_text, pic_rel, px, py, pw, ph))
                sp_id += 1
                if slide.image.caption:
                    cap = _para_xml(slide.image.caption, font=theme.body_font, size_pt=12, color_hex=theme.muted_hex, align="ctr")
                    elements.append(_textbox_xml(sp_id, "Picture Credit", box[0], py + ph + 60_000, box[2], cap_h, [cap]))
                    sp_id += 1

            # Right bullets
            if slide.right_bullets:
                rps = [
                    _para_xml(f"• {b}", font=theme.body_font, size_pt=theme.body_size_pt, color_hex=theme.text_hex)
                    for b in slide.right_bullets
                ]
                rx = MARGIN_X + CONTENT_W // 2 + 180_000
                rw = CONTENT_W // 2 - 180_000
                elements.append(
                    _textbox_xml(sp_id, "Right Column", rx, top, rw, (4_400_000 - sub_shift), rps, fill_hex=theme.surface_hex, border_hex=theme.accent_hex)
                )
                sp_id += 1

            # Code blocks (up to 2 side by side)
            if slide.code_blocks:
                n_cb = min(2, len(slide.code_blocks))
                for c_idx, cb in enumerate(slide.code_blocks[:2]):
                    if n_cb == 2:
                        cx = MARGIN_X + c_idx * (CONTENT_W // 2 + 150_000)
                        cw = CONTENT_W // 2 - 150_000
                        cy_pos = top
                        ch = (4_400_000 - sub_shift)
                    elif slide.bullets:
                        cx = MARGIN_X + CONTENT_W // 2 + 180_000
                        cw = CONTENT_W // 2 - 180_000
                        cy_pos = top
                        ch = (4_400_000 - sub_shift)
                    else:
                        cx = MARGIN_X
                        cw = CONTENT_W
                        cy_pos = top
                        ch = (4_400_000 - sub_shift)
                    cps: List[str] = []
                    if cb.caption:
                        cps.append(
                            _para_xml(cb.caption, font=theme.heading_font, size_pt=max(14, theme.code_size_pt), color_hex=theme.accent_hex, bold=True)
                        )
                    for line in _fit_code_lines(cb.code, cw, ch, theme.code_size_pt, has_caption=bool(cb.caption)):
                        cps.append(
                            _para_xml(line or " ", font=theme.code_font, size_pt=theme.code_size_pt, color_hex=theme.text_hex, space_after_pt=2)
                        )
                    elements.append(
                        _textbox_xml(
                            sp_id,
                            f"Code {c_idx + 1}",
                            cx,
                            cy_pos,
                            cw,
                            ch,
                            cps,
                            fill_hex=theme.code_bg_hex,
                            border_hex=theme.muted_hex,
                            geom="roundRect",
                        )
                    )
                    sp_id += 1

            # Native shapes diagram
            for sh in slide.shapes:
                if sh.kind == "line":
                    # connectors may be thin or flat, so they skip the box minimums
                    lx = int(max(0.0, min(1.0, sh.x_pct)) * SLIDE_W_EMU)
                    ly = int(max(0.0, min(1.0, sh.y_pct)) * SLIDE_H_EMU)
                    lw = int(max(0.0, min(1.0 - sh.x_pct, sh.w_pct)) * SLIDE_W_EMU)
                    lh = int(max(0.0, min(1.0 - sh.y_pct, sh.h_pct)) * SLIDE_H_EMU)
                    color = theme.accent_alt_hex if sh.role == "arrow" else theme.muted_hex
                    elements.append(_line_xml(sp_id, f"Connector {sp_id}", lx, ly, lw, lh, color, flip=sh.flip, arrow=sh.role == "arrow"))
                    sp_id += 1
                    continue
                if sh.role == "label":
                    # free text on the diagram: no box, wraps inside its area
                    size = max(12, theme.body_size_pt - 6)
                    lp = _para_xml(sh.text, font=theme.body_font, size_pt=size, color_hex=theme.muted_hex, align="ctr")
                    elements.append(
                        _textbox_xml(
                            sp_id, f"Label {sp_id}",
                            int(max(0.0, min(0.95, sh.x_pct)) * SLIDE_W_EMU), int(max(0.18, min(0.92, sh.y_pct)) * SLIDE_H_EMU),
                            int(max(0.03, min(0.9, sh.w_pct)) * SLIDE_W_EMU), int(max(0.04, min(0.3, sh.h_pct)) * SLIDE_H_EMU),
                            [lp],
                        )
                    )
                    sp_id += 1
                    continue
                sx = int(max(0.03, min(0.9, sh.x_pct)) * SLIDE_W_EMU)
                sy = int(max(0.21, min(0.85, sh.y_pct)) * SLIDE_H_EMU)
                sw = int(max(0.05, min(0.9, sh.w_pct)) * SLIDE_W_EMU)
                sh_h = int(max(0.06, min(0.75, sh.h_pct)) * SLIDE_H_EMU)
                bg_h, fg_h, br_h = _shape_role_colors(sh, theme)
                size = max(14, theme.body_size_pt - 2)
                is_arrow = sh.kind == "rightArrow"
                if is_arrow and sh.text:
                    # a narrow arrow wrapped "map" into "ma|p" (seen in a PowerPoint render):
                    # shrink the label to the arrow's width and keep it on one line
                    usable_pt = sw / 12700 * 0.8
                    size = max(9, min(size, int(usable_pt / (0.6 * max(1, len(sh.text))))))
                p = _para_xml(sh.text, font=theme.body_font, size_pt=size, color_hex=fg_h, bold=True, align="ctr")
                elements.append(
                    _textbox_xml(
                        sp_id,
                        f"Shape {sp_id}",
                        sx,
                        sy,
                        sw,
                        sh_h,
                        [p],
                        fill_hex=bg_h,
                        border_hex=br_h,
                        geom=sh.kind if sh.kind in {"rect", "roundRect", "ellipse", "rightArrow"} else "roundRect",
                        tight=is_arrow,
                        anchor="ctr",
                    )
                )
                sp_id += 1

            # Native Table
            if slide.table is not None:
                table_counter += 1
                tx = MARGIN_X + (CONTENT_W // 2 + 180_000 if (slide.chart or slide.bullets) else 0)
                tw = (CONTENT_W // 2 - 180_000) if (slide.chart or slide.bullets) else CONTENT_W
                elements.append(_table_xml(sp_id, f"Table {table_counter}", slide.table, tx, top, tw, (4_200_000 - sub_shift), theme))
                sp_id += 1

            # Native Chart
            if slide.chart is not None:
                chart_counter += 1
                chart_rel_id = f"rId{next_rid}"
                next_rid += 1
                chart_name = f"ppt/charts/chart{chart_counter}.xml"
                chart_files[chart_name] = _chart_xml(slide.chart, theme)
                content_types.append(
                    f'  <Override PartName="/{chart_name}" ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml"/>'
                )
                s_rels.append(
                    f'  <Relationship Id="{chart_rel_id}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" Target="../charts/chart{chart_counter}.xml"/>'
                )
                cx_pos = MARGIN_X
                cw = (CONTENT_W // 2 - 180_000) if (slide.table or slide.right_bullets) else CONTENT_W
                elements.append(_chart_frame_xml(sp_id, f"Chart {chart_counter}", chart_rel_id, cx_pos, top, cw, (4_300_000 - sub_shift)))
                sp_id += 1

            # Media / Video slide
            if slide.media is not None:
                poster_counter += 1
                poster_rel_id = f"rId{next_rid}"
                next_rid += 1
                video_rel_id = f"rId{next_rid}"
                next_rid += 1
                poster_path = f"ppt/media/poster_{poster_counter}.png"
                media_files[poster_path] = _minimal_png_bytes()
                s_rels.append(
                    f'  <Relationship Id="{poster_rel_id}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/poster_{poster_counter}.png"/>'
                )
                target_url = slide.media.url or slide.media.local_path
                mode_attr = ' TargetMode="External"' if slide.media.is_external_link else ""
                s_rels.append(
                    f'  <Relationship Id="{video_rel_id}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/video" Target="{xml_escape(target_url)}"{mode_attr}/>'
                )
                vx = MARGIN_X + (CONTENT_W // 2 + 180_000 if slide.bullets else 1_400_000)
                vw = (CONTENT_W // 2 - 180_000) if slide.bullets else (CONTENT_W - 2_800_000)
                elements.append(_video_pic_xml(sp_id, f"Video {poster_counter}", poster_rel_id, video_rel_id, vx, 1_650_000, vw, 2_700_000))
                sp_id += 1
                meta_lines = [
                    f"{slide.media.title} — {slide.media.creator}",
                    f"Timestamp: {slide.media.start_time}" + (f"–{slide.media.end_time}" if slide.media.end_time else ""),
                    ("External link (requires internet)" if slide.media.requires_internet else "Local media reference"),
                    slide.media.offline_fallback_summary or slide.media.playback_note,
                ]
                mps = [
                    _para_xml(m, font=theme.body_font, size_pt=14, color_hex=theme.text_hex, space_after_pt=3)
                    for m in meta_lines
                    if m
                ]
                elements.append(_textbox_xml(sp_id, "Media Meta", vx, 4_500_000, vw, 1_600_000, mps, fill_hex=theme.surface_hex, border_hex=theme.accent_hex))
                sp_id += 1

            # Equations strip
            if slide.equations and not slide.shapes:
                eq_ps = [
                    _para_xml(eq, font=theme.code_font, size_pt=max(16, theme.body_size_pt), color_hex=theme.accent_hex, bold=True, align="ctr")
                    for eq in slide.equations[:3]
                ]
                elements.append(
                    _textbox_xml(sp_id, "Equations", MARGIN_X, 5_650_000, CONTENT_W, 800_000, eq_ps, fill_hex=theme.surface_hex, border_hex=theme.accent_hex)
                )
                sp_id += 1

        s_rels.append("</Relationships>")
        timing_xml = _bullet_build_timing(body_spid_for_build, min(build_count, len(slide.bullets))) if (body_spid_for_build and build_count > 0) else ""
        show_attr = ' show="0"' if slide.hidden else ""
        slide_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f"<p:sld {_PPTX_NS}{show_attr}>\n"
            "  <p:cSld>\n"
            f'    <p:bg><p:bgPr><a:solidFill><a:srgbClr val="{_clean_hex(theme.bg_hex, "FFFFFF")}"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>\n'
            "    <p:spTree>\n"
            '      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>\n'
            "      <p:grpSpPr/>\n"
            + "\n".join(elements)
            + "\n    </p:spTree>\n"
            "  </p:cSld>\n"
            '  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>\n'
            f"{timing_xml}"
            "</p:sld>\n"
        )

        notes_body = _format_notes_text(slide)
        notes_ps = "\n".join(
            f'          <a:p><a:r><a:rPr lang="en-US"/><a:t>{xml_escape(ln)}</a:t></a:r></a:p>'
            for ln in notes_body.splitlines()
        ) or '          <a:p><a:endParaRPr lang="en-US"/></a:p>'
        notes_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f"<p:notes {_PPTX_NS}>\n"
            "  <p:cSld><p:spTree>\n"
            '    <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>\n'
            '    <p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="685800" y="4400550"/><a:ext cx="5486400" cy="3600450"/></a:xfrm></p:spPr>'
            f"<p:txBody><a:bodyPr/><a:lstStyle/>\n{notes_ps}\n    </p:txBody></p:sp>\n"
            "  </p:spTree></p:cSld>\n"
            '  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>\n'
            "</p:notes>\n"
        )
        slide_payloads.append((idx, slide_xml, "\n".join(s_rels) + "\n", notes_xml))

    content_types.extend(pptx_parts.CONTENT_TYPES_EXTRA)
    content_types.append("</Types>")
    pres_rels.append("</Relationships>")

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>\n'
        '  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>\n'
        "</Relationships>\n"
    )
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f"  <dc:title>{xml_escape(spec.title)}</dc:title>\n"
        f"  <dc:creator>{xml_escape(spec.author)}</dc:creator>\n"
        "</cp:coreProperties>\n"
    )
    pres_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f"<p:presentation {_PPTX_NS}>\n"
        '  <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rIdMaster1"/></p:sldMasterIdLst>\n'
        '  <p:notesMasterIdLst><p:notesMasterId r:id="rIdNotesMaster1"/></p:notesMasterIdLst>\n'
        "  <p:sldIdLst>\n" + "\n".join(sld_ids) + "\n  </p:sldIdLst>\n"
        f'  <p:sldSz cx="{SLIDE_W_EMU}" cy="{SLIDE_H_EMU}"/>\n'
        '  <p:notesSz cx="6858000" cy="9144000"/>\n'
        "</p:presentation>\n"
    )
    layout_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>\n'
        "</Relationships>\n"
    )

    fd, tmp_path = tempfile.mkstemp(prefix=f".{dest.stem}-", suffix=".pptx", dir=str(dest.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", "\n".join(content_types))
            zf.writestr("_rels/.rels", root_rels)
            zf.writestr("docProps/core.xml", core_xml)
            zf.writestr("ppt/presentation.xml", pres_xml)
            zf.writestr("ppt/_rels/presentation.xml.rels", "\n".join(pres_rels))
            zf.writestr("ppt/slideMasters/slideMaster1.xml", pptx_parts.slide_master_xml())
            zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", pptx_parts.slide_master_rels())
            zf.writestr("ppt/slideLayouts/slideLayout1.xml", pptx_parts.slide_layout_xml())
            zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels)
            zf.writestr("ppt/theme/theme1.xml", _themed_theme_xml(theme))
            zf.writestr("ppt/theme/theme2.xml", pptx_parts.theme_xml("Lecture Notes"))
            zf.writestr("ppt/notesMasters/notesMaster1.xml", pptx_parts.notes_master_xml())
            zf.writestr("ppt/notesMasters/_rels/notesMaster1.xml.rels", pptx_parts.notes_master_rels())

            for idx, s_xml, s_rels_xml, n_xml in slide_payloads:
                zf.writestr(f"ppt/slides/slide{idx}.xml", s_xml)
                zf.writestr(f"ppt/slides/_rels/slide{idx}.xml.rels", s_rels_xml)
                zf.writestr(f"ppt/notesSlides/notesSlide{idx}.xml", n_xml)
                zf.writestr(
                    f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                    f'  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/>\n'
                    '  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="../notesMasters/notesMaster1.xml"/>\n'
                    "</Relationships>\n",
                )

            for chart_arc, chart_body in chart_files.items():
                zf.writestr(chart_arc, chart_body)
            for media_arc, media_bytes in media_files.items():
                zf.writestr(media_arc, media_bytes)

        replace_with_retry(Path(tmp_path), dest)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)

    return PptxBuildResult(
        pptx_path=dest,
        deckspec_path=spec_path,
        slide_count=len(slides),
        hidden_slides=tuple(hidden_indices),
        media_slides=tuple(media_indices),
        chart_count=chart_counter,
        table_count=table_counter,
        picture_count=picture_counter,
        missing_images=tuple(missing_images),
    )
