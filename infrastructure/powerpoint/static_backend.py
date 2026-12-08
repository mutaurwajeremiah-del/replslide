from __future__ import annotations

# NOTE: OutlineBackend caches extracted notes and metadata during open_deck so navigation does not retain python-pptx objects.
import posixpath
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path, PurePath
from typing import Any, Callable, Mapping, Optional, Tuple

from contracts.enums import BackendMode, BlankKind, CapabilityName, CapabilityStatus
from contracts.errors import (
    FileCorruptionError,
    MissingDependencyError,
    ProcessExecutionError,
    ValidationError,
)
from contracts.view_states import Capability, SlideSummary
from core.atomicio import sha256_file
from domain.presentation_state import NavSnapshot
from infrastructure.powerpoint.backend import DeckInfo, PresentationBackend, ShowInfo

_OUTLINE_UNSUPPORTED_REASON = "Outline mode does not render slides."
_MEDIA_TOKENS: Tuple[str, ...] = ("p:video", "p:audio", "a:videoFile", "a:audioFile")
_MEDIA_LOCAL_TAGS: frozenset[str] = frozenset({"video", "audio", "videoFile", "audioFile"})


def _element_xml(element: Any) -> str:
    xml_attr = getattr(element, "xml", None)
    if isinstance(xml_attr, str):
        return xml_attr
    if isinstance(element, ET.Element):
        return ET.tostring(element, encoding="unicode")
    return ""


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    if ":" in tag:
        return tag.rsplit(":", 1)[1]
    return tag


def _slide_has_media(element: Any, xml_text: str) -> bool:
    if any(token in xml_text for token in _MEDIA_TOKENS):
        return True
    if hasattr(element, "iter"):
        for node in element.iter():
            tag = getattr(node, "tag", "")
            if isinstance(tag, str) and _local_name(tag) in _MEDIA_LOCAL_TAGS:
                return True
    return False


def _slide_has_timed_advance(element: Any, xml_text: str) -> bool:
    if "advTm=" in xml_text and "transition" in xml_text:
        return True
    if hasattr(element, "iter"):
        for node in element.iter():
            tag = getattr(node, "tag", "")
            if isinstance(tag, str) and _local_name(tag) == "transition":
                if node.get("advTm") is not None:
                    return True
    return False


def _slide_has_timing(element: Any, xml_text: str) -> bool:
    if "p:timing" in xml_text:
        return True
    if hasattr(element, "iter"):
        for node in element.iter():
            tag = getattr(node, "tag", "")
            if isinstance(tag, str) and _local_name(tag) == "timing":
                return True
    return False


