from __future__ import annotations

# NOTE: validate() requires schema_version, project_id, name, created_utc, and last_opened_utc, and validates optional nested sections when present.
import copy
from datetime import datetime
from enum import Enum
import json
import math
import re
from typing import Any, Callable, Mapping
import uuid

from contracts.errors import FileCorruptionError, ValidationError
from domain.project import Manifest, SCHEMA_VERSION

CURRENT_SCHEMA_VERSION: int = SCHEMA_VERSION
MAX_MANIFEST_BYTES: int = 1_048_576


class SchemaCompat(Enum):
    """Compatibility classification for a raw manifest dictionary."""

    CURRENT = "current"
    OLDER = "older"
    NEWER = "newer"
    INVALID = "invalid"


def _migrate_v1_to_v2(data: dict) -> dict:
    """v1 -> v2 (P1-1 Cue Engine): add an empty ``cues`` array; everything else is unchanged."""
    if not isinstance(data.get("cues"), list):
        data["cues"] = []
    data["schema_version"] = 2
    return data


MIGRATIONS: dict[int, Callable[[dict], dict]] = {1: _migrate_v1_to_v2}


def _register_migration_for_test(from_version: int, fn: Callable[[dict], dict]) -> None:
    """Private test helper to register a migration function in MIGRATIONS."""
    MIGRATIONS[from_version] = fn


def _is_int(val: Any) -> bool:
    """Return True if val is an int and not a bool."""
    return isinstance(val, int) and not isinstance(val, bool)


def _is_number(val: Any) -> bool:
    """Return True if val is a finite int or float and not a bool."""
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _is_valid_uuid(val: Any) -> bool:
    """Return True if val is a canonical UUID string."""
    if not isinstance(val, str):
        return False
    try:
        u = uuid.UUID(val)
    except ValueError:
        return False
    return str(u).lower() == val.lower()


_ISO_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


def _is_iso_utc(val: Any) -> bool:
    """Return True if val is a valid ISO-8601 timestamp string."""
    if not isinstance(val, str) or not _ISO_RE.match(val):
        return False
    norm = val[:-1] + "+00:00" if val.endswith("Z") else val
    try:
        datetime.fromisoformat(norm)
    except ValueError:
        return False
    return True


_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _is_safe_project_relative(path_str: str) -> bool:
    """Return True if path_str is relative, has no '..' segments, and has no drive letter."""
    if not path_str or not path_str.strip():
        return False
    if path_str.startswith("/") or path_str.startswith("\\"):
        return False
    if _DRIVE_RE.match(path_str):
        return False
    norm = path_str.replace("\\", "/")
    parts = [p for p in norm.split("/") if p]
    if not parts:
        return False
    for part in parts:
        if part == "..":
            return False
        if ":" in part:
            return False
    return True


def classify(raw: Mapping[str, Any]) -> SchemaCompat:
    """Classify the schema version of a raw manifest mapping."""
    if not isinstance(raw, Mapping):
        return SchemaCompat.INVALID
    ver = raw.get("schema_version")
    if not _is_int(ver) or ver < 0:
        return SchemaCompat.INVALID
    if ver == CURRENT_SCHEMA_VERSION:
        return SchemaCompat.CURRENT
    if ver < CURRENT_SCHEMA_VERSION:
        return SchemaCompat.OLDER
    return SchemaCompat.NEWER


