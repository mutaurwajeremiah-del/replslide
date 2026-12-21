"""Versioned SkillManifest contract and registry for ReplSlide AI Studio."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

SKILL_MANIFEST_SCHEMA_VERSION = 1
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_SKILL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
_SETTING_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")

#: Pipeline stages, in the order skills run: user intent -> skill selection -> research ->
#: content and narrative planning -> pedagogy / design decisions -> artifact specification ->
#: deterministic build -> validation (including rendered-slide inspection).
SKILL_STAGES = ("research", "planning", "pedagogy", "design", "specification", "build", "validation")
SETTING_TYPES = ("int", "float", "bool", "choice", "text")


@dataclass
class SkillSetting:
    """One user-adjustable value a skill reads (shown in Skill Studio)."""

    key: str
    label: str
    type: str = "int"
    default: Any = None
    choices: List[str] = field(default_factory=list)
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    help: str = ""

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"key": self.key, "label": self.label, "type": self.type, "default": self.default}
        if self.choices:
            out["choices"] = list(self.choices)
        if self.minimum is not None:
            out["min"] = self.minimum
        if self.maximum is not None:
            out["max"] = self.maximum
        if self.help:
            out["help"] = self.help
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "SkillSetting":
        def num(k: str) -> Optional[float]:
            v = raw.get(k)
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

        ch = raw.get("choices")
        return cls(
            key=str(raw.get("key", "")),
            label=str(raw.get("label", "")),
            type=str(raw.get("type", "int")),
            default=raw.get("default"),
            choices=[str(c) for c in ch] if isinstance(ch, Sequence) and not isinstance(ch, (str, bytes)) else [],
            minimum=num("min"),
            maximum=num("max"),
            help=str(raw.get("help", "")),
        )

    def coerce(self, value: Any) -> Any:
        """``value`` as this setting's type, clamped to its range; the default when unusable."""
        try:
            if self.type == "bool":
                if isinstance(value, str):
                    return value.strip().lower() in ("1", "true", "yes", "on")
                return bool(value)
            if self.type in ("int", "float"):
                if isinstance(value, bool):
                    raise ValueError
                v: float = float(value)
                if self.minimum is not None:
                    v = max(self.minimum, v)
                if self.maximum is not None:
                    v = min(self.maximum, v)
                return int(round(v)) if self.type == "int" else v
            if self.type == "choice":
                return str(value) if str(value) in self.choices else self.default
            return str(value)
        except (TypeError, ValueError):
            return self.default


def validate_skill_setting(s: SkillSetting) -> List[str]:
    errs: List[str] = []
    if not _SETTING_KEY_RE.fullmatch(s.key):
        errs.append(f"setting key '{s.key}' must be lower_snake_case")
    if not s.label.strip():
        errs.append(f"setting '{s.key}' needs a label")
    if s.type not in SETTING_TYPES:
        errs.append(f"setting '{s.key}' has unknown type '{s.type}'")
    elif s.type == "choice" and (not s.choices or s.default not in s.choices):
        errs.append(f"choice setting '{s.key}' needs choices that include its default")
    elif s.type in ("int", "float") and (isinstance(s.default, bool) or not isinstance(s.default, (int, float))):
        errs.append(f"setting '{s.key}' needs a numeric default")
    elif s.type == "bool" and not isinstance(s.default, bool):
        errs.append(f"setting '{s.key}' needs a true/false default")
    if s.minimum is not None and s.maximum is not None and s.minimum > s.maximum:
        errs.append(f"setting '{s.key}' has min above max")
    return errs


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
    #: one of SKILL_STAGES (where the skill sits in the pipeline)
    stage: str = "planning"
    #: whole words in the teacher's request that also activate the skill
    activation_keywords: List[str] = field(default_factory=list)
    #: names of the offline validators this skill runs (application/ai_studio/skill_validators.py)
    validators: List[str] = field(default_factory=list)
    settings: List[SkillSetting] = field(default_factory=list)
    #: external material studied: [{"url", "commit", "license", "license_verified", "use"}]
    provenance: List[Dict[str, Any]] = field(default_factory=list)
    #: plain-language explanation shown when external_transmission is True
    transmission_note: str = ""
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def setting_defaults(self) -> Dict[str, Any]:
        return {s.key: s.default for s in self.settings}

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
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
            "stage": self.stage,
            "activation_keywords": list(self.activation_keywords),
            "validators": list(self.validators),
            "settings": [x.to_dict() for x in self.settings],
            "provenance": [dict(x) for x in self.provenance],
        }
        if self.transmission_note:
            out["transmission_note"] = self.transmission_note
        return out


ALLOWED_MANIFEST_KEYS: frozenset[str] = frozenset(
    {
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
        "stage",
        "activation_keywords",
        "validators",
        "settings",
        "provenance",
        "transmission_note",
    }
)
ALLOWED_SETTING_KEYS: frozenset[str] = frozenset(
    {"key", "label", "type", "default", "choices", "min", "max", "help"}
)
ALLOWED_PROVENANCE_KEYS: frozenset[str] = frozenset(
    {"url", "commit", "license", "license_verified", "use", "copied", "verified_how"}
)


def _require_str(data: Mapping[str, Any], key: str, default: str = "") -> str:
    if key not in data:
        return default
    val = data[key]
    if not isinstance(val, str):
        raise ValueError(f"Field '{key}' must be a string.")
    return val