class OutlineBackend:
    """Mode D read-only outline backend backed by python-pptx without COM."""

    def __init__(self) -> None:
        """Initialize an empty outline backend."""
        self._slide_count = 0
        self._slide = 0
        self._running = False
        self._end_of_show = False
        self._notes: Tuple[Optional[str], ...] = ()
        self._slides_with_animations: Tuple[int, ...] = ()

    @property
    def mode(self) -> BackendMode:
        """Return BackendMode.OUTLINE_ONLY."""
        return BackendMode.OUTLINE_ONLY

    def open_deck(self, path: Path) -> DeckInfo:
        """Read deck metadata, XML hints, and speaker notes read-only via python-pptx."""
        try:
            import pptx  # Lazy import so the module works without python-pptx installed.
        except ImportError as exc:
            raise MissingDependencyError(
                "NO_PYTHON_PPTX",
                "Reading slide text needs the python-pptx package.",
                cause=exc,
            ) from exc

        prs = pptx.Presentation(str(path))
        slides = list(prs.slides)
        hidden: list[int] = []
        media: list[int] = []
        timed: list[int] = []
        animated: list[int] = []
        notes_list: list[Optional[str]] = []

        for idx, slide in enumerate(slides, start=1):
            element = getattr(slide, "_element", None)
            if element is not None:
                if _is_hidden(element.get("show")):
                    hidden.append(idx)
                xml_text = _element_xml(element)
                if _slide_has_media(element, xml_text):
                    media.append(idx)
                if _slide_has_timed_advance(element, xml_text):
                    timed.append(idx)
                if _slide_has_timing(element, xml_text):
                    animated.append(idx)

            note_text: Optional[str] = None
            has_notes = getattr(slide, "has_notes_slide", True)
            if has_notes:
                notes_slide = getattr(slide, "notes_slide", None)
                text_frame = getattr(notes_slide, "notes_text_frame", None)
                raw_text = getattr(text_frame, "text", None)
                if isinstance(raw_text, str) and raw_text:
                    note_text = raw_text
            notes_list.append(note_text)

        title = ""
        core_props = getattr(prs, "core_properties", None)
        core_title = getattr(core_props, "title", None)
        if isinstance(core_title, str) and core_title.strip():
            title = core_title.strip()
        elif slides:
            shapes = getattr(slides[0], "shapes", None)
            title_shape = getattr(shapes, "title", None)
            first_title = getattr(title_shape, "text", None)
            if isinstance(first_title, str) and first_title.strip():
                title = first_title.strip()
        if not title:
            title = path.stem

        self._slide_count = len(slides)
        self._slide = 1 if self._slide_count > 0 else 0
        self._running = False
        self._end_of_show = False
        self._notes = tuple(notes_list)
        self._slides_with_animations = tuple(animated)

        return DeckInfo(
            slide_count=self._slide_count,
            title=title,
            hidden_slides=tuple(hidden),
            slides_with_media=tuple(media),
            slides_with_timed_advance=tuple(timed),
            slides_with_interactive_triggers=(),
        )

    def start_show(self, *, from_slide: Optional[int], windowed: bool) -> ShowInfo:
        """Start pointer-only outline navigation at slide 1 or the clamped from_slide."""
        if self._slide_count <= 0:
            raise ValidationError("EMPTY_DECK", "Presentation deck has no slides.")
        if from_slide is None:
            self._slide = 1
        else:
            self._slide = max(1, min(from_slide, self._slide_count))
        self._running = True
        self._end_of_show = False
        return ShowInfo(
            slide_count=self._slide_count,
            window_handle=None,
            applied_settings={"mode": "outline"},
        )

    def read_state(self) -> NavSnapshot:
        """Return the current slide pointer snapshot with unknown step counts."""
        return NavSnapshot(
            slide=self._slide,
            slide_count=self._slide_count,
            click_index=None,
            click_count=None,
            running=self._running,
            end_of_show=self._end_of_show,
        )

    def next(self) -> None:
        """Advance the slide pointer or enter end_of_show after the last slide."""
        if self._slide_count <= 0:
            return
        if self._slide < self._slide_count:
            self._slide += 1
            self._end_of_show = False
        else:
            self._end_of_show = True

    def previous(self) -> None:
        """Move the slide pointer back one slide, clamped at slide 1."""
        if self._slide_count <= 0:
            return
        if self._end_of_show:
            self._end_of_show = False
            return
        self._slide = max(1, self._slide - 1)

    def goto(self, slide: int) -> None:
        """Jump the slide pointer to the clamped 1-based slide index."""
        if self._slide_count <= 0:
            return
        self._slide = max(1, min(slide, self._slide_count))
        self._end_of_show = False

    def first(self) -> None:
        """Move the slide pointer to the first slide."""
        if self._slide_count <= 0:
            return
        self._slide = 1
        self._end_of_show = False

    def last(self) -> None:
        """Move the slide pointer to the last slide."""
        if self._slide_count <= 0:
            return
        self._slide = self._slide_count
        self._end_of_show = False

    def set_blank(self, kind: BlankKind) -> None:
        """Ignore blank screen requests in outline mode."""
        return None

    def end_show(self) -> None:
        """Stop outline navigation while keeping the deck open."""
        self._running = False
        self._end_of_show = False

    def close_deck(self) -> None:
        """Clear loaded deck metadata and notes."""
        self._slide_count = 0
        self._slide = 0
        self._running = False
        self._end_of_show = False
        self._notes = ()
        self._slides_with_animations = ()

    def window_handle(self) -> Optional[int]:
        """Return None because outline mode owns no native show window."""
        return None

    def thumbnail(self, slide: int, width: int, height: int, dest: Path) -> Path:
        """Raise MissingDependencyError because outline mode cannot render thumbnails."""
        raise MissingDependencyError(
            "NO_RENDERER",
            "Slide images need PowerPoint or LibreOffice.",
        )

    def speaker_notes(self, slide: int) -> Optional[str]:
        """Return speaker notes for the 1-based slide, or None when absent."""
        if not (1 <= slide <= self._slide_count):
            raise ValidationError("INVALID_SLIDE", f"Slide {slide} is out of range.")
        return self._notes[slide - 1]

    def capabilities(self) -> Mapping[str, Capability]:
        """Return capabilities supported by outline mode."""
        caps: dict[str, Capability] = {
            cap.value: Capability(CapabilityStatus.UNSUPPORTED, _OUTLINE_UNSUPPORTED_REASON)
            for cap in CapabilityName
        }
        caps[CapabilityName.SLIDE_SELECTION.value] = Capability(CapabilityStatus.SUPPORTED, "")
        caps[CapabilityName.SPEAKER_NOTES.value] = Capability(CapabilityStatus.SUPPORTED, "")
        return caps

    def shutdown(self) -> None:
        """Idempotently release outline backend state."""
        self.close_deck()


