"""Find citable sources on the web for the Research & Media Curator (network isolated here).

Two free services that need no key and return structured records:

* **OpenAlex** (api.openalex.org): scholarly works with authors, year, venue, DOI and whether
  an open-access copy exists.
* **Wikipedia** (en.wikipedia.org): overview articles, useful as a starting point and for
  background, never as the only source for a claim.

Only the search words leave the computer, and only after the teacher confirms. A result added
to the lesson is recorded as *found, not yet read*: ``verified`` stays False until the teacher
has checked it, and the curator's checks keep saying so.
"""
from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, List, Optional

from contracts.errors import AppError, ValidationError
from infrastructure.ai_studio.provider_http import friendly_network_error, urlopen_with_connect_timeout

OPENALEX_API = "https://api.openalex.org/works"
OPENALEX_HOST = "api.openalex.org"
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
WIKIPEDIA_HOST = "en.wikipedia.org"
#: a descriptive client name that identifies no person
USER_AGENT = "ReplSlide-AIStudio/1.0 (offline-first teaching desktop app; source search)"

SERVICES = {
    "openalex": ("OpenAlex (scholarly papers and books)", OPENALEX_HOST),
    "wikipedia": ("Wikipedia (overview articles)", WIKIPEDIA_HOST),
}


@dataclass(frozen=True)
class SourceCandidate:
    service: str  # openalex | wikipedia
    title: str
    url: str
    authors: str = ""
    year: str = ""
    venue: str = ""
    doi: str = ""
    open_access: bool = False
    summary: str = ""
    cited_by: int = 0

    @property
    def citation(self) -> str:
        """One line a teacher can paste into a reference list."""
        parts = [self.authors or ("Wikipedia contributors" if self.service == "wikipedia" else "Unknown author")]
        if self.year:
            parts.append(f"({self.year})")
        parts.append(self.title + ".")
        if self.venue:
            parts.append(self.venue + ".")
        parts.append(f"https://doi.org/{self.doi}" if self.doi else self.url)
        return " ".join(parts)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["citation"] = self.citation
        return d


def _plain(value: Any) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    return " ".join(html.unescape(text).split())


def _query(query: str) -> str:
    q = " ".join(str(query).split())
    if not q:
        raise ValidationError("EMPTY_SOURCE_QUERY", "Type what to search for.")
    return q[:200]


def search_url(query: str, service: str = "openalex", limit: int = 10) -> str:
    q = _query(query)
    n = str(max(1, min(25, limit)))
    if service == "wikipedia":
        params = {
            "action": "query", "format": "json", "list": "search", "srsearch": q,
            "srlimit": n, "srprop": "snippet|timestamp", "utf8": "1",
        }
        return WIKIPEDIA_API + "?" + urllib.parse.urlencode(params)
    if service != "openalex":
        raise ValidationError("UNKNOWN_SOURCE_SERVICE", f"Unknown source service '{service}'.")
    params = {
        "search": q,
        "per-page": n,
        "select": "id,doi,display_name,publication_year,authorships,primary_location,open_access,cited_by_count",
    }
    return OPENALEX_API + "?" + urllib.parse.urlencode(params)


def _https_get(url: str, *, timeout_s: float, opener: Optional[Callable[..., Any]] = None, max_bytes: int = 2 * 1024 * 1024) -> bytes:
    host = urllib.parse.urlparse(url).hostname or "the service"
    if urllib.parse.urlparse(url).scheme != "https":
        raise ValidationError("INSECURE_ENDPOINT", "Source search only uses https.")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen_with_connect_timeout(req, read_timeout_s=timeout_s, opener=opener) as resp:
            data = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        raise AppError("SOURCE_HTTP_ERROR", f"{host} returned HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise AppError("SOURCE_UNREACHABLE", friendly_network_error(exc, host)) from exc
    except TimeoutError as exc:
        raise AppError("SOURCE_TIMEOUT", f"{host} did not answer in time.") from exc
    if len(data) > max_bytes:
        raise AppError("SOURCE_TOO_LARGE", f"{host} sent more than expected.")
    return data


def _load(raw: bytes, service: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise AppError("SOURCE_BAD_RESPONSE", f"{SERVICES.get(service, (service,))[0]} sent an unreadable reply.") from exc


def parse_openalex(raw: bytes) -> List[SourceCandidate]:
    data = _load(raw, "openalex")
    out: List[SourceCandidate] = []
    for w in (data or {}).get("results") or []:
        if not isinstance(w, dict):
            continue
        names = [
            str(((a or {}).get("author") or {}).get("display_name", "")).strip()
            for a in (w.get("authorships") or [])[:4]
        ]
        names = [n for n in names if n]
        authors = ", ".join(names[:3]) + (" et al." if len(w.get("authorships") or []) > 3 else "")
        loc = w.get("primary_location") or {}
        venue = str(((loc.get("source") or {}) if isinstance(loc, dict) else {}).get("display_name", "") or "")
        doi = str(w.get("doi") or "").replace("https://doi.org/", "")
        oa = w.get("open_access") or {}
        url = str((oa.get("oa_url") if isinstance(oa, dict) else "") or (loc.get("landing_page_url") if isinstance(loc, dict) else "") or w.get("doi") or w.get("id") or "")
        title = _plain(w.get("display_name"))
        if not title or not url:
            continue
        out.append(
            SourceCandidate(
                service="openalex", title=title, url=url, authors=authors,
                year=str(w.get("publication_year") or ""), venue=venue, doi=doi,
                open_access=bool(isinstance(oa, dict) and oa.get("is_oa")),
                cited_by=int(w.get("cited_by_count") or 0),
            )
        )
    return out


def parse_wikipedia(raw: bytes) -> List[SourceCandidate]:
    data = _load(raw, "wikipedia")
    out: List[SourceCandidate] = []
    for r in ((data or {}).get("query") or {}).get("search") or []:
        title = _plain((r or {}).get("title"))
        if not title:
            continue
        out.append(
            SourceCandidate(
                service="wikipedia", title=title,
                url="https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
                year=str((r or {}).get("timestamp", ""))[:4], venue="Wikipedia", open_access=True,
                summary=_plain((r or {}).get("snippet")),
            )
        )
    return out


def search_sources(query: str, service: str = "openalex", *, limit: int = 10, timeout_s: float = 20.0, opener: Optional[Callable[..., Any]] = None) -> List[SourceCandidate]:
    raw = _https_get(search_url(query, service, limit), timeout_s=timeout_s, opener=opener)
    return parse_wikipedia(raw) if service == "wikipedia" else parse_openalex(raw)
