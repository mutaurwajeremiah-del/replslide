from __future__ import annotations

# NOTE: Bounded, cancellation-aware plain/regex project search that skips binary and oversized files.
import fnmatch
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Collection, Sequence

from contracts.errors import ValidationError

_MAX_LINE_CHARS = 300
_BINARY_SNIFF_BYTES = 4096


@dataclass(frozen=True)
class SearchHit:
    """A single line match discovered by search_project."""

    file: str
    line: int
    col: int
    text: str


class SearchResults(list):
    """The hits of a search (a plain list), plus why it stopped early, if it did:
    ``limit`` is "" (searched everything), "hits" (max_hits reached) or "files"
    (max_files reached), so the dialog never presents a cut-off list as complete."""

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        self.limit: str = ""
        self.max_hits: int = 0
        self.max_files: int = 0


def _matches_any_glob(filename: str, globs: Sequence[str]) -> bool:
    """Return True if filename matches at least one glob pattern case-insensitively."""
    lower_name = filename.lower()
    return any(fnmatch.fnmatchcase(lower_name, g.lower()) for g in globs)


def search_project(
    root: Path,
    query: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
    regex: bool = False,
    include_globs: Sequence[str] = ("*.c", "*.h", "*.py", "*.md", "*.txt"),
    exclude_dirs: Collection[str] = (
        ".pw",
        ".build",
        ".venv",
        "__pycache__",
        ".git",
    ),
    max_hits: int = 500,
    max_files: int = 2000,
    max_file_bytes: int = 1_000_000,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> list[SearchHit]:
    """Search files under root matching include_globs and return bounded SearchHits
    (a ``SearchResults`` list saying whether a limit cut the search short)."""
    if not query or max_hits <= 0 or max_files <= 0:
        return SearchResults()

    raw_pattern = query if regex else re.escape(query)
    if whole_word:
        raw_pattern = rf"\b(?:{raw_pattern})\b"

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        compiled = re.compile(raw_pattern, flags)
    except re.error as exc:
        raise ValidationError(
            "BAD_PATTERN",
            f"Search pattern '{query}' is not a valid regular expression.",
            recovery_action="fix_search_pattern",
            cause=exc,
        ) from exc

    resolved_root = root.resolve()
    if not resolved_root.is_dir():
        return SearchResults()

    excluded = {d.lower() for d in exclude_dirs}
    hits = SearchResults()
    hits.max_hits, hits.max_files = max_hits, max_files
    files_inspected = 0

    for dirpath, dirnames, filenames in os.walk(
        resolved_root, topdown=True, followlinks=False
    ):
        if is_cancelled():
            return hits

        dirnames[:] = sorted(
            d for d in dirnames if d.lower() not in excluded
        )

        for fname in sorted(filenames):
            if is_cancelled():
                return hits
            if not _matches_any_glob(fname, include_globs):
                continue

            full_path = Path(dirpath) / fname
            try:
                st = full_path.stat()
            except OSError:
                continue

            if st.st_size > max_file_bytes:
                continue

            files_inspected += 1
            if files_inspected > max_files:
                hits.limit = "files"
                return hits

            try:
                with open(full_path, "rb") as fh:
                    head = fh.read(_BINARY_SNIFF_BYTES)
                    if b"\x00" in head:
                        continue
                    rest = fh.read()
            except OSError:
                continue

            content = (head + rest).decode("utf-8", errors="replace")
            rel_posix = full_path.relative_to(resolved_root).as_posix()

            for line_idx, line_text in enumerate(content.splitlines(), start=1):
                if line_idx % 1000 == 0 and is_cancelled():
                    return hits
                match = compiled.search(line_text)
                if match is not None:
                    hits.append(
                        SearchHit(
                            file=rel_posix,
                            line=line_idx,
                            col=match.start() + 1,
                            text=line_text[:_MAX_LINE_CHARS],
                        )
                    )
                    if len(hits) >= max_hits:
                        hits.limit = "hits"
                        return hits

    return hits