def build_soffice_command(
    soffice: str, deck: Path, outdir: Path, profile_dir: Path
) -> "list[str]":
    """Build the headless LibreOffice PDF conversion command with an isolated profile."""
    if isinstance(profile_dir, Path):
        profile_uri = profile_dir.resolve().as_uri()
    elif isinstance(profile_dir, PurePath):
        profile_uri = profile_dir.as_uri()
    else:
        profile_uri = Path(profile_dir).resolve().as_uri()
    return [
        soffice,
        "--headless",
        f"-env:UserInstallation={profile_uri}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(outdir),
        str(deck),
    ]


def pdf_cache_path(cache_dir: Path, deck_sha256: str) -> Path:
    """Return the deterministic cached PDF path for a deck SHA-256 digest."""
    return cache_dir / "pdf" / f"{deck_sha256}.pdf"


# ---------------------------------------------------------------- Stdlib OOXML & LibreOffice PDF (v3)

_CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MAX_OOXML_ENTRY_BYTES = 16 * 1024 * 1024


def is_cfb_encrypted_pptx(path: Path) -> bool:
    """Return True if path starts with an OLE Compound File Binary header (encrypted Office file)."""
    try:
        with path.open("rb") as fh:
            header = fh.read(8)
        return header == _CFB_MAGIC
    except OSError:
        return False


def _read_bounded_xml(zf: zipfile.ZipFile, entry_name: str) -> Optional[ET.Element]:
    try:
        info = zf.getinfo(entry_name)
    except KeyError:
        return None
    if info.file_size > _MAX_OOXML_ENTRY_BYTES:
        raise FileCorruptionError(
            "OOXML_ENTRY_TOO_LARGE",
            f"Presentation XML entry '{entry_name}' exceeds the 16 MB safety limit.",
        )
    # Bound the read itself: the size in the ZIP header can lie.
    with zf.open(info) as fh:
        raw = fh.read(_MAX_OOXML_ENTRY_BYTES + 1)
    if len(raw) > _MAX_OOXML_ENTRY_BYTES:
        raise FileCorruptionError(
            "OOXML_ENTRY_TOO_LARGE",
            f"Presentation XML entry '{entry_name}' exceeds the 16 MB safety limit.",
        )
    return ET.fromstring(raw)


def _is_hidden(show: Optional[str]) -> bool:
    """OOXML ``show`` is an xsd:boolean: "0" and "false" both hide the slide."""
    return (show or "").strip().lower() in ("0", "false")


def _extract_shape_texts(slide_root: ET.Element) -> tuple[str, Tuple[str, ...]]:
    """Extract (slide_title, body_bullets) from a p:sld XML element."""
    title = ""
    bullets: list[str] = []

    for sp in slide_root.iter():
        if _local_name(sp.tag) != "sp":
            continue
        is_title_ph = False
        for ph in sp.iter():
            if _local_name(ph.tag) == "ph":
                ph_type = (ph.get("type") or "").lower()
                if ph_type in ("title", "ctrtitle"):
                    is_title_ph = True
                    break

        paragraphs: list[str] = []
        for p_node in sp.iter():
            if _local_name(p_node.tag) != "p":
                continue
            runs = [
                (t_node.text or "")
                for t_node in p_node.iter()
                if _local_name(t_node.tag) == "t" and t_node.text
            ]
            line = "".join(runs).strip()
            if line:
                paragraphs.append(line)

        if not paragraphs:
            continue
        if is_title_ph and not title:
            title = paragraphs[0]
            bullets.extend(paragraphs[1:])
        else:
            bullets.extend(paragraphs)

    if not title and bullets:
        title = bullets[0]
        bullets = bullets[1:]
    return (title, tuple(bullets[:12]))