def validate(raw: Mapping[str, Any]) -> list[str]:
    """Validate raw manifest structure and types, returning a list of field-path problem strings."""
    if not isinstance(raw, Mapping):
        return ["root: expected object"]

    problems: list[str] = []

    ver = raw.get("schema_version")
    if not _is_int(ver) or ver < 1:
        problems.append("schema_version: expected positive integer")

    pid = raw.get("project_id")
    if not _is_valid_uuid(pid):
        problems.append("project_id: expected valid UUID string")

    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        problems.append("name: expected non-empty string")

    created = raw.get("created_utc")
    if not _is_iso_utc(created):
        problems.append("created_utc: expected ISO-8601 timestamp")

    opened = raw.get("last_opened_utc")
    if not _is_iso_utc(opened):
        problems.append("last_opened_utc: expected ISO-8601 timestamp")

    if "workspace_type" in raw and not isinstance(raw["workspace_type"], str):
        problems.append("workspace_type: expected string")

    if "language" in raw and not isinstance(raw["language"], str):
        problems.append("language: expected string")

    # presentation
    if "presentation" in raw and raw["presentation"] is not None:
        pres = raw["presentation"]
        if not isinstance(pres, Mapping):
            problems.append("presentation: expected object or null")
        else:
            mode = pres.get("mode", "link")
            if mode not in ("link", "copy"):
                problems.append("presentation.mode: expected 'link' or 'copy'")
            p_path = pres.get("path")
            if not isinstance(p_path, str) or not p_path.strip():
                problems.append("presentation.path: expected non-empty string")
            elif mode == "copy" and not _is_safe_project_relative(p_path):
                problems.append("presentation.path: copy mode requires safe project-relative path")
            if "sha256" in pres and not isinstance(pres["sha256"], str):
                problems.append("presentation.sha256: expected string")
            if "size_bytes" in pres and (not _is_int(pres["size_bytes"]) or pres["size_bytes"] < 0):
                problems.append("presentation.size_bytes: expected non-negative integer")
            if "last_modified_utc" in pres and pres["last_modified_utc"] != "" and not _is_iso_utc(pres["last_modified_utc"]):
                problems.append("presentation.last_modified_utc: expected ISO-8601 timestamp")

    # references
    if "references" in raw:
        refs = raw["references"]
        if not isinstance(refs, list):
            problems.append("references: expected list")
        else:
            for idx, r in enumerate(refs):
                prefix = f"references[{idx}]"
                if not isinstance(r, Mapping):
                    problems.append(f"{prefix}: expected object")
                    continue
                r_path = r.get("path")
                linked = r.get("link") is True
                if not isinstance(r_path, str) or not r_path.strip():
                    problems.append(f"{prefix}.path: expected non-empty string")
                elif not linked and not _is_safe_project_relative(r_path):
                    # Linked references (attached without copying) point outside the
                    # project by design, exactly like a linked presentation.
                    problems.append(f"{prefix}.path: expected safe project-relative path")
                if "language" in r and not isinstance(r["language"], str):
                    problems.append(f"{prefix}.language: expected string")
                if "sha256" in r and not isinstance(r["sha256"], str):
                    problems.append(f"{prefix}.sha256: expected string")
                if "read_only" in r and not isinstance(r["read_only"], bool):
                    problems.append(f"{prefix}.read_only: expected boolean")
                if "link" in r and not isinstance(r["link"], bool):
                    problems.append(f"{prefix}.link: expected boolean")

    # files
    if "files" in raw:
        files = raw["files"]
        if not isinstance(files, Mapping):
            problems.append("files: expected object")
        else:
            f_open = files.get("open", [])
            if not isinstance(f_open, list):
                problems.append("files.open: expected list of strings")
            else:
                for idx, item in enumerate(f_open):
                    if not isinstance(item, str):
                        problems.append(f"files.open[{idx}]: expected string")
                    elif not _is_safe_project_relative(item):
                        problems.append(f"files.open[{idx}]: expected safe project-relative path")
            active = files.get("active")
            if active is not None:
                if not isinstance(active, str):
                    problems.append("files.active: expected string or null")
                elif not _is_safe_project_relative(active):
                    problems.append("files.active: expected safe project-relative path")

    # toolchain
    if "toolchain" in raw:
        tc = raw["toolchain"]
        if not isinstance(tc, Mapping):
            problems.append("toolchain: expected object")
        else:
            if tc.get("c_compiler") is not None and not isinstance(tc.get("c_compiler"), str):
                problems.append("toolchain.c_compiler: expected string or null")
            if tc.get("python") is not None and not isinstance(tc.get("python"), str):
                problems.append("toolchain.python: expected string or null")

    # ui
    if "ui" in raw:
        ui = raw["ui"]
        if not isinstance(ui, Mapping):
            problems.append("ui: expected object")
        else:
            if "left_mode" in ui and not isinstance(ui["left_mode"], str):
                problems.append("ui.left_mode: expected string")
            if "split_ratio" in ui:
                sr = ui["split_ratio"]
                if not _is_number(sr) or not (0.0 <= float(sr) <= 1.0):
                    problems.append("ui.split_ratio: expected number between 0 and 1")
            if "last_slide" in ui and ui["last_slide"] is not None and not _is_int(ui["last_slide"]):
                problems.append("ui.last_slide: expected integer or null")
            if "bottom_panel" in ui:
                bp = ui["bottom_panel"]
                if not isinstance(bp, Mapping):
                    problems.append("ui.bottom_panel: expected object")
                else:
                    if "open" in bp and not isinstance(bp["open"], bool):
                        problems.append("ui.bottom_panel.open: expected boolean")
                    if "height" in bp and not _is_int(bp["height"]):
                        problems.append("ui.bottom_panel.height: expected integer")
                    if "tab" in bp and not isinstance(bp["tab"], str):
                        problems.append("ui.bottom_panel.tab: expected string")

    # run
    if "run" in raw:
        run = raw["run"]
        if not isinstance(run, Mapping):
            problems.append("run: expected object")
        else:
            if "timeout_s" in run:
                ts = run["timeout_s"]
                if not _is_number(ts) or float(ts) <= 0.0:
                    problems.append("run.timeout_s: expected positive number")
            if "args" in run:
                args = run["args"]
                if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
                    problems.append("run.args: expected list of strings")
            if "env" in run:
                env = run["env"]
                if not isinstance(env, Mapping) or not all(
                    isinstance(k, str) and isinstance(v, str) for k, v in env.items()
                ):
                    problems.append("run.env: expected mapping of string to string")

    # settings
    if "settings" in raw and not isinstance(raw["settings"], Mapping):
        problems.append("settings: expected object")

    # cues (v2). Only the container is strict: a bad entry shows as a broken cue in the
    # Cue list instead of refusing to open the whole project.
    if "cues" in raw and not isinstance(raw["cues"], list):
        problems.append("cues: expected list")

    return problems


