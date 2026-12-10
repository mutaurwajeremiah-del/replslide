"""A small JSON-Schema checker for the skill schemas (no third-party dependency).

Supports the subset the bundled schemas use: ``type`` (incl. lists and "null"), ``required``,
``properties``, ``additionalProperties`` (schema form), ``items``, ``enum``, ``const``,
``minItems``/``maxItems``, ``minLength``, ``pattern`` and ``minimum``/``maximum``.
Unknown keywords are ignored, never treated as failures.
"""
from __future__ import annotations

import re
from typing import Any, List, Mapping

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def check(value: Any, schema: Mapping[str, Any], path: str = "$") -> List[str]:
    """Every way ``value`` breaks ``schema``, as 'path: problem' strings ([] = valid)."""
    errs: List[str] = []
    t = schema.get("type")
    if t is not None:
        names = t if isinstance(t, list) else [t]
        if not any(_TYPES.get(n, lambda _v: True)(value) for n in names):
            return [f"{path}: expected {' or '.join(names)}"]
    if "const" in schema and value != schema["const"]:
        errs.append(f"{path}: must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: must be one of {', '.join(map(str, schema['enum']))}")
    if isinstance(value, str):
        if len(value) < int(schema.get("minLength", 0)):
            errs.append(f"{path}: too short")
        pat = schema.get("pattern")
        if pat and not re.search(pat, value):
            errs.append(f"{path}: does not match {pat}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path}: below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path}: above {schema['maximum']}")
    if isinstance(value, list):
        if len(value) < int(schema.get("minItems", 0)):
            errs.append(f"{path}: needs at least {schema['minItems']} item(s)")
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            errs.append(f"{path}: at most {schema['maxItems']} item(s)")
        items = schema.get("items")
        if isinstance(items, Mapping):
            for i, v in enumerate(value):
                errs.extend(check(v, items, f"{path}[{i}]"))
    if isinstance(value, dict):
        for req in schema.get("required", []):
            if req not in value:
                errs.append(f"{path}: missing '{req}'")
        props = schema.get("properties", {})
        for k, v in value.items():
            if k in props:
                errs.extend(check(v, props[k], f"{path}.{k}"))
            elif isinstance(schema.get("additionalProperties"), Mapping):
                errs.extend(check(v, schema["additionalProperties"], f"{path}.{k}"))
    return errs
