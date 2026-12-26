"""Student Lesson Packager (P2-13). Qt-free.

Builds a *plan* (every file that will go into the zip, with its size) so the UI can show
a preview before anything is written, then writes the zip atomically.

Two variants:
- **Lesson pack** (before class): chosen slides (outline + slide images when available,
  optionally the deck), starter files, references, instructions and toolchain
  prerequisites. Private notes are excluded unless explicitly included.
- **End-of-class bundle**: adds the final code, a diff against the starting checkpoint,
  notes as HTML, whiteboard PNGs and the benchmark CSV (the UI renders the HTML and PNGs
  and hands them in as ready-made bytes).
"""
from __future__ import annotations

import difflib
import os
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Mapping, Optional, Sequence, Union

from contracts.errors import AppError
from core.atomicio import replace_with_retry
from core.pathsafe import check_archive_member, is_reserved_name, resolve_inside

Content = Union[Path, bytes]


@dataclass(frozen=True)
class SlideInfo:
    index: int
    title: str
    bullets: tuple[str, ...] = ()
    image_path: str = ""


@dataclass(frozen=True)
class PackageEntry:
    arcname: str
    content: Content
    kind: str  # slides | starter | reference | instructions | toolchain | notes | final | diff | board | benchmark | deck

    @property
    def size(self) -> int:
        if isinstance(self.content, bytes):
            return len(self.content)
        try:
            return self.content.stat().st_size
        except OSError:
            return 0


@dataclass
class PackageOptions:
    lesson_name: str
    slides: Sequence[SlideInfo] = ()
    chosen_slides: Optional[set[int]] = None  # None = all
    include_deck: bool = False
    deck_path: Optional[Path] = None
    starter_files: Sequence[str] = ()  # project-relative, e.g. src/main.c
    reference_files: Sequence[Path] = ()
    instructions: str = ""
    languages: frozenset[str] = frozenset()
    include_private_notes: bool = False
    notes_markdown: str = ""
    # End-of-class bundle
    end_of_class: bool = False
    starting_checkpoint: Optional[tuple[str, str]] = None  # (rel_path, starting text)
    notes_html: str = ""
    board_pngs: Mapping[str, bytes] = field(default_factory=dict)
    benchmark_csv: str = ""


@dataclass
class PackagePlan:
    entries: list[PackageEntry]
    warnings: list[str]

    @property
    def total_size(self) -> int:
        return sum(e.size for e in self.entries)

    def names(self) -> list[str]:
        return [e.arcname for e in self.entries]


_TOOLCHAIN_TEXT = {
    "c": "- **C:** a C17 compiler — GCC (MinGW-w64 on Windows), Clang, or Visual Studio Build Tools (`cl`).",
    "c++": "- **C++:** a C++17 compiler — `g++`, `clang++`, or Visual Studio Build Tools (`cl /std:c++17`).",
    "python": "- **Python:** Python 3.10 or newer from python.org (tick *Add to PATH* on Windows).",
}


def _safe_name(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in " -_." else "_" for ch in name).strip(" .")
    cleaned = cleaned or "Lesson"
    return f"_{cleaned}" if is_reserved_name(cleaned) else cleaned


def _safe_member(name: str, default: str) -> str:
    """One safe archive path segment (no folders, no traversal, no Windows device names)."""
    base = PurePosixPath(str(name).replace("\\", "/")).name
    cleaned = "".join(ch if ch.isalnum() or ch in " -_." else "_" for ch in base).strip(" .")
    if not cleaned or cleaned in ("..", "."):
        cleaned = default
    return f"_{cleaned}" if is_reserved_name(cleaned) else cleaned


def _inside(root: Path, rel: str) -> Optional[Path]:
    """``rel`` resolved inside the project, or None when it would escape it."""
    try:
        return resolve_inside(root, rel)
    except AppError:
        return None


def slides_outline(slides: Sequence[SlideInfo]) -> str:
    lines = ["# Slides", ""]
    for s in slides:
        lines.append(f"## {s.index}. {s.title or 'Untitled slide'}")
        lines.extend(f"- {b}" for b in s.bullets)
        lines.append("")
    return "\n".join(lines)


def toolchain_readme(languages: frozenset[str]) -> str:
    rows = [_TOOLCHAIN_TEXT[k] for k in ("c", "c++", "python") if k in languages]
    if not rows:
        rows = ["- No compiler is needed for this lesson."]
    return "# What you need installed\n\n" + "\n".join(rows) + "\n"


def readme(opts: PackageOptions, plan_names: Sequence[str]) -> str:
    parts = [f"# {opts.lesson_name}", ""]
    if opts.instructions.strip():
        parts += [opts.instructions.strip(), ""]
    parts += ["## In this pack", ""]
    parts += [f"- `{n}`" for n in plan_names if n != "README.md"]
    parts += ["", "See `TOOLCHAIN.md` for what to install before class.", ""]
    return "\n".join(parts)