def _extract_notes_text(notes_root: ET.Element) -> str:
    """Extract speaker note body text from a p:notes XML element (skipping slide number ph)."""
    paragraphs: list[str] = []
    for sp in notes_root.iter():
        if _local_name(sp.tag) != "sp":
            continue
        ph_types = {
            (ph.get("type") or "").lower()
            for ph in sp.iter()
            if _local_name(ph.tag) == "ph"
        }
        if ph_types and "body" not in ph_types:
            continue
        for p_node in sp.iter():
            if _local_name(p_node.tag) != "p":
                continue
            runs = [
                (t_node.text or "")
                for t_node in p_node.iter()
                if _local_name(t_node.tag) == "t" and t_node.text
            ]
            line = "".join(runs).strip()
            if line:
                paragraphs.append(line)
    return "\n".join(paragraphs).strip()


def extract_pptx_slides_stdlib(path: Path) -> Tuple[DeckInfo, Tuple[SlideSummary, ...]]:
    """Read .pptx slide order, titles, bullets, notes, and flags using only Python stdlib."""
    target = Path(path)
    if not target.is_file():
        raise ValidationError("DECK_NOT_FOUND", f"Presentation '{target.name}' was not found.")
    if is_cfb_encrypted_pptx(target):
        raise ValidationError(
            "DECK_ENCRYPTED",
            f"'{target.name}' is password-protected or encrypted and cannot be read directly.",
            recovery_action="choose_another_file",
        )
    try:
        with zipfile.ZipFile(target, "r") as zf:
            pres_root = _read_bounded_xml(zf, "ppt/presentation.xml")
            if pres_root is None:
                raise FileCorruptionError(
                    "INVALID_PPTX",
                    f"'{target.name}' is missing ppt/presentation.xml.",
                )

            # Map relationship rId -> slide path from ppt/_rels/presentation.xml.rels
            zf_names = set(zf.namelist())
            rels_map: dict[str, str] = {}
            rels_root = _read_bounded_xml(zf, "ppt/_rels/presentation.xml.rels")
            if rels_root is not None:
                for rel in rels_root.iter():
                    if _local_name(rel.tag) == "Relationship":
                        rid = rel.get("Id") or ""
                        rel_target = rel.get("Target") or ""
                        if rid and rel_target:
                            norm = posixpath.normpath(posixpath.join("ppt", rel_target.lstrip("/")))
                            if norm.startswith("ppt/ppt/"):
                                norm = norm[4:]
                            if not norm.startswith("..") and norm in zf_names:
                                rels_map[rid] = norm

            slide_entries: list[str] = []
            for node in pres_root.iter():
                if _local_name(node.tag) == "sldId":
                    rid = ""
                    fallback_rid = ""
                    for k, v in node.attrib.items():
                        if _local_name(k) == "id":
                            if k.startswith("{") and "relationships" in k:
                                rid = v
                                break
                            if not fallback_rid and v in rels_map:
                                fallback_rid = v
                    chosen = rid or fallback_rid
                    if chosen in rels_map:
                        slide_entries.append(rels_map[chosen])

            if not slide_entries:
                # Fallback to natural numeric order of ppt/slides/slideN.xml
                candidates = [
                    n
                    for n in zf.namelist()
                    if n.startswith("ppt/slides/slide") and n.endswith(".xml")
                ]
                slide_entries = sorted(
                    candidates,
                    key=lambda s: int("".join(ch for ch in s if ch.isdigit()) or "0"),
                )

            core_title = ""
            core_root = _read_bounded_xml(zf, "docProps/core.xml")
            if core_root is not None:
                for node in core_root.iter():
                    if _local_name(node.tag) == "title" and node.text and node.text.strip():
                        core_title = node.text.strip()
                        break

            hidden: list[int] = []
            media: list[int] = []
            timed: list[int] = []
            summaries: list[SlideSummary] = []

            for idx, entry in enumerate(slide_entries, start=1):
                s_root = _read_bounded_xml(zf, entry)
                if s_root is None:
                    summaries.append(SlideSummary(index=idx, title=f"Slide {idx}"))
                    continue
                is_hidden = _is_hidden(s_root.get("show"))
                if is_hidden:
                    hidden.append(idx)
                xml_str = _element_xml(s_root)
                has_med = _slide_has_media(s_root, xml_str)
                has_tm = _slide_has_timed_advance(s_root, xml_str)
                if has_med:
                    media.append(idx)
                if has_tm:
                    timed.append(idx)

                s_title, s_bullets = _extract_shape_texts(s_root)
                build_steps = xml_str.count('nodeType="clickEffect"')

                # Resolve notesSlide via ppt/slides/_rels/<slide>.rels
                slide_dir, slide_file = posixpath.split(entry)
                s_rels_entry = f"{slide_dir}/_rels/{slide_file}.rels"
                notes_txt = ""
                s_rels_root = _read_bounded_xml(zf, s_rels_entry)
                if s_rels_root is not None:
                    for rel in s_rels_root.iter():
                        if _local_name(rel.tag) == "Relationship":
                            r_type = rel.get("Type") or ""
                            r_tgt = rel.get("Target") or ""
                            if r_type.endswith("/notesSlide") and r_tgt:
                                notes_entry = posixpath.normpath(posixpath.join(slide_dir, r_tgt))
                                n_root = _read_bounded_xml(zf, notes_entry)
                                if n_root is not None:
                                    notes_txt = _extract_notes_text(n_root)
                                break

                summaries.append(
                    SlideSummary(
                        index=idx,
                        title=s_title or f"Slide {idx}",
                        bullets=s_bullets,
                        notes=notes_txt,
                        hidden=is_hidden,
                        has_media=has_med,
                        has_timings=has_tm,
                        build_steps=build_steps,
                    )
                )

            deck_title = (
                core_title
                or (summaries[0].title if summaries and summaries[0].title else "")
                or target.stem
            )
            info = DeckInfo(
                slide_count=len(summaries),
                title=deck_title,
                hidden_slides=tuple(hidden),
                slides_with_media=tuple(media),
                slides_with_timed_advance=tuple(timed),
                slides_with_interactive_triggers=(),
            )
            return info, tuple(summaries)
    except (ValidationError, FileCorruptionError):
        raise
    except (zipfile.BadZipFile, ET.ParseError) as exc:
        raise FileCorruptionError(
            "CORRUPT_PPTX",
            f"'{target.name}' is not a valid .pptx presentation file.",
            cause=exc,
        ) from exc


