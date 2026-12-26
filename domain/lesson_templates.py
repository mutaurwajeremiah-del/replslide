"""Lesson-template library domain models & strict parser (Build File §3.4.6, R3-1).

Qt-free. Handles ``template.json`` validation, path-traversal protection, and
``{{TOPIC}}`` token substitution for both built-in and imported zip templates.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence, Tuple

TEMPLATE_SCHEMA_VERSION = 1
_WIN_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")


def validate_safe_rel_path(raw: str, *, what: str = "path") -> str:
    """Reject absolute paths, drive prefixes, traversal segments, and null bytes."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Invalid {what}: must be a non-empty relative path.")
    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        raise ValueError(f"Invalid {what}: contains control characters.")
    norm = raw.replace("\\", "/").strip()
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise ValueError(f"Invalid {what}: absolute paths are not allowed ({raw!r}).")
    parts = [p for p in norm.split("/") if p]
    if not parts:
        raise ValueError(f"Invalid {what}: empty path.")
    for part in parts:
        if part in (".", ".."):
            raise ValueError(f"Invalid {what}: path traversal is not allowed ({raw!r}).")
        stem = part.split(".", 1)[0].lower()
        if stem in _WIN_RESERVED:
            raise ValueError(f"Invalid {what}: reserved Windows name ({part!r}).")
    return "/".join(parts)


def slugify_topic(topic: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", (topic or "").strip().lower())[:60].strip("_")
    return f"{s}_lesson" if s in _WIN_RESERVED else s or "lesson"


def code_safe(text: str) -> str:
    """A topic goes inside string literals, printf formats and comments of the starter code."""
    flat = " ".join(text.split())
    return flat.replace("\\", "/").replace('"', "'").replace("%", " percent").replace("*/", "* /")


def substitute_tokens(
    text: str,
    *,
    topic: str,
    project_name: str,
    language: str = "",
    date_str: str = "",
) -> str:
    """Replace template placeholder tokens safely without evaluating expressions."""
    clean_topic = (topic or "").strip() or project_name
    replacements = {
        "{{TOPIC}}": clean_topic,
        "{{TOPIC_SLUG}}": slugify_topic(clean_topic),
        "{{PROJECT_NAME}}": project_name,
        "{{LANGUAGE}}": language,
        "{{DATE}}": date_str,
    }
    out = text
    for token, val in replacements.items():
        out = out.replace(token, val)
    return out


@dataclass(frozen=True)
class TemplateFile:
    rel_path: str
    content: str

    def to_dict(self) -> dict[str, str]:
        return {"path": self.rel_path, "content": self.content}


@dataclass(frozen=True)
class LessonTemplate:
    id: str
    name: str
    subject: str
    language: str
    description: str = ""
    default_topic: str = "Introduction"
    files: Tuple[TemplateFile, ...] = ()
    schema_version: int = TEMPLATE_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": int(self.schema_version),
            "id": self.id,
            "name": self.name,
            "subject": self.subject,
            "language": self.language,
            "description": self.description,
            "default_topic": self.default_topic,
            "files": [f.to_dict() for f in self.files],
        }


def parse_template_json(raw: str | Mapping[str, Any]) -> LessonTemplate:
    """Strictly parse ``template.json`` while refusing deep JSON and unsafe paths."""
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except RecursionError as exc:
        raise ValueError("Template JSON is nested too deeply.") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Template JSON is invalid: {exc}") from exc
    if not isinstance(parsed, Mapping):
        raise ValueError("template.json root must be an object.")

    ver = parsed.get("schema_version", 1)
    if isinstance(ver, bool) or not isinstance(ver, int) or ver < 1:
        raise ValueError("schema_version must be a positive integer.")

    tid = parsed.get("id", "")
    if not isinstance(tid, str) or not _ID_RE.fullmatch(tid):
        raise ValueError("template id must match ^[a-z0-9][a-z0-9._-]{1,63}$.")
    name = parsed.get("name", "")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("template name is required.")
    subject = parsed.get("subject", "General")
    if not isinstance(subject, str):
        raise ValueError("template subject must be a string.")
    language = parsed.get("language", "")
    if not isinstance(language, str):
        raise ValueError("template language must be a string.")
    description = parsed.get("description", "")
    if not isinstance(description, str):
        raise ValueError("template description must be a string.")
    default_topic = parsed.get("default_topic", "Introduction")
    if not isinstance(default_topic, str):
        raise ValueError("template default_topic must be a string.")

    raw_files = parsed.get("files", [])
    if not isinstance(raw_files, list):
        raise ValueError("template files must be a list.")
    files: list[TemplateFile] = []
    for i, entry in enumerate(raw_files, start=1):
        if not isinstance(entry, Mapping):
            raise ValueError(f"template file entry {i} must be an object.")
        rel = validate_safe_rel_path(str(entry.get("path", "")), what=f"template file path #{i}")
        content = entry.get("content", "")
        if not isinstance(content, str):
            raise ValueError(f"template file entry {i} content must be a string.")
        files.append(TemplateFile(rel_path=rel, content=content))

    return LessonTemplate(
        schema_version=ver,
        id=tid,
        name=name.strip(),
        subject=subject.strip(),
        language=language.strip(),
        description=description.strip(),
        default_topic=default_topic.strip() or "Introduction",
        files=tuple(files),
    )


