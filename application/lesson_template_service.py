"""Lesson-template library service: built-ins, zip export/import, and scaffolding (R3-1)."""
from __future__ import annotations

import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from core.atomicio import atomic_write_text
from domain.lesson_templates import (
    BUILTIN_TEMPLATES,
    LessonTemplate,
    TemplateFile,
    code_safe,
    parse_template_json,
    substitute_tokens,
    validate_safe_rel_path,
)

MAX_TEMPLATE_FILES = 50
MAX_TEMPLATE_UNCOMPRESSED_BYTES = 2 * 1024 * 1024  # 2 MB


class LessonTemplateService:
    """Manages built-in and user lesson templates safely (Qt-free)."""

    def __init__(self, extra_templates: Optional[List[LessonTemplate]] = None) -> None:
        self._templates: Dict[str, LessonTemplate] = {t.id: t for t in BUILTIN_TEMPLATES}
        for t in extra_templates or ():
            self._templates[t.id] = t

    def list_templates(self) -> List[LessonTemplate]:
        return list(self._templates.values())

    def get(self, template_id: str) -> Optional[LessonTemplate]:
        return self._templates.get(template_id)

    def register(self, template: LessonTemplate) -> None:
        self._templates[template.id] = template

    def export_zip(self, template: LessonTemplate, dest_zip: Path) -> Path:
        dest = Path(dest_zip)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            manifest = template.to_dict()
            manifest["files"] = [{"path": f.rel_path, "content": ""} for f in template.files]
            zf.writestr("template.json", json.dumps(manifest, indent=2, ensure_ascii=False))
            for f in template.files:
                safe = validate_safe_rel_path(f.rel_path, what="template export path")
                zf.writestr(safe, f.content)
        return dest

    def load_zip(self, zip_path: Path) -> LessonTemplate:
        path = Path(zip_path)
        if not path.is_file():
            raise ValueError(f"Template archive not found: {path}")
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_TEMPLATE_FILES + 1:
                raise ValueError(f"Template archive has too many files (max {MAX_TEMPLATE_FILES}).")
            total_bytes = 0
            entries: dict[str, bytes] = {}
            for info in infos:
                if info.is_dir():
                    continue
                safe_name = validate_safe_rel_path(info.filename, what="archive entry")
                total_bytes += info.file_size
                if total_bytes > MAX_TEMPLATE_UNCOMPRESSED_BYTES:
                    raise ValueError("Template archive exceeds maximum uncompressed size (2 MB).")
                raw = zf.read(info.filename)
                if len(raw) > MAX_TEMPLATE_UNCOMPRESSED_BYTES:
                    raise ValueError("Template file exceeds maximum size.")
                entries[safe_name] = raw

            if "template.json" not in entries:
                raise ValueError("Template archive is missing template.json.")
            tpl = parse_template_json(entries["template.json"].decode("utf-8"))

            loaded_files: list[TemplateFile] = []
            for tf in tpl.files:
                if tf.rel_path in entries:
                    content = entries[tf.rel_path].decode("utf-8")
                else:
                    content = tf.content
                loaded_files.append(TemplateFile(rel_path=tf.rel_path, content=content))
            return LessonTemplate(
                schema_version=tpl.schema_version,
                id=tpl.id,
                name=tpl.name,
                subject=tpl.subject,
                language=tpl.language,
                description=tpl.description,
                default_topic=tpl.default_topic,
                files=tuple(loaded_files),
            )

    def render(self, template_id: str, *, topic: str, project_name: str) -> List[tuple[str, str]]:
        """The template's files as (relative path, text), with the topic filled in."""
        tpl = self._templates.get(template_id)
        if tpl is None:
            raise KeyError(f"Unknown template: {template_id!r}")
        chosen = " ".join((topic or "").split()) or tpl.default_topic
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        out: List[tuple[str, str]] = []
        for tf in tpl.files:
            prose = tf.rel_path.lower().endswith((".md", ".txt"))

            def fill(text: str, safe: bool) -> str:
                return substitute_tokens(
                    text,
                    topic=code_safe(chosen) if safe else chosen,
                    project_name=code_safe(project_name) if safe else project_name,
                    language=tpl.language,
                    date_str=date_str,
                )

            rel = validate_safe_rel_path(fill(tf.rel_path, True), what="generated file path")
            out.append((rel, fill(tf.content, not prose)))
        return out

    def create_project_from_template(
        self,
        template_id: str,
        parent_dir: Path,
        project_name: str,
        *,
        topic: str = "",
    ) -> Path:
        tpl = self._templates.get(template_id)
        if tpl is None:
            raise KeyError(f"Unknown template: {template_id!r}")
        safe_name = validate_safe_rel_path(project_name, what="project name").split("/")[-1]
        root = Path(parent_dir).resolve()
        dest = (root / safe_name).resolve()
        try:
            dest.relative_to(root)
        except ValueError as exc:
            raise ValueError("Project path escapes parent folder.") from exc
        if dest.exists():
            raise FileExistsError(f"Folder already exists: {dest}")

        chosen_topic = " ".join((topic or "").split()) or tpl.default_topic
        files = self.render(template_id, topic=topic, project_name=safe_name)
        dest.mkdir(parents=True, exist_ok=False)

        for rel_safe, body in files:
            target = (dest / rel_safe).resolve()
            try:
                target.relative_to(dest)
            except ValueError as exc:
                raise ValueError(f"Generated file escapes project folder: {rel_safe}") from exc
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(target, body)

        meta = {
            "schema_version": 1,
            "name": safe_name,
            "language": tpl.language,
            "template_id": tpl.id,
            "template_name": tpl.name,
            "subject": tpl.subject,
            "topic": chosen_topic,
            "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        atomic_write_text(dest / "project.json", json.dumps(meta, indent=2, ensure_ascii=False))
        return dest
