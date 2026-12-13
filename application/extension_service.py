from __future__ import annotations

# NOTE: ExtensionService isolates per-extension load and diagnostic faults so user packs never break core editing.
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

from contracts.errors import ValidationError
from contracts.view_states import ProblemItem
from core.atomicio import atomic_write_text
from domain.extensions import (
    ContributedDiagnosticRule,
    ContributedRunner,
    ContributedSnippet,
    ExtensionManifest,
    builtin_extensions,
    parse_pwext_manifest,
    parse_vscode_snippets,
    strip_jsonc_comments_and_commas,
    validate_extension_file_path,
)
from domain.language_profile import LanguageProfile, LanguageRegistry, default_registry

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExtensionItemView:
    """Immutable UI summary of an installed or built-in classroom extension."""

    id: str
    name: str
    version: str
    description: str
    kind: str
    builtin: bool
    enabled: bool
    source_path: str = ""
    languages: Tuple[str, ...] = ()
    snippet_count: int = 0
    rule_count: int = 0
    runner_count: int = 0
    fault: str = ""


class ExtensionService:
    """Manage built-in and user declarative extensions, snippets, runners, and rules."""

    def __init__(
        self,
        *,
        extensions_dir: Optional[Path] = None,
        disabled_ids: Sequence[str] = (),
        on_disabled_changed: Callable[[Tuple[str, ...]], None] = lambda ids: None,
        safe_mode: bool = False,
    ) -> None:
        self._extensions_dir = extensions_dir
        self._safe_mode = safe_mode
        self._disabled: set[str] = {str(x).strip().lower() for x in disabled_ids if str(x).strip()}
        self._on_disabled_changed = on_disabled_changed
        self._builtins: dict[str, ExtensionManifest] = {
            ext.id: ext for ext in builtin_extensions()
        }
        if safe_mode:
            self._disabled.update(self._builtins)
        self._user: dict[str, ExtensionManifest] = {}
        self._load_faults: dict[str, str] = {}
        self._runtime_faults: dict[str, str] = {}
        self._compiled_regex: dict[tuple[str, str], re.Pattern[str]] = {}
        self.reload_user_extensions()

    @property
    def extensions_dir(self) -> Optional[Path]:
        """Return the configured user extension directory, if any."""
        return self._extensions_dir

    def reload_user_extensions(self) -> None:
        """Scan extensions_dir for .pwext.json and .code-snippets files safely."""
        self._user.clear()
        self._load_faults.clear()
        if self._extensions_dir is None or not self._extensions_dir.is_dir():
            return

        for candidate in sorted(self._extensions_dir.iterdir(), key=lambda p: p.name.lower()):
            if not candidate.is_file():
                continue
            lower = candidate.name.lower()
            if not (lower.endswith(".pwext.json") or lower.endswith(".code-snippets")):
                continue
            try:
                manifest = self._load_manifest_from_file(candidate)
                if manifest.id in self._builtins:
                    self._load_faults[str(candidate)] = (
                        f"Extension id '{manifest.id}' conflicts with a built-in extension."
                    )
                    continue
                self._user[manifest.id] = manifest
                if self._safe_mode:
                    # --safe promises "all extensions disabled": the teacher's own ones too,
                    # since a broken one is exactly why safe mode is used (HPB-016).
                    self._disabled.update({manifest.id, manifest.id.strip().lower()})
            except Exception as exc:
                logger.warning("Failed to load user extension %s: %s", candidate, exc)
                self._load_faults[str(candidate)] = str(exc)

    def _load_manifest_from_file(self, path: Path) -> ExtensionManifest:
        kind = validate_extension_file_path(path)
        raw = path.read_text(encoding="utf-8")
        if kind == "pwext":
            try:
                cleaned = strip_jsonc_comments_and_commas(raw)
                payload = json.loads(cleaned)
            except ValidationError:
                raise
            except Exception as exc:
                raise ValidationError(
                    "INVALID_EXTENSION_JSON",
                    f"Could not parse '{path.name}': {exc}",
                    recovery_action="fix_extension_json",
                    cause=exc,
                ) from exc
            if not isinstance(payload, dict):
                raise ValidationError(
                    "INVALID_EXTENSION_JSON",
                    f"'{path.name}' must contain a top-level JSON object.",
                    recovery_action="fix_extension_json",
                )
            return parse_pwext_manifest(payload, source_path=str(path), builtin=False)

        # VS Code .code-snippets file
        stem = path.name[: -len(".code-snippets")]
        slug = re.sub(r"[^a-z0-9._-]+", "-", stem.lower()).strip("-._") or "snippets"
        ext_id = f"user.snippets.{slug}"[:64]
        inferred_scopes: Tuple[str, ...] = ()
        if stem.lower() in ("c", "cpp", "c++", "python", "py"):
            inferred_scopes = (
                "cpp" if stem.lower() in ("cpp", "c++") else "python" if stem.lower() in ("python", "py") else "c",
            )
        snippets = parse_vscode_snippets(
            raw,
            extension_id=ext_id,
            default_scopes=inferred_scopes,
        )
        return ExtensionManifest(
            id=ext_id,
            name=f"Snippets: {stem}",
            version="1.0.0",
            description=f"Imported VS Code .code-snippets pack ({len(snippets)} snippet(s)).",
            builtin=False,
            kind="code-snippets",
            source_path=str(path),
            snippets=snippets,
        )

    def all_manifests(self) -> Tuple[ExtensionManifest, ...]:
        """Return built-in followed by user manifests."""
        return (*self._builtins.values(), *self._user.values())

    def enabled_manifests(self) -> Tuple[ExtensionManifest, ...]:
        """Return only currently enabled manifests."""
        return tuple(m for m in self.all_manifests() if m.id not in self._disabled)

    def is_enabled(self, ext_id: str) -> bool:
        """Return True if ext_id is known and not disabled."""
        norm = ext_id.strip().lower()
        known = norm in self._builtins or norm in self._user
        return known and norm not in self._disabled

    def disabled_ids(self) -> Tuple[str, ...]:
        """Return sorted tuple of disabled extension IDs."""
        return tuple(sorted(self._disabled))

    def set_enabled(self, ext_id: str, enabled: bool) -> None:
        """Enable or disable an extension by ID and notify persistence callback."""
        norm = ext_id.strip().lower()
        if norm not in self._builtins and norm not in self._user:
            raise ValidationError(
                "UNKNOWN_EXTENSION",
                f"Extension '{ext_id}' is not installed.",
                recovery_action="refresh_extensions",
            )
        changed = False
        if enabled and norm in self._disabled:
            self._disabled.remove(norm)
            changed = True
        elif not enabled and norm not in self._disabled:
            self._disabled.add(norm)
            changed = True
        if changed:
            self._on_disabled_changed(self.disabled_ids())

    def import_file(self, source_path: Path) -> ExtensionManifest:
        """Validate and copy a .pwext.json or .code-snippets file into extensions_dir."""
        src = Path(source_path)
        validate_extension_file_path(src)
        if not src.is_file():
            raise ValidationError(
                "EXTENSION_FILE_NOT_FOUND",
                f"Extension file '{src}' does not exist.",
                recovery_action="choose_existing_file",
            )
        manifest = self._load_manifest_from_file(src)
        if manifest.id in self._builtins:
            raise ValidationError(
                "BUILTIN_ID_CONFLICT",
                f"Extension ID '{manifest.id}' is reserved by a built-in pack.",
                recovery_action="rename_extension_id",
            )

        dest_path = src
        if self._extensions_dir is not None:
            self._extensions_dir.mkdir(parents=True, exist_ok=True)
            dest_path = self._extensions_dir / src.name
            if dest_path.resolve() != src.resolve():
                raw_text = src.read_text(encoding="utf-8")
                atomic_write_text(dest_path, raw_text)
            manifest = self._load_manifest_from_file(dest_path)

        self._user[manifest.id] = manifest
        self._disabled.discard(manifest.id)
        self._on_disabled_changed(self.disabled_ids())
        return manifest

    def remove_user_extension(self, ext_id: str) -> bool:
        """Remove an imported user extension; built-in extensions cannot be deleted."""
        norm = ext_id.strip().lower()
        if norm in self._builtins:
            raise ValidationError(
                "CANNOT_REMOVE_BUILTIN",
                "Built-in classroom extensions cannot be deleted; disable them instead.",
                recovery_action="disable_extension",
            )
        manifest = self._user.pop(norm, None)
        if manifest is None:
            return False
        if (
            manifest.source_path
            and self._extensions_dir is not None
            and Path(manifest.source_path).is_file()
        ):
            try:
                target = Path(manifest.source_path).resolve()
                if target.parent == self._extensions_dir.resolve():
                    target.unlink()
            except OSError as exc:
                logger.warning("Could not unlink extension file %s: %s", manifest.source_path, exc)
        if norm in self._disabled:
            self._disabled.remove(norm)
            self._on_disabled_changed(self.disabled_ids())
        return True

    def items(self) -> Tuple[ExtensionItemView, ...]:
        """Return immutable UI view rows for all installed extensions."""
        rows: list[ExtensionItemView] = []
        for m in self.all_manifests():
            rows.append(
                ExtensionItemView(
                    id=m.id,
                    name=m.name,
                    version=m.version,
                    description=m.description,
                    kind=m.kind,
                    builtin=m.builtin,
                    enabled=m.id not in self._disabled,
                    source_path=m.source_path,
                    languages=tuple(lp.display_name for lp in m.languages),
                    snippet_count=len(m.snippets),
                    rule_count=len(m.diagnostic_rules),
                    runner_count=len(m.runners),
                    fault=self._runtime_faults.get(m.id, ""),
                )
            )
        return tuple(rows)

    def load_faults(self) -> dict[str, str]:
        """Return a copy of file-level load faults encountered during discovery."""
        return dict(self._load_faults)

    def build_language_registry(self) -> LanguageRegistry:
        """Construct a LanguageRegistry combining core C/Python with enabled extensions."""
        reg = default_registry()
        for manifest in self.enabled_manifests():
            for profile in manifest.languages:
                reg.register(profile)
        return reg

    def language_for_path(self, path_or_ext: str) -> Optional[LanguageProfile]:
        """Resolve a LanguageProfile from core + enabled extensions for path_or_ext."""
        return self.build_language_registry().by_extension(path_or_ext)

    def snippets_for(self, language_id: str) -> Tuple[ContributedSnippet, ...]:
        """Return all enabled snippets matching language_id."""
        matched: list[ContributedSnippet] = []
        for manifest in self.enabled_manifests():
            for snippet in manifest.snippets:
                if snippet.matches_language(language_id):
                    matched.append(snippet)
        return tuple(matched)

    def runner_for_path(self, path_or_ext: str) -> Optional[ContributedRunner]:
        """Return an enabled ContributedRunner matching path_or_ext, if any."""
        cleaned = path_or_ext.strip().replace("\\", "/")
        if not cleaned:
            return None
        filename = cleaned.rsplit("/", 1)[-1]
        ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ("." + filename.lower())
        for manifest in self.enabled_manifests():
            for runner in manifest.runners:
                if ext in runner.extensions:
                    return runner
        return None

    def evaluate_diagnostics(
        self,
        text: str,
        language_id: str,
        *,
        file: str = "",
        custom_matcher: Optional[
            Callable[[ContributedDiagnosticRule, str], Sequence[Tuple[int, int]]]
        ] = None,
    ) -> list[ProblemItem]:
        """Run enabled diagnostic rules with per-rule fault isolation."""
        lang = language_id.strip().lower()
        results: list[ProblemItem] = []

        for manifest in self.enabled_manifests():
            for rule in manifest.diagnostic_rules:
                if rule.languages and lang not in rule.languages:
                    continue
                try:
                    if custom_matcher is not None:
                        hits = list(custom_matcher(rule, text))
                    else:
                        cache_key = (manifest.id, rule.id)
                        regex = self._compiled_regex.get(cache_key)
                        if regex is None:
                            regex = re.compile(rule.pattern, re.MULTILINE)
                            self._compiled_regex[cache_key] = regex
                        hits = []
                        for match in regex.finditer(text):
                            line_no = text.count("\n", 0, match.start()) + 1
                            line_start = text.rfind("\n", 0, match.start())
                            col_no = match.start() - (0 if line_start == -1 else line_start + 1) + 1
                            hits.append((line_no, col_no))

                    for idx, (line_no, col_no) in enumerate(hits, start=1):
                        results.append(
                            ProblemItem(
                                id=f"ext:{manifest.id}:{rule.id}:{file}:{line_no}:{idx}",
                                category=rule.category,
                                message=rule.message,
                                why=rule.why,
                                file=file,
                                line=line_no,
                                col=col_no,
                                severity=rule.severity,
                            )
                        )
                except Exception as exc:
                    logger.warning(
                        "Isolated diagnostic rule fault in %s/%s: %s",
                        manifest.id,
                        rule.id,
                        exc,
                    )
                    self._runtime_faults[manifest.id] = f"Rule '{rule.id}' failed: {exc}"
        return results
