"""Offline research layer for AI Studio: a small curated library and teacher-supplied links.

Offline, the Studio cannot look anything up, so it never invents sources, timestamps or
"verified" claims. It offers:

* a fixed library of well-known teaching-method papers (bibliographic data only), marked
  ``library_reference`` and *not verified* for the lesson's topic: they support the
  lesson's method (prediction, worked examples, retrieval), not its subject content;
* video links the teacher typed into the request, kept as external links (never
  downloaded) with no title or timestamp guessed beyond a ``t=`` parameter in the URL.

Subject-matter sources come from the teacher or, with consent, as provider suggestions,
which are also stored unverified (see ``outline.py``).
"""
from __future__ import annotations

import re
import urllib.parse
from typing import List, Tuple

from domain.ai_studio.models import ResearchSource, VideoReference

_LIBRARY: Tuple[Tuple[str, str, str, str, str, str], ...] = (
    (
        "L1",
        "Peer Instruction: Ten years of experience and results",
        "Crouch, C. H. & Mazur, E. (American Journal of Physics 69, 970)",
        "https://doi.org/10.1119/1.1374249",
        "2001",
        "Concept questions answered individually, discussed with peers, then re-polled.",
    ),
    (
        "L2",
        "A time for telling",
        "Schwartz, D. L. & Bransford, J. D. (Cognition and Instruction 16(4))",
        "https://doi.org/10.1207/s1532690xci1604_4",
        "1998",
        "Contrasting cases before an explanation prepare learners to learn from it.",
    ),
    (
        "L3",
        "Test-enhanced learning: Taking memory tests improves long-term retention",
        "Roediger, H. L. & Karpicke, J. D. (Psychological Science 17(3))",
        "https://doi.org/10.1111/j.1467-9280.2006.01693.x",
        "2006",
        "Retrieval practice: recalling material strengthens retention more than re-reading.",
    ),
    (
        "L4",
        "Cognitive architecture and instructional design",
        "Sweller, J., van Merrienboer, J. J. G. & Paas, F. G. W. C. (Educational Psychology Review 10(3))",
        "https://doi.org/10.1023/A:1022193728205",
        "1998",
        "Cognitive load theory: limited working memory shapes how new material is presented.",
    ),
    (
        "L5",
        "Learning from examples: Instructional principles from the worked examples research",
        "Atkinson, R. K., Derry, S. J., Renkl, A. & Wortham, D. (Review of Educational Research 70(2))",
        "https://doi.org/10.3102/00346543070002181",
        "2000",
        "Worked examples, and fading them into practice, help novices.",
    ),
)


def library_sources() -> List[ResearchSource]:
    """The curated teaching-method library (bibliographic metadata only, not verified for the topic)."""
    return [
        ResearchSource(
            id=sid,
            title=title,
            author_or_institution=who,
            url=url,
            year_or_date=year,
            source_type="library_reference",
            license_note="Bibliographic metadata only; no text reproduced.",
            provenance="library",
            verified=False,
            fact_checked=False,
            summary=f"{summary} (Teaching-method reference: not checked against this lesson's topic.)",
        )
        for sid, title, who, url, year, summary in _LIBRARY
    ]


_VIDEO_URL = re.compile(
    r"https?://(?:www\.|m\.)?(?:youtube\.com/watch\?[^\s<>\"']+|youtu\.be/[\w-]+[^\s<>\"']*|vimeo\.com/\d+[^\s<>\"']*)",
    re.IGNORECASE,
)


def _start_time(url: str) -> str:
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    raw = (q.get("t") or q.get("start") or [""])[0].rstrip("s")
    if not raw.isdigit():
        return ""
    secs = int(raw)
    return f"{secs // 60:02d}:{secs % 60:02d}"


def videos_from_prompt(prompt: str) -> List[VideoReference]:
    """Video links the teacher typed, as external references (nothing is fetched offline)."""
    out: List[VideoReference] = []
    for i, m in enumerate(dict.fromkeys(u.rstrip(".,;)") for u in _VIDEO_URL.findall(prompt or ""))):
        out.append(
            VideoReference(
                id=f"V{i + 1}",
                title="Video linked in the request (title not checked offline)",
                creator="",
                url=m,
                start_time=_start_time(m),
                description="Supplied by the teacher.",
                is_external_link=True,
                requires_internet=True,
                license_note="Link only: not downloaded or redistributed.",
            )
        )
    return out