class StdlibOutlineBackend:
    """Zero-dependency OOXML Mode D backend that works even when python-pptx is absent."""

    def __init__(self) -> None:
        self._slide_count = 0
        self._slide = 0
        self._running = False
        self._end_of_show = False
        self._summaries: Tuple[SlideSummary, ...] = ()
        self._step = 0  # click builds already shown on the current slide

    def _steps_on(self, slide: int) -> int:
        if 1 <= slide <= len(self._summaries):
            return max(0, int(self._summaries[slide - 1].build_steps))
        return 0

    def _has_builds(self) -> bool:
        return any(summary.build_steps > 0 for summary in self._summaries)

    @property
    def mode(self) -> BackendMode:
        """Return BackendMode.OUTLINE_ONLY."""
        return BackendMode.OUTLINE_ONLY

    def summaries(self) -> Tuple[SlideSummary, ...]:
        """Return extracted SlideSummary objects for all slides."""
        return self._summaries

    def open_deck(self, path: Path) -> DeckInfo:
        """Parse .pptx via stdlib OOXML reader and cache slide summaries."""
        info, summaries = extract_pptx_slides_stdlib(path)
        self._summaries = summaries
        self._slide_count = info.slide_count
        self._slide = 1 if self._slide_count > 0 else 0
        self._step = 0
        self._running = False
        self._end_of_show = False
        return info

    def start_show(self, *, from_slide: Optional[int], windowed: bool) -> ShowInfo:
        if self._slide_count <= 0:
            raise ValidationError("EMPTY_DECK", "Presentation deck has no slides.")
        self._slide = (
            1 if from_slide is None else max(1, min(int(from_slide), self._slide_count))
        )
        self._step = 0
        self._running = True
        self._end_of_show = False
        return ShowInfo(
            slide_count=self._slide_count,
            window_handle=None,
            applied_settings={"mode": "outline_stdlib"},
        )

    def read_state(self) -> NavSnapshot:
        builds = self._has_builds()
        return NavSnapshot(
            slide=self._slide,
            slide_count=self._slide_count,
            click_index=self._step if builds else None,
            click_count=self._steps_on(self._slide) if builds else None,
            running=self._running,
            end_of_show=self._end_of_show,
        )

    def next(self) -> None:
        """Reveal the next click build on this slide, else advance (PowerPoint order)."""
        if self._slide_count <= 0:
            return
        if self._end_of_show:
            return
        if self._step < self._steps_on(self._slide):
            self._step += 1
            return
        if self._slide < self._slide_count:
            self._slide += 1
            self._step = 0
            self._end_of_show = False
        else:
            self._end_of_show = True

    def previous(self) -> None:
        """Hide the last build, else go back to the previous slide fully built."""
        if self._slide_count <= 0:
            return
        if self._end_of_show:
            self._end_of_show = False
            return
        if self._step > 0:
            self._step -= 1
            return
        if self._slide > 1:
            self._slide -= 1
            self._step = self._steps_on(self._slide)

    def goto(self, slide: int) -> None:
        if self._slide_count <= 0:
            return
        self._slide = max(1, min(int(slide), self._slide_count))
        self._step = 0
        self._end_of_show = False

    def first(self) -> None:
        if self._slide_count > 0:
            self._slide = 1
            self._step = 0
            self._end_of_show = False

    def last(self) -> None:
        if self._slide_count > 0:
            self._slide = self._slide_count
            self._step = 0
            self._end_of_show = False

    def set_blank(self, kind: BlankKind) -> None:
        return None

    def end_show(self) -> None:
        self._running = False
        self._end_of_show = False

    def close_deck(self) -> None:
        self._slide_count = 0
        self._slide = 0
        self._running = False
        self._end_of_show = False
        self._summaries = ()

    def window_handle(self) -> Optional[int]:
        return None

    def thumbnail(self, slide: int, width: int, height: int, dest: Path) -> Path:
        raise MissingDependencyError(
            "NO_RENDERER",
            "Slide images need PowerPoint or LibreOffice.",
        )

    def speaker_notes(self, slide: int) -> Optional[str]:
        if not (1 <= slide <= self._slide_count):
            raise ValidationError("INVALID_SLIDE", f"Slide {slide} is out of range.")
        note = self._summaries[slide - 1].notes
        return note if note else None

    def capabilities(self) -> Mapping[str, Capability]:
        caps: dict[str, Capability] = {
            cap.value: Capability(CapabilityStatus.UNSUPPORTED, _OUTLINE_UNSUPPORTED_REASON)
            for cap in CapabilityName
        }
        caps[CapabilityName.SLIDE_SELECTION.value] = Capability(CapabilityStatus.SUPPORTED, "")
        caps[CapabilityName.SPEAKER_NOTES.value] = Capability(CapabilityStatus.SUPPORTED, "")
        if self._has_builds():
            # Click builds are read from the deck's timing XML and replayed bullet by bullet.
            caps[CapabilityName.STEP_COUNT.value] = Capability(CapabilityStatus.SUPPORTED, "")
            caps[CapabilityName.ANIMATION_STEP_FORWARD.value] = Capability(CapabilityStatus.SUPPORTED, "")
            caps[CapabilityName.ANIMATION_STEP_BACKWARD.value] = Capability(CapabilityStatus.SUPPORTED, "")
        return caps

    def shutdown(self) -> None:
        self.close_deck()