def migrate(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Deep-copy raw manifest and apply MIGRATIONS sequentially up to CURRENT_SCHEMA_VERSION."""
    if not isinstance(raw, Mapping):
        raise ValidationError(
            "MANIFEST_INVALID",
            "The project manifest is not a valid JSON object.",
            recovery_action="choose_another_file",
        )
    data: dict[str, Any] = copy.deepcopy(dict(raw))
    ver = data.get("schema_version")
    if not _is_int(ver) or ver < 0:
        raise ValidationError(
            "MANIFEST_INVALID",
            "The project manifest is missing a valid schema_version.",
            recovery_action="choose_another_file",
        )

    while ver < CURRENT_SCHEMA_VERSION:
        step = MIGRATIONS.get(ver)
        if step is None:
            raise ValidationError(
                "MIGRATION_MISSING",
                f"Cannot upgrade project manifest from schema version {ver} to {CURRENT_SCHEMA_VERSION}.",
                recovery_action="choose_another_file",
            )
        data = step(copy.deepcopy(data))
        next_ver = data.get("schema_version")
        if not _is_int(next_ver) or next_ver <= ver:
            data["schema_version"] = ver + 1
            ver = ver + 1
        else:
            ver = next_ver

    return data


_NEWER_TOLERATED: tuple[str, ...] = (
    "project_id:",
    "created_utc:",
    "last_opened_utc:",
    "presentation.last_modified_utc:",
)


def parse_manifest(text: str) -> tuple[Manifest, SchemaCompat]:
    """Parse, classify, migrate (if older), and validate a project manifest JSON string."""
    encoded_len = len(text.encode("utf-8"))
    if encoded_len > MAX_MANIFEST_BYTES:
        raise ValidationError(
            "MANIFEST_TOO_LARGE",
            "The project file project.pw.json exceeds the 1 MB size limit.",
            recovery_action="choose_another_file",
        )

    try:
        raw = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise FileCorruptionError(
            "MANIFEST_CORRUPT",
            "The project file project.pw.json is not valid JSON.",
            recovery_action="choose_another_file",
            detail=str(exc),
            cause=exc,
        ) from exc

    if not isinstance(raw, Mapping):
        raise ValidationError(
            "MANIFEST_INVALID",
            "The project file project.pw.json must contain a JSON object at the top level.",
            recovery_action="choose_another_file",
        )

    compat = classify(raw)
    if compat == SchemaCompat.INVALID:
        problems = validate(raw)
        raise ValidationError(
            "MANIFEST_INVALID",
            "The project file project.pw.json has an invalid schema version.",
            recovery_action="choose_another_file",
            detail="; ".join(problems) if problems else "schema_version: invalid",
        )

    # A file from a newer release is still checked field by field: forward compatibility only
    # needs its unknown keys kept (they survive in ``extra``), not bad known fields (HP-001).
    working: Mapping[str, Any] = raw
    if compat == SchemaCompat.OLDER:
        working = migrate(raw)

    problems = validate(working)
    if compat == SchemaCompat.NEWER:
        # A newer release may change how ids and timestamps are written; tolerate only those.
        problems = [p for p in problems if not p.startswith(_NEWER_TOLERATED)]
    if problems:
        raise ValidationError(
            "MANIFEST_INVALID",
            "The project file project.pw.json contains invalid settings or fields.",
            recovery_action="choose_another_file",
            detail="; ".join(problems),
        )

    return Manifest.from_dict(working), compat


def dump_manifest(m: Manifest) -> str:
    """Serialize a Manifest to formatted JSON with 2-space indent and trailing newline."""
    return json.dumps(m.to_dict(), indent=2) + "\n"