def _require_bool(data: Mapping[str, Any], key: str, default: bool = False) -> bool:
    if key not in data:
        return default
    val = data[key]
    if not isinstance(val, bool):
        raise ValueError(f"Field '{key}' must be a boolean.")
    return val


def _require_int(data: Mapping[str, Any], key: str, default: int) -> int:
    if key not in data:
        return default
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"Field '{key}' must be an integer.")
    return val


def _require_str_list(data: Mapping[str, Any], key: str) -> List[str]:
    if key not in data:
        return []
    val = data[key]
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise ValueError(f"Field '{key}' must be a list of strings.")
    return list(val)


def parse_skill_manifest(raw: Mapping[str, Any] | str) -> SkillManifest:
    """Strictly parse a skill manifest from a dict or JSON string.

    Unknown keys and wrong field types raise ``ValueError`` (R2-8b).
    """
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except RecursionError as exc:  # absurdly nested JSON is bad input, like any other
        raise ValueError("The skill manifest is nested too deeply to read.") from exc
    if not isinstance(parsed, Mapping):
        raise ValueError("Skill manifest root must be a JSON object.")
    data = dict(parsed)
    unknown = sorted(set(data.keys()) - ALLOWED_MANIFEST_KEYS)
    if unknown:
        raise ValueError(f"Unknown skill manifest key(s): {', '.join(unknown)}")

    val_map = data.get("validation")
    if val_map is None:
        validation: Dict[str, Any] = {}
    elif isinstance(val_map, Mapping):
        validation = dict(val_map)
    else:
        raise ValueError("Field 'validation' must be an object.")

    raw_settings = data.get("settings")
    settings: List[SkillSetting] = []
    if raw_settings is not None:
        if not isinstance(raw_settings, list):
            raise ValueError("Field 'settings' must be a list.")
        for i, item in enumerate(raw_settings, start=1):
            if not isinstance(item, Mapping):
                raise ValueError(f"Setting entry {i} must be an object.")
            bad_s = sorted(set(item.keys()) - ALLOWED_SETTING_KEYS)
            if bad_s:
                raise ValueError(f"Unknown skill setting key(s) in entry {i}: {', '.join(bad_s)}")
            _require_str(item, "key")
            _require_str(item, "label")
            _require_str(item, "type", "int")
            if "help" in item:
                _require_str(item, "help")
            if "choices" in item:
                _require_str_list(item, "choices")
            for num_k in ("min", "max"):
                if num_k in item and (isinstance(item[num_k], bool) or not isinstance(item[num_k], (int, float))):
                    raise ValueError(f"Setting entry {i} field '{num_k}' must be a number.")
            settings.append(SkillSetting.from_dict(item))

    raw_prov = data.get("provenance")
    provenance: List[Dict[str, Any]] = []
    if raw_prov is not None:
        if not isinstance(raw_prov, list):
            raise ValueError("Field 'provenance' must be a list.")
        for i, item in enumerate(raw_prov, start=1):
            if not isinstance(item, Mapping):
                raise ValueError(f"Provenance entry {i} must be an object.")
            bad_p = sorted(set(item.keys()) - ALLOWED_PROVENANCE_KEYS)
            if bad_p:
                raise ValueError(f"Unknown provenance key(s) in entry {i}: {', '.join(bad_p)}")
            for sk in ("url", "commit", "license", "use", "verified_how"):
                if sk in item and not isinstance(item[sk], str):
                    raise ValueError(f"Provenance entry {i} field '{sk}' must be a string.")
            for bk in ("license_verified", "copied"):
                if bk in item and not isinstance(item[bk], bool):
                    raise ValueError(f"Provenance entry {i} field '{bk}' must be a boolean.")
            provenance.append(dict(item))

    return SkillManifest(
        schema_version=_require_int(data, "schema_version", SKILL_MANIFEST_SCHEMA_VERSION),
        id=_require_str(data, "id"),
        name=_require_str(data, "name"),
        version=_require_str(data, "version"),
        description=_require_str(data, "description"),
        activation_triggers=_require_str_list(data, "activation_triggers"),
        inputs=_require_str_list(data, "inputs"),
        outputs=_require_str_list(data, "outputs"),
        dependencies=_require_str_list(data, "dependencies"),
        required_tools=_require_str_list(data, "required_tools"),
        optional_tools=_require_str_list(data, "optional_tools"),
        permissions=_require_str_list(data, "permissions"),
        external_transmission=_require_bool(data, "external_transmission", False),
        license=_require_str(data, "license"),
        source=_require_str(data, "source"),
        attribution=_require_str(data, "attribution"),
        validation=validation,
        enabled=_require_bool(data, "enabled", True),
        stage=_require_str(data, "stage", "planning"),
        activation_keywords=_require_str_list(data, "activation_keywords"),
        validators=_require_str_list(data, "validators"),
        settings=settings,
        provenance=provenance,
        transmission_note=_require_str(data, "transmission_note"),
        extra={},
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
    if manifest.stage not in SKILL_STAGES:
        errors.append(f"stage must be one of {', '.join(SKILL_STAGES)}")
    if manifest.id in manifest.dependencies:
        errors.append("a skill cannot depend on itself")
    seen: set[str] = set()
    for st in manifest.settings:
        errors.extend(validate_skill_setting(st))
        if st.key in seen:
            errors.append(f"setting key '{st.key}' is repeated")
        seen.add(st.key)
    for i, pv in enumerate(manifest.provenance, start=1):
        if not str(pv.get("url", "")).startswith("https://") or not str(pv.get("license", "")).strip():
            errors.append(f"provenance entry {i} needs an https url and a license")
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