PdfPageRenderer = Callable[[Path, int, int, int, Path], Path]


class LibreOfficePdfBackend:
    """Mode C static slide backend converting .pptx -> cached PDF via soffice and rendering pages."""

    def __init__(
        self,
        *,
        soffice_path: str,
        cache_dir: Path,
        page_renderer: PdfPageRenderer,
        timeout_s: float = 60.0,
    ) -> None:
        self._soffice = soffice_path
        self._cache_dir = cache_dir
        self._render_page = page_renderer
        self._timeout_s = timeout_s
        self._pdf_path: Optional[Path] = None
        self._outline = StdlibOutlineBackend()

    @property
    def mode(self) -> BackendMode:
        """Return BackendMode.LIBREOFFICE_PDF."""
        return BackendMode.LIBREOFFICE_PDF

    def summaries(self) -> Tuple[SlideSummary, ...]:
        return self._outline.summaries()

    def open_deck(self, path: Path) -> DeckInfo:
        if not self._soffice or not Path(self._soffice).is_file():
            raise MissingDependencyError(
                "NO_LIBREOFFICE",
                "LibreOffice (soffice) is not installed on this machine.",
            )
        info = self._outline.open_deck(path)
        digest = sha256_file(path)
        target_pdf = pdf_cache_path(self._cache_dir, digest)
        if not target_pdf.is_file():
            target_pdf.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="pw_lo_prof_") as tmp:
                tmp_dir = Path(tmp)
                prof_dir = tmp_dir / "profile"
                out_dir = tmp_dir / "out"
                prof_dir.mkdir(parents=True, exist_ok=True)
                out_dir.mkdir(parents=True, exist_ok=True)
                argv = build_soffice_command(self._soffice, path, out_dir, prof_dir)
                kwargs: dict[str, object] = {
                    "args": argv,
                    "capture_output": True,
                    "text": True,
                    "timeout": self._timeout_s,
                    "shell": False,
                }
                if shutil.os.name == "nt":
                    kwargs["creationflags"] = 0x08000000
                res = subprocess.run(**kwargs)  # type: ignore[call-overload]
                produced = out_dir / f"{path.stem}.pdf"
                if res.returncode != 0 or not produced.is_file():
                    raise ProcessExecutionError(
                        "SOFFICE_CONVERT_FAILED",
                        "LibreOffice could not convert the presentation to PDF.",
                        detail=(res.stderr or res.stdout or "").strip(),
                    )
                shutil.move(str(produced), str(target_pdf))
        self._pdf_path = target_pdf
        return info

    def start_show(self, *, from_slide: Optional[int], windowed: bool) -> ShowInfo:
        res = self._outline.start_show(from_slide=from_slide, windowed=False)
        return ShowInfo(
            slide_count=res.slide_count,
            window_handle=None,
            applied_settings={"mode": "libreoffice_pdf"},
        )

    def read_state(self) -> NavSnapshot:
        return self._outline.read_state()

    def next(self) -> None:
        self._outline.next()

    def previous(self) -> None:
        self._outline.previous()

    def goto(self, slide: int) -> None:
        self._outline.goto(slide)

    def first(self) -> None:
        self._outline.first()

    def last(self) -> None:
        self._outline.last()

    def set_blank(self, kind: BlankKind) -> None:
        return None

    def end_show(self) -> None:
        self._outline.end_show()

    def close_deck(self) -> None:
        self._pdf_path = None
        self._outline.close_deck()

    def window_handle(self) -> Optional[int]:
        return None

    def thumbnail(self, slide: int, width: int, height: int, dest: Path) -> Path:
        if self._pdf_path is None or not self._pdf_path.is_file():
            raise ValidationError("NO_DECK_OPEN", "Open a deck before rendering PDF pages.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        return self._render_page(self._pdf_path, slide - 1, width, height, dest)

    def speaker_notes(self, slide: int) -> Optional[str]:
        return self._outline.speaker_notes(slide)

    def capabilities(self) -> Mapping[str, Capability]:
        caps = dict(self._outline.capabilities())
        caps[CapabilityName.STATIC_EXPORT.value] = Capability(CapabilityStatus.SUPPORTED, "")
        caps[CapabilityName.SLIDE_THUMBNAILS.value] = Capability(CapabilityStatus.SUPPORTED, "")
        return caps

    def shutdown(self) -> None:
        self.close_deck()
