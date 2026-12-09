"""Versioned SkillManifest contract and registry for ReplSlide AI Studio."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

SKILL_MANIFEST_SCHEMA_VERSION = 1
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_SKILL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")


@dataclass
class SkillManifest:
    id: str
    name: str
    version: str
    description: str
    activation_triggers: List[str] = field(default_factory=list)
    inputs: List[str] = field(default_factory=list)
    outputs: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    required_tools: List[str] = field(default_factory=list)
    optional_tools: List[str] = field(default_factory=list)
    permissions: List[str] = field(default_factory=list)
    external_transmission: bool = False
    license: str = "MIT"
    source: str = ""
    attribution: str = ""
    validation: Dict[str, Any] = field(default_factory=dict)
    schema_version: int = SKILL_MANIFEST_SCHEMA_VERSION
    enabled: bool = True
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "schema_version": int(self.schema_version),
                "id": self.id,
                "name": self.name,
                "version": self.version,
                "description": self.description,
                "activation_triggers": list(self.activation_triggers),
                "inputs": list(self.inputs),
                "outputs": list(self.outputs),
                "dependencies": list(self.dependencies),
                "required_tools": list(self.required_tools),
                "optional_tools": list(self.optional_tools),
                "permissions": list(self.permissions),
                "external_transmission": bool(self.external_transmission),
                "license": self.license,
                "source": self.source,
                "attribution": self.attribution,
                "validation": dict(self.validation),
                "enabled": bool(self.enabled),
            }
        )
        return out


def parse_skill_manifest(raw: Mapping[str, Any] | str) -> SkillManifest:
    """Parse a skill manifest from a dict or JSON string."""
    data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    known = {
        "schema_version",
        "id",
        "name",
        "version",
        "description",
        "activation_triggers",
        "inputs",
        "outputs",
        "dependencies",
        "required_tools",
        "optional_tools",
        "permissions",
        "external_transmission",
        "license",
        "source",
        "attribution",
        "validation",
        "enabled",
    }

    def slist(key: str) -> List[str]:
        val = data.get(key, [])
        if isinstance(val, Sequence) and not isinstance(val, (str, bytes)):
            return [str(x) for x in val]
        return []

    val_map = data.get("validation")
    return SkillManifest(
        schema_version=int(data.get("schema_version", SKILL_MANIFEST_SCHEMA_VERSION)),
        id=str(data.get("id", "")),
        name=str(data.get("name", "")),
        version=str(data.get("version", "")),
        description=str(data.get("description", "")),
        activation_triggers=slist("activation_triggers"),
        inputs=slist("inputs"),
        outputs=slist("outputs"),
        dependencies=slist("dependencies"),
        required_tools=slist("required_tools"),
        optional_tools=slist("optional_tools"),
        permissions=slist("permissions"),
        external_transmission=bool(data.get("external_transmission", False)),
        license=str(data.get("license", "")),
        source=str(data.get("source", "")),
        attribution=str(data.get("attribution", "")),
        validation=dict(val_map) if isinstance(val_map, Mapping) else {},
        enabled=bool(data.get("enabled", True)),
        extra={k: v for k, v in data.items() if k not in known},
    )


def validate_skill_manifest(manifest: SkillManifest) -> List[str]:
    """Validate all required fields on a SkillManifest."""
    errors: List[str] = []
    if manifest.schema_version < 1:
        errors.append("schema_version must be >= 1")
    if not _SKILL_ID_RE.fullmatch(manifest.id):
        errors.append("id must match ^[a-z0-9][a-z0-9._-]{1,63}$")
    if not manifest.name.strip():
        errors.append("name is required")
    if not _SEMVER_RE.fullmatch(manifest.version):
        errors.append("version must be valid semver (e.g. 1.0.0)")
    if not manifest.description.strip():
        errors.append("description is required")
    if not manifest.activation_triggers:
        errors.append("activation_triggers must list at least one trigger")
    if not manifest.inputs:
        errors.append("inputs must list at least one input")
    if not manifest.outputs:
        errors.append("outputs must list at least one output")
    if not manifest.license.strip():
        errors.append("license is required")
    if not manifest.source.strip():
        errors.append("source is required")
    return errors


class SkillRegistry:
    """Composable registry supporting enable/disable and dependency resolution."""

    def __init__(self, manifests: Iterable[SkillManifest] = ()) -> None:
        self._skills: Dict[str, SkillManifest] = {}
        for m in manifests:
            self.register(m)

    def register(self, manifest: SkillManifest) -> None:
        errs = validate_skill_manifest(manifest)
        if errs:
            raise ValueError(f"Invalid skill manifest '{manifest.id}': {'; '.join(errs)}")
        self._skills[manifest.id] = manifest

    def get(self, skill_id: str) -> Optional[SkillManifest]:
        return self._skills.get(skill_id)

    def set_enabled(self, skill_id: str, enabled: bool) -> None:
        if skill_id not in self._skills:
            raise KeyError(skill_id)
        self._skills[skill_id].enabled = bool(enabled)

    def list_all(self, *, enabled_only: bool = False) -> List[SkillManifest]:
        items = list(self._skills.values())
        return [m for m in items if not enabled_only or m.enabled]

    def resolve_execution_order(self, skill_ids: Sequence[str]) -> List[SkillManifest]:
        """Topologically sort requested enabled skills + dependencies; detect missing or cycles."""
        ordered: List[SkillManifest] = []
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(sid: str) -> None:
            if sid in visited:
                return
            if sid in visiting:
                raise ValueError(f"Cyclic skill dependency involving '{sid}'.")
            m = self._skills.get(sid)
            if m is None:
                raise KeyError(f"Unknown skill dependency '{sid}'.")
            if not m.enabled:
                raise ValueError(f"Required skill '{sid}' is disabled.")
            visiting.add(sid)
            for dep in m.dependencies:
                visit(dep)
            visiting.remove(sid)
            visited.add(sid)
            ordered.append(m)

        for sid in skill_ids:
            visit(sid)
        return ordered
