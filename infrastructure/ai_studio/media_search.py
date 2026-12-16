"""Free-licensed images and videos for lessons, from Wikimedia Commons (network isolated here).

Why Commons: every file carries machine-readable licence, author and credit metadata, and its
API needs no key. Each result keeps that metadata, so a picture placed on a slide gets an
attribution line and the research record says exactly where it came from and under what terms.
Licences that need care (non-commercial, no-derivatives, unknown) are flagged, not hidden.

Only the search words leave the computer (after the teacher confirms); no project data does.
"""
from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from contracts.errors import AppError, ValidationError
from infrastructure.ai_studio.provider_http import friendly_network_error, urlopen_with_connect_timeout

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
COMMONS_HOST = "commons.wikimedia.org"
#: Wikimedia asks automated clients for a descriptive User-Agent; this one names no person.
USER_AGENT = "ReplSlide-AIStudio/1.0 (offline-first teaching desktop app; media search)"
MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024
_OK_LICENCE = re.compile(r"^(cc0|public domain|pd\b|cc[ -]by(-sa)?[ -]?\d|cc[ -]by(-sa)?$)", re.IGNORECASE)


@dataclass(frozen=True)
class MediaCandidate:
    kind: str  # image | video
    title: str
    page_url: str  # the Commons file page (cite this)
    file_url: str  # the original file
    thumb_url: str = ""  # a resized PNG/JPEG for slides (images and video posters)
    licence: str = ""
    licence_url: str = ""
    author: str = ""
    credit: str = ""
    width: int = 0
    height: int = 0
    mime: str = ""

    @property
    def licence_ok(self) -> bool:
        """True for licences fine for classroom slides with attribution (CC0, PD, CC BY, CC BY-SA)."""
        return bool(_OK_LICENCE.match(self.licence.strip()))

    @property
    def attribution(self) -> str:
        who = self.author or "Unknown author"
        return f"{self.title} — {who}, {self.licence or 'licence unknown'}, via Wikimedia Commons"

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["licence_ok"] = self.licence_ok
        d["attribution"] = self.attribution
        return d


def _plain(value: Any) -> str:
    """Commons metadata values are HTML snippets: keep the words."""
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    return " ".join(html.unescape(text).split())


def _meta(ext: Dict[str, Any], key: str) -> str:
    v = ext.get(key)
    return _plain(v.get("value")) if isinstance(v, dict) else ""


def _https_get(url: str, *, timeout_s: float, opener: Optional[Callable[..., Any]] = None, max_bytes: int = 4 * 1024 * 1024) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise ValidationError("INSECURE_ENDPOINT", "Media search only uses https.")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen_with_connect_timeout(req, read_timeout_s=timeout_s, opener=opener) as resp:
            data = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        raise AppError("MEDIA_HTTP_ERROR", f"Wikimedia Commons returned HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise AppError("MEDIA_UNREACHABLE", friendly_network_error(exc, "Wikimedia Commons")) from exc
    except TimeoutError as exc:
        raise AppError("MEDIA_TIMEOUT", "Wikimedia Commons did not answer in time.") from exc
    if len(data) > max_bytes:
        raise AppError("MEDIA_TOO_LARGE", "The file is too large to place on a slide.")
    return data


def search_url(query: str, kind: str = "image", limit: int = 12) -> str:
    q = " ".join(str(query).split())
    if not q:
        raise ValidationError("EMPTY_MEDIA_QUERY", "Type what to search for.")
    filetype = "video" if kind == "video" else "bitmap|drawing"
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"{q} filetype:{filetype}",
        "gsrnamespace": "6",
        "gsrlimit": str(max(1, min(30, limit))),
        "prop": "imageinfo",
        "iiprop": "url|extmetadata|mime|size",
        "iiurlwidth": "1280",
    }
    return COMMONS_API + "?" + urllib.parse.urlencode(params)


def parse_search(raw: bytes, kind: str = "image") -> List[MediaCandidate]:
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise AppError("MEDIA_BAD_RESPONSE", "Wikimedia Commons sent an unreadable reply.") from exc
    pages = ((data or {}).get("query") or {}).get("pages") or {}
    out: List[MediaCandidate] = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        ext = info.get("extmetadata") or {}
        title = re.sub(r"^File:", "", str(page.get("title", ""))).rsplit(".", 1)[0]
        out.append(
            MediaCandidate(
                kind=kind,
                title=title or "Untitled",
                page_url=str(info.get("descriptionurl", "")),
                file_url=str(info.get("url", "")),
                thumb_url=str(info.get("thumburl", "") or info.get("url", "")),
                licence=_meta(ext, "LicenseShortName") or _meta(ext, "UsageTerms"),
                licence_url=_meta(ext, "LicenseUrl"),
                author=_meta(ext, "Artist"),
                credit=_meta(ext, "Credit"),
                width=int(info.get("width") or 0),
                height=int(info.get("height") or 0),
                mime=str(info.get("mime", "")),
            )
        )
    return [c for c in out if c.page_url and c.file_url]


def search_commons(query: str, kind: str = "image", *, limit: int = 12, timeout_s: float = 20.0, opener: Optional[Callable[..., Any]] = None) -> List[MediaCandidate]:
    """Search Wikimedia Commons (images: photos and drawings; video: WebM/Ogg lectures and demos)."""
    return parse_search(_https_get(search_url(query, kind, limit), timeout_s=timeout_s, opener=opener), kind)


def download_for_slide(c: MediaCandidate, dest_dir: Path, *, timeout_s: float = 30.0, opener: Optional[Callable[..., Any]] = None) -> Path:
    """Save the slide-sized version (Commons renders a PNG/JPEG thumbnail, also for SVG/video)."""
    url = c.thumb_url or c.file_url
    data = _https_get(url, timeout_s=timeout_s, opener=opener, max_bytes=MAX_DOWNLOAD_BYTES)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        ext = ".png"
    elif data[:2] == b"\xff\xd8":
        ext = ".jpg"
    else:
        raise AppError("MEDIA_NOT_PICTURE", "That file is not a PNG or JPEG picture.")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", c.title)[:60].strip("_") or "image"
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"commons_{safe}{ext}"
    path.write_bytes(data)
    return path
