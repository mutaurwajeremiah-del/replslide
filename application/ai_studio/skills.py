"""Skill packages on disk for ReplSlide AI Studio (Qt-free).

A skill is a folder with ``SKILL.md`` (concise instructions; its "## Brief for the AI" section is
what a provider sees), ``manifest.json`` (the versioned :class:`SkillManifest`), and optional
``references/``, ``schemas/``, ``templates/`` and ``examples/``.

Two places are searched:

* the **bundled** skills shipped with the app (``resources/skills``), read-only;
* the teacher's **user** folder (``%APPDATA%/ReplSlide/skills``). A user folder with the same
  skill id *customizes* the bundled skill; a new id adds a skill of the teacher's own.

On/off switches and per-skill settings live in ``skills_state.json`` in the user folder, so a
bundled skill can be turned off or tuned without copying it. Nothing here runs skill content as
code: validators are named in the manifest and implemented in ``skill_validators.py``.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from domain.ai_studio.skill_manifest import (
    SKILL_STAGES,
    SkillManifest,
    SkillRegistry,
    parse_skill_manifest,
    validate_skill_manifest,
)

logger = logging.getLogger(__name__)

STATE_FILE = "skills_state.json"
TEMPLATE_FOLDER = "_template"
REMOVED_FOLDER = "_removed"
#: The part of SKILL.md sent to an AI provider (when the teacher uses one) is capped at this size.
BRIEF_LIMIT = 900
_FOLDER_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")
_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def bundled_skills_dir() -> Path:
    """``resources/skills`` in a source checkout or a frozen (PyInstaller) build."""
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parents[2]
    return root / "resources" / "skills"


def default_user_skills_dir() -> Path:
    from core.paths import app_config_dir

    return app_config_dir() / "skills"


def parse_frontmatter(text: str) -> Dict[str, str]:
    """``name`` / ``description`` from a SKILL.md YAML-style header (flat ``key: value`` only)."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    out: Dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def extract_section(text: str, heading: str) -> str:
    """Body of the ``## heading`` section of a Markdown document ('' if absent)."""
    pat = re.compile(r"^##\s+" + re.escape(heading) + r"\s*$(.*?)(?=^##\s|\Z)", re.MULTILINE | re.DOTALL | re.IGNORECASE)
    m = pat.search(text)
    return m.group(1).strip() if m else ""


def check_skill_md(text: str) -> List[str]:
    """Problems with a SKILL.md: missing header fields or a missing brief."""
    errs: List[str] = []
    fm = parse_frontmatter(text)
    if not fm.get("name"):
        errs.append("SKILL.md needs a header with 'name:' between --- lines")
    if not fm.get("description"):
        errs.append("SKILL.md header needs 'description:'")
    if not extract_section(text, "Brief for the AI"):
        errs.append("SKILL.md needs a '## Brief for the AI' section")
    return errs


