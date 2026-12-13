"""Text that is always safe to put inside an XML document."""
from __future__ import annotations

import math
import re
from typing import Mapping, Optional
from xml.sax.saxutils import escape as _sax_escape

# XML 1.0 forbids these code points outright, so escaping can't help: they must go.
# Tab, newline and carriage return are allowed. A vertical tab or form feed (common in text
# pasted from Word/PowerPoint) left in a slide part makes PowerPoint refuse the whole deck.
_ILLEGAL_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")


def strip_illegal_xml_chars(text: str) -> str:
    """Remove characters that may not appear anywhere in an XML 1.0 document."""
    return _ILLEGAL_XML_CHARS.sub("", text)


def xml_escape(text: str, entities: Optional[Mapping[str, str]] = None) -> str:
    """Escape ``& < >`` (plus ``entities``) after dropping XML-illegal characters."""
    return _sax_escape(strip_illegal_xml_chars(str(text)), dict(entities or {}))


def xml_number(value: object) -> str:
    """A number for an XML chart cache. NaN and infinity have no meaning there and make
    PowerPoint refuse the file, so they are written as 0."""
    try:
        num = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "0"
    return repr(num) if math.isfinite(num) else "0"