def plan_package(project_root: Path, opts: PackageOptions) -> PackagePlan:
    root = Path(project_root)
    entries: list[PackageEntry] = []
    warnings: list[str] = []
    chosen = [s for s in opts.slides if opts.chosen_slides is None or s.index in opts.chosen_slides]
    if chosen:
        entries.append(PackageEntry("slides/outline.md", slides_outline(chosen).encode("utf-8"), "slides"))
        for s in chosen:
            if s.image_path and Path(s.image_path).is_file():
                ext = Path(s.image_path).suffix.lower() or ".png"
                entries.append(PackageEntry(f"slides/slide_{s.index:02d}{ext}", Path(s.image_path), "slides"))
    if opts.include_deck:
        if opts.deck_path is not None and opts.deck_path.is_file():
            entries.append(PackageEntry(f"slides/{_safe_member(opts.deck_path.name, 'deck')}", opts.deck_path, "deck"))
        else:
            warnings.append("The deck file was not found, so it was left out.")
    for rel in opts.starter_files:
        src = _inside(root, rel)
        if src is None:
            warnings.append(f"{rel} is outside the project and was left out.")
        elif src.is_file():
            entries.append(PackageEntry(f"starter/{_safe_member(src.name, 'file')}", src, "starter"))
        else:
            warnings.append(f"{rel} is missing and was left out.")
    for ref in opts.reference_files:
        if Path(ref).is_file():
            entries.append(PackageEntry(f"reference/{_safe_member(Path(ref).name, 'reference')}", Path(ref), "reference"))
        else:
            warnings.append(f"The answer {Path(ref).name} is missing and was left out.")
    entries.append(PackageEntry("TOOLCHAIN.md", toolchain_readme(opts.languages).encode("utf-8"), "toolchain"))
    if opts.include_private_notes and opts.notes_markdown.strip():
        entries.append(PackageEntry("notes/notes.md", opts.notes_markdown.encode("utf-8"), "notes"))

    if opts.end_of_class:
        for rel in opts.starter_files:
            src = _inside(root, rel)
            if src is not None and src.is_file():
                entries.append(PackageEntry(f"final/{_safe_member(src.name, 'file')}", src, "final"))
        cur = _inside(root, opts.starting_checkpoint[0]) if opts.starting_checkpoint is not None else None
        if opts.starting_checkpoint is not None and cur is None:
            warnings.append(f"{opts.starting_checkpoint[0]} is outside the project, so its changes are left out.")
        elif opts.starting_checkpoint is not None and cur is not None:
            rel, start_text = opts.starting_checkpoint
            now = cur.read_text(encoding="utf-8", errors="replace") if cur.is_file() else ""
            diff = "".join(
                difflib.unified_diff(
                    start_text.splitlines(keepends=True), now.splitlines(keepends=True),
                    fromfile=f"start/{rel}", tofile=f"final/{rel}",
                )
            )
            entries.append(PackageEntry(f"final/{_safe_member(cur.name, 'file')}.diff", (diff or "No changes.\n").encode("utf-8"), "diff"))
        else:
            warnings.append("What changed is left out: choose a saved version to compare with.")
        if opts.notes_html.strip():
            entries.append(PackageEntry("notes/notes.html", opts.notes_html.encode("utf-8"), "notes"))
        for name, png in opts.board_pngs.items():
            entries.append(PackageEntry(f"whiteboard/{_safe_member(name, 'board.png')}", png, "board"))
        if opts.benchmark_csv.strip():
            entries.append(PackageEntry("benchmark/results.csv", opts.benchmark_csv.encode("utf-8"), "benchmark"))

    # De-duplicate arcnames (two files called main.c in different folders).
    # Every emitted name is tracked, so a renamed "main_2.c" can't collide with a real one.
    taken: set[str] = {"README.md"}
    unique: list[PackageEntry] = []
    for e in entries:
        name = e.arcname
        n = 1
        while name.lower() in taken:
            n += 1
            folder, _, leaf = e.arcname.rpartition("/")
            stem, dot, ext = leaf.rpartition(".")
            leaf = f"{stem}_{n}.{ext}" if dot and stem else f"{leaf}_{n}"
            name = f"{folder}/{leaf}" if folder else leaf
        taken.add(name.lower())
        unique.append(PackageEntry(name, e.content, e.kind))
    names = [e.arcname for e in unique] + ["README.md"]
    unique.insert(0, PackageEntry("README.md", readme(opts, names).encode("utf-8"), "instructions"))
    return PackagePlan(unique, warnings)


def default_zip_name(opts: PackageOptions) -> str:
    suffix = "_end_of_class" if opts.end_of_class else "_student_pack"
    return f"{_safe_name(opts.lesson_name)}{suffix}.zip"


def write_package(plan: PackagePlan, dest: Path, *, top_folder: str = "") -> Path:
    """Write the zip to a temp file next to ``dest`` and move it into place atomically."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{dest.stem}-", suffix=".zip", dir=str(dest.parent))
    os.close(fd)
    folder = _safe_name(top_folder) if top_folder and top_folder.strip() else ""
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for e in plan.entries:
                arc = f"{folder}/{e.arcname}" if folder else e.arcname
                check_archive_member(arc)
                if isinstance(e.content, bytes):
                    zf.writestr(arc, e.content)
                else:
                    zf.write(str(e.content), arc)
        replace_with_retry(Path(tmp), dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return dest