@dataclass
class SkillPackage:
    manifest: SkillManifest
    folder: Path
    origin: str  # bundled | customized | user
    instructions: str
    bundled_folder: Optional[Path] = None
    warnings: List[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.manifest.id

    @property
    def name(self) -> str:
        return self.manifest.name

    @property
    def brief(self) -> str:
        b = " ".join(extract_section(self.instructions, "Brief for the AI").split())
        return b[:BRIEF_LIMIT]

    def files(self, kind: str) -> List[Path]:
        """Files under references/, schemas/, templates/ or examples/."""
        d = self.folder / kind
        return sorted(p for p in d.rglob("*") if p.is_file()) if d.is_dir() else []

    def template_text(self, name: str) -> str:
        """A template from this skill (the teacher's copy first, then the bundled one)."""
        for root in (self.folder, self.bundled_folder):
            if root is not None and (root / "templates" / name).is_file():
                return (root / "templates" / name).read_text(encoding="utf-8")
        return ""


@dataclass
class SkillLoadProblem:
    folder: str
    message: str


def _load_folder(folder: Path, origin: str) -> tuple[Optional[SkillPackage], Optional[str]]:
    mf, md = folder / "manifest.json", folder / "SKILL.md"
    if not mf.is_file() or not md.is_file():
        return None, "needs both manifest.json and SKILL.md"
    try:
        manifest = parse_skill_manifest(mf.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        return None, f"manifest.json is not valid JSON ({exc})"
    errs = validate_skill_manifest(manifest)
    try:
        text = md.read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"cannot read SKILL.md ({exc})"
    errs.extend(check_skill_md(text))
    if errs:
        return None, "; ".join(errs)
    return SkillPackage(manifest=manifest, folder=folder, origin=origin, instructions=text), None


class SkillLibrary:
    """All skills the app can use, with the teacher's switches and settings applied."""

    def __init__(self, bundled_dir: Optional[Path] = None, user_dir: Optional[Path] = None) -> None:
        self.bundled_dir = Path(bundled_dir) if bundled_dir is not None else bundled_skills_dir()
        #: None = keep switches and settings in memory only (tests, safe mode)
        self.user_dir = Path(user_dir) if user_dir is not None else None
        self._packages: Dict[str, SkillPackage] = {}
        self.problems: List[SkillLoadProblem] = []
        self._disabled: set[str] = set()
        self._settings: Dict[str, Dict[str, Any]] = {}
        self._load_state()
        self.reload()

    # -- discovery ---------------------------------------------------------------------

    def _skill_folders(self, root: Optional[Path]) -> Iterable[Path]:
        if root is None or not root.is_dir():
            return []
        return sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))

    def reload(self) -> None:
        from application.ai_studio.skill_validators import VALIDATORS

        self._packages.clear()
        self.problems = []
        bundled: Dict[str, SkillPackage] = {}
        for folder in self._skill_folders(self.bundled_dir):
            pkg, err = _load_folder(folder, "bundled")
            if pkg is None:
                self.problems.append(SkillLoadProblem(str(folder), err or "invalid"))
                continue
            bundled[pkg.id] = pkg
        self._packages.update(bundled)
        for folder in self._skill_folders(self.user_dir):
            pkg, err = _load_folder(folder, "user")
            if pkg is None:
                self.problems.append(SkillLoadProblem(str(folder), err or "invalid"))
                continue
            base = bundled.get(pkg.id)
            if base is not None:
                pkg.origin, pkg.bundled_folder = "customized", base.folder
            self._packages[pkg.id] = pkg
        for pkg in self._packages.values():
            unknown = [v for v in pkg.manifest.validators if v not in VALIDATORS]
            if unknown:
                pkg.warnings.append(f"unknown validator(s) skipped: {', '.join(unknown)}")
            missing = [d for d in pkg.manifest.dependencies if d not in self._packages]
            if missing:
                pkg.warnings.append(f"depends on missing skill(s): {', '.join(missing)}")
            pkg.manifest.enabled = pkg.id not in self._disabled

    def packages(self) -> List[SkillPackage]:
        """Every loaded skill, in pipeline-stage order, then by name."""
        order = {s: i for i, s in enumerate(SKILL_STAGES)}
        return sorted(self._packages.values(), key=lambda p: (order.get(p.manifest.stage, 99), p.name.lower()))

    def get(self, skill_id: str) -> Optional[SkillPackage]:
        return self._packages.get(skill_id)

    def registry(self) -> SkillRegistry:
        return SkillRegistry(p.manifest for p in self._packages.values())

    # -- switches and settings (persisted in skills_state.json) --------------------------

    def _state_path(self) -> Optional[Path]:
        return self.user_dir / STATE_FILE if self.user_dir is not None else None

    def _load_state(self) -> None:
        path = self._state_path()
        if path is None or not path.is_file():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("Skill state %s unreadable, using defaults: %s", path, exc)
            return
        if isinstance(raw, Mapping):
            self._disabled = {str(x) for x in raw.get("disabled", []) if isinstance(x, str)}
            st = raw.get("settings", {})
            if isinstance(st, Mapping):
                self._settings = {str(k): dict(v) for k, v in st.items() if isinstance(v, Mapping)}

    def _save_state(self) -> None:
        path = self._state_path()
        if path is None:
            return
        from core.atomicio import atomic_write_text

        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"schema": 1, "disabled": sorted(self._disabled), "settings": self._settings}
        atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False))

    def is_enabled(self, skill_id: str) -> bool:
        return skill_id in self._packages and skill_id not in self._disabled

    def set_enabled(self, skill_id: str, enabled: bool) -> None:
        if skill_id not in self._packages:
            raise KeyError(skill_id)
        (self._disabled.discard if enabled else self._disabled.add)(skill_id)
        self._packages[skill_id].manifest.enabled = bool(enabled)
        self._save_state()

    def settings_for(self, skill_id: str) -> Dict[str, Any]:
        """The skill's settings: manifest defaults overlaid with the teacher's saved values."""
        pkg = self._packages.get(skill_id)
        if pkg is None:
            return {}
        saved = self._settings.get(skill_id, {})
        out: Dict[str, Any] = {}
        for s in pkg.manifest.settings:
            out[s.key] = s.coerce(saved[s.key]) if s.key in saved else s.default
        return out

    def set_setting(self, skill_id: str, key: str, value: Any) -> Any:
        pkg = self._packages.get(skill_id)
        if pkg is None:
            raise KeyError(skill_id)
        spec = next((s for s in pkg.manifest.settings if s.key == key), None)
        if spec is None:
            raise KeyError(f"{skill_id} has no setting '{key}'")
        v = spec.coerce(value)
        self._settings.setdefault(skill_id, {})[key] = v
        self._save_state()
        return v

    def reset_settings(self, skill_id: str) -> None:
        self._settings.pop(skill_id, None)
        self._save_state()

    # -- teacher's own copies ------------------------------------------------------------

    def _need_user_dir(self) -> Path:
        if self.user_dir is None:
            raise RuntimeError("No folder for your own skills is configured.")
        self.user_dir.mkdir(parents=True, exist_ok=True)
        return self.user_dir

    def customize(self, skill_id: str) -> Path:
        """Copy a bundled skill into the user folder (once) so it can be edited; returns the copy."""
        pkg = self._packages.get(skill_id)
        if pkg is None:
            raise KeyError(skill_id)
        if pkg.origin != "bundled":
            return pkg.folder
        dest = self._need_user_dir() / pkg.folder.name
        if not dest.exists():
            shutil.copytree(pkg.folder, dest)
        self.reload()
        return dest

    def save_instructions(self, skill_id: str, text: str) -> Path:
        """Save an edited SKILL.md (customizing a bundled skill first). Refuses an invalid one."""
        errs = check_skill_md(text)
        if errs:
            raise ValueError("; ".join(errs))
        folder = self.customize(skill_id)
        from core.atomicio import atomic_write_text

        atomic_write_text(folder / "SKILL.md", text)
        self.reload()
        return folder / "SKILL.md"

    def save_manifest(self, skill_id: str, text: str) -> Path:
        """Save an edited manifest.json. It must parse, validate and keep the same id."""
        try:
            manifest = parse_skill_manifest(text)
        except ValueError as exc:
            raise ValueError(f"Not valid JSON: {exc}") from exc
        errs = validate_skill_manifest(manifest)
        if manifest.id != skill_id:
            errs.append(f"the id must stay '{skill_id}'")
        if errs:
            raise ValueError("; ".join(errs))
        folder = self.customize(skill_id)
        from core.atomicio import atomic_write_text

        atomic_write_text(folder / "manifest.json", json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False) + "\n")
        self.reload()
        return folder / "manifest.json"

    def _set_aside(self, folder: Path) -> Path:
        """Move a user skill folder to ``_removed/`` (kept, not deleted)."""
        dest_root = self._need_user_dir() / REMOVED_FOLDER
        dest_root.mkdir(parents=True, exist_ok=True)
        dest = dest_root / f"{folder.name}-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.move(str(folder), str(dest))
        return dest

    def reset_to_bundled(self, skill_id: str) -> Path:
        """Drop the teacher's copy of a bundled skill; the copy is kept in ``_removed/``."""
        pkg = self._packages.get(skill_id)
        if pkg is None or pkg.origin != "customized":
            raise ValueError("Only a customized bundled skill can be reset.")
        moved = self._set_aside(pkg.folder)
        self.reload()
        return moved

    def remove_user_skill(self, skill_id: str) -> Path:
        """Set aside a skill the teacher added (not a bundled one); kept in ``_removed/``."""
        pkg = self._packages.get(skill_id)
        if pkg is None or pkg.origin != "user":
            raise ValueError("Only a skill you added yourself can be removed.")
        moved = self._set_aside(pkg.folder)
        self._disabled.discard(skill_id)
        self._settings.pop(skill_id, None)
        self._save_state()
        self.reload()
        return moved

    def create_skill(self, folder_name: str, name: str, description: str = "") -> SkillPackage:
        """A new skill of the teacher's own, from ``resources/skills/_template``."""
        if not _FOLDER_RE.fullmatch(folder_name):
            raise ValueError("Use 2-48 lowercase letters, digits and dashes for the folder name.")
        skill_id = f"user.{folder_name}"
        if skill_id in self._packages:
            raise ValueError(f"A skill called '{folder_name}' already exists.")
        dest = self._need_user_dir() / folder_name
        if dest.exists():
            raise ValueError(f"The folder {dest} already exists.")
        shutil.copytree(self.bundled_dir / TEMPLATE_FOLDER, dest)
        desc = description.strip() or f"{name.strip()}: a skill of my own."
        md = (dest / "SKILL.md").read_text(encoding="utf-8")
        md = md.replace("{folder}", folder_name).replace("{name}", name.strip()).replace("{description}", desc)
        (dest / "SKILL.md").write_text(md, encoding="utf-8")
        mf = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
        mf.update({"id": skill_id, "name": name.strip() or folder_name, "description": desc, "source": f"user skill: {folder_name}"})
        (dest / "manifest.json").write_text(json.dumps(mf, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.reload()
        pkg = self._packages.get(skill_id)
        if pkg is None:
            raise ValueError(next((p.message for p in self.problems if p.folder == str(dest)), "the new skill did not load"))
        return pkg

    def import_skill(self, source_folder: Path) -> SkillPackage:
        """Copy a skill folder from elsewhere into the user folder, after checking it."""
        src = Path(source_folder)
        pkg, err = _load_folder(src, "user")
        if pkg is None:
            raise ValueError(f"Not a usable skill: {err}")
        name = src.name.lower() if _FOLDER_RE.fullmatch(src.name.lower()) else re.sub(r"[^a-z0-9-]+", "-", src.name.lower()).strip("-")[:48]
        if not _FOLDER_RE.fullmatch(name):
            raise ValueError("The folder name cannot be used; rename it with letters, digits and dashes.")
        dest = self._need_user_dir() / name
        if dest.exists():
            raise ValueError(f"You already have a skill folder called '{name}'.")
        if pkg.id in self._packages and self._packages[pkg.id].origin != "bundled":
            raise ValueError(f"You already have a skill with the id '{pkg.id}'.")
        shutil.copytree(src, dest)
        self.reload()
        return self._packages[pkg.id]