BUILTIN_TEMPLATES: Tuple[LessonTemplate, ...] = (
    LessonTemplate(
        id="c_lab",
        name="C Lab",
        subject="Computer Science",
        language="c",
        description="Starter C17 lab with main.c, test cases, and instructor notes.",
        default_topic="Arrays and Pointers",
        files=(
            TemplateFile(
                "src/{{TOPIC_SLUG}}.c",
                "#include <stdio.h>\n\n/* {{PROJECT_NAME}} — {{TOPIC}} */\nint main(void) {\n"
                '    printf("Lab: {{TOPIC}}\\n");\n    return 0;\n}\n',
            ),
            TemplateFile(
                "notes/lesson_notes.md",
                "# {{TOPIC}} — C Lab\n\n## Learning objectives\n- Trace {{TOPIC}} step by step.\n"
                "- Predict output before running.\n\n## Check-in prompt\nWhat changes if the input is empty?\n",
            ),
        ),
    ),
    LessonTemplate(
        id="python_lab",
        name="Python Lab",
        subject="Computer Science",
        language="python",
        description="Starter Python 3 lab with runnable script, predict prompt, and notes.",
        default_topic="Binary Search",
        files=(
            TemplateFile(
                "src/{{TOPIC_SLUG}}.py",
                '"""{{PROJECT_NAME}} — {{TOPIC}}."""\n\n\ndef main() -> None:\n'
                '    print("Python lab: {{TOPIC}}")\n\n\nif __name__ == "__main__":\n    main()\n',
            ),
            TemplateFile(
                "notes/lesson_notes.md",
                "# {{TOPIC}} — Python Lab\n\n## Predict\nAsk students what `main()` prints before running.\n\n"
                "## Modify / Make\nExtend `{{TOPIC_SLUG}}.py` to test an edge case.\n",
            ),
        ),
    ),
    LessonTemplate(
        id="maths_derivation",
        name="Maths Derivation",
        subject="Mathematics",
        language="",
        description="Whiteboard + structured notes workspace for step-by-step derivations.",
        default_topic="Eigenvalues",
        files=(
            TemplateFile(
                "notes/derivation.md",
                "# {{TOPIC}} — Derivation\n\n## Motivation\nWhy do we study {{TOPIC}}?\n\n"
                "## Key steps\n1. State the definition.\n2. Work a concrete 2×2 or numeric example.\n"
                "3. Generalise and check boundary cases.\n",
            ),
            TemplateFile(
                "notes/exit_check.md",
                "# Exit Check: {{TOPIC}}\n\nWrite one sentence explaining the main invariant of {{TOPIC}}.\n",
            ),
        ),
    ),
    LessonTemplate(
        id="slides_code_lecture",
        name="Slides and code lecture",
        subject="Computer Science & Engineering",
        language="python",
        description="Balanced lecture combining slide outline, live demo script, and quiz stub.",
        default_topic="Sorting Algorithms",
        files=(
            TemplateFile(
                "src/{{TOPIC_SLUG}}_demo.py",
                '"""Live coding demo for {{TOPIC}} ({{PROJECT_NAME}})."""\n\n\n'
                'def demo() -> None:\n    print("Live demo: {{TOPIC}}")\n\n\n'
                'if __name__ == "__main__":\n    demo()\n',
            ),
            TemplateFile(
                "notes/slide_outline.md",
                "# {{TOPIC}} — Slide Outline\n\n1. Hook & real-world example\n2. Predict-before-run question\n"
                "3. Live demo (`src/{{TOPIC_SLUG}}_demo.py`)\n4. Common misconception\n5. Summary & exit check\n",
            ),
            TemplateFile(
                "notes/speaker_notes.md",
                "# Speaker Notes: {{TOPIC}}\n\nRemind students to predict before pressing Run program (Ctrl+F5).\n",
            ),
        ),
    ),
)


def get_builtin_template(template_id: str) -> LessonTemplate:
    for tpl in BUILTIN_TEMPLATES:
        if tpl.id == template_id:
            return tpl
    raise KeyError(f"Unknown built-in template: {template_id!r}")
