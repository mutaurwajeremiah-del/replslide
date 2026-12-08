from __future__ import annotations

# NOTE: If non-Mapping values are passed for nested objects in from_dict, they are preserved in extra or left for schema validation; ReferenceRef.link is serialized when True or present in input.
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional
import uuid

from contracts.ports import Clock

# v2 (P1-1): adds the top-level ``cues`` array (Lecture Cue Engine).
SCHEMA_VERSION: int = 2


def _split_known(raw: Mapping[str, Any], known: set[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Separate known keys from unknown extras without coercing types."""
    k_dict: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    for k, v in raw.items():
        if k in known:
            k_dict[k] = v
        else:
            extra[k] = v
    return k_dict, extra


@dataclass
class PresentationRef:
    """Reference to an attached PowerPoint presentation."""

    mode: str = "link"  # "link" | "copy"
    path: str = ""      # absolute when link, project-relative when copy
    sha256: str = ""
    size_bytes: int = 0
    last_modified_utc: str = ""
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict, preserving extra keys while known keys win."""
        out = dict(self.extra)
        out.update(
            {
                "mode": self.mode,
                "path": self.path,
                "sha256": self.sha256,
                "size_bytes": self.size_bytes,
                "last_modified_utc": self.last_modified_utc,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> PresentationRef:
        """Create PresentationRef from mapping, storing unknown keys in extra."""
        known = {"mode", "path", "sha256", "size_bytes", "last_modified_utc"}
        k_dict, extra = _split_known(raw, known)
        return cls(
            mode=k_dict.get("mode", "link"),
            path=k_dict.get("path", ""),
            sha256=k_dict.get("sha256", ""),
            size_bytes=k_dict.get("size_bytes", 0),
            last_modified_utc=k_dict.get("last_modified_utc", ""),
            extra=extra,
        )


@dataclass
class ReferenceRef:
    """Reference to an external or copied reference code file."""

    path: str = ""
    language: str = ""
    sha256: str = ""
    read_only: bool = True
    link: bool = False
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict, preserving extra keys while known keys win."""
        out = dict(self.extra)
        out.update(
            {
                "path": self.path,
                "language": self.language,
                "sha256": self.sha256,
                "read_only": self.read_only,
                "link": self.link,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ReferenceRef:
        """Create ReferenceRef from mapping, storing unknown keys in extra."""
        known = {"path", "language", "sha256", "read_only", "link"}
        k_dict, extra = _split_known(raw, known)
        return cls(
            path=k_dict.get("path", ""),
            language=k_dict.get("language", ""),
            sha256=k_dict.get("sha256", ""),
            read_only=k_dict.get("read_only", True),
            link=k_dict.get("link", False),
            extra=extra,
        )


@dataclass
class FilesState:
    """Open and active file state in the workbench."""

    open: list[str] = field(default_factory=list)
    active: Optional[str] = None
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict, preserving extra keys while known keys win."""
        out = dict(self.extra)
        out.update(
            {
                "open": list(self.open) if isinstance(self.open, list) else self.open,
                "active": self.active,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> FilesState:
        """Create FilesState from mapping, storing unknown keys in extra."""
        known = {"open", "active"}
        k_dict, extra = _split_known(raw, known)
        raw_open = k_dict.get("open", [])
        open_val = list(raw_open) if isinstance(raw_open, list) else raw_open
        return cls(
            open=open_val,
            active=k_dict.get("active", None),
            extra=extra,
        )


@dataclass
class BottomPanelState:
    """Layout state for the bottom panel (terminal/output)."""

    open: bool = True
    height: int = 240
    tab: str = "terminal"
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict, preserving extra keys while known keys win."""
        out = dict(self.extra)
        out.update(
            {
                "open": self.open,
                "height": self.height,
                "tab": self.tab,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> BottomPanelState:
        """Create BottomPanelState from mapping, storing unknown keys in extra."""
        known = {"open", "height", "tab"}
        k_dict, extra = _split_known(raw, known)
        return cls(
            open=k_dict.get("open", True),
            height=k_dict.get("height", 240),
            tab=k_dict.get("tab", "terminal"),
            extra=extra,
        )


@dataclass
class UiState:
    """Saved workspace layout and active mode state."""

    left_mode: str = "code"  # code | notes | board | image
    split_ratio: float = 0.5
    bottom_panel: BottomPanelState = field(default_factory=BottomPanelState)
    last_slide: Optional[int] = None
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict, preserving extra keys while known keys win."""
        out = dict(self.extra)
        bp = (
            self.bottom_panel.to_dict()
            if isinstance(self.bottom_panel, BottomPanelState)
            else self.bottom_panel
        )
        out.update(
            {
                "left_mode": self.left_mode,
                "split_ratio": self.split_ratio,
                "bottom_panel": bp,
                "last_slide": self.last_slide,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> UiState:
        """Create UiState from mapping, storing unknown keys in extra."""
        known = {"left_mode", "split_ratio", "bottom_panel", "last_slide"}
        k_dict, extra = _split_known(raw, known)
        raw_bp = k_dict.get("bottom_panel")
        if raw_bp is None:
            bp = BottomPanelState()
        elif isinstance(raw_bp, Mapping):
            bp = BottomPanelState.from_dict(raw_bp)
        else:
            bp = raw_bp  # Leave wrong type as-is if inspected directly
        return cls(
            left_mode=k_dict.get("left_mode", "code"),
            split_ratio=k_dict.get("split_ratio", 0.5),
            bottom_panel=bp,
            last_slide=k_dict.get("last_slide", None),
            extra=extra,
        )


@dataclass
class RunConfig:
    """Execution parameters for user code."""

    timeout_s: float = 30.0
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict, preserving extra keys while known keys win."""
        out = dict(self.extra)
        out.update(
            {
                "timeout_s": self.timeout_s,
                "args": list(self.args) if isinstance(self.args, list) else self.args,
                "env": dict(self.env) if isinstance(self.env, Mapping) else self.env,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> RunConfig:
        """Create RunConfig from mapping, storing unknown keys in extra."""
        known = {"timeout_s", "args", "env"}
        k_dict, extra = _split_known(raw, known)
        raw_args = k_dict.get("args", [])
        raw_env = k_dict.get("env", {})
        return cls(
            timeout_s=k_dict.get("timeout_s", 30.0),
            args=list(raw_args) if isinstance(raw_args, list) else raw_args,
            env=dict(raw_env) if isinstance(raw_env, Mapping) else raw_env,
            extra=extra,
        )


@dataclass
class Toolchain:
    """Configured compiler and interpreter paths."""

    c_compiler: Optional[str] = None
    python: Optional[str] = None
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict, preserving extra keys while known keys win."""
        out = dict(self.extra)
        out.update(
            {
                "c_compiler": self.c_compiler,
                "python": self.python,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Toolchain:
        """Create Toolchain from mapping, storing unknown keys in extra."""
        known = {"c_compiler", "python"}
        k_dict, extra = _split_known(raw, known)
        return cls(
            c_compiler=k_dict.get("c_compiler", None),
            python=k_dict.get("python", None),
            extra=extra,
        )


@dataclass
class Manifest:
    """Root project manifest model with lossless unknown-key preservation."""

    schema_version: int
    project_id: str
    name: str
    created_utc: str
    last_opened_utc: str
    workspace_type: str = "code_and_presentation"
    language: str = "c"
    presentation: Optional[PresentationRef] = None
    references: list[ReferenceRef] = field(default_factory=list)
    files: FilesState = field(default_factory=FilesState)
    toolchain: Toolchain = field(default_factory=Toolchain)
    ui: UiState = field(default_factory=UiState)
    run: RunConfig = field(default_factory=RunConfig)
    settings: dict[str, Any] = field(default_factory=dict)
    # Raw cue dicts (schema v2); domain/cues.py parses them leniently.
    cues: list[Any] = field(default_factory=list)
    extra: dict = field(default_factory=dict, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize manifest to a dictionary; known keys overwrite extra keys."""
        out = dict(self.extra)
        pres = (
            self.presentation.to_dict()
            if isinstance(self.presentation, PresentationRef)
            else self.presentation
        )
        if isinstance(self.references, list):
            refs = [
                r.to_dict() if isinstance(r, ReferenceRef) else r
                for r in self.references
            ]
        else:
            refs = self.references
        files_d = self.files.to_dict() if isinstance(self.files, FilesState) else self.files
        tc_d = self.toolchain.to_dict() if isinstance(self.toolchain, Toolchain) else self.toolchain
        ui_d = self.ui.to_dict() if isinstance(self.ui, UiState) else self.ui
        run_d = self.run.to_dict() if isinstance(self.run, RunConfig) else self.run
        settings_d = dict(self.settings) if isinstance(self.settings, Mapping) else self.settings

        out.update(
            {
                "schema_version": self.schema_version,
                "project_id": self.project_id,
                "name": self.name,
                "created_utc": self.created_utc,
                "last_opened_utc": self.last_opened_utc,
                "workspace_type": self.workspace_type,
                "language": self.language,
                "presentation": pres,
                "references": refs,
                "files": files_d,
                "toolchain": tc_d,
                "ui": ui_d,
                "run": run_d,
                "settings": settings_d,
                "cues": list(self.cues) if isinstance(self.cues, list) else self.cues,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Manifest:
        """Leniently construct a Manifest from a mapping without silent type coercion."""
        known = {
            "schema_version",
            "project_id",
            "name",
            "created_utc",
            "last_opened_utc",
            "workspace_type",
            "language",
            "presentation",
            "references",
            "files",
            "toolchain",
            "ui",
            "run",
            "settings",
            "cues",
        }
        k_dict, extra = _split_known(raw, known)

        raw_pres = k_dict.get("presentation", None)
        if raw_pres is None:
            pres = None
        elif isinstance(raw_pres, Mapping):
            pres = PresentationRef.from_dict(raw_pres)
        else:
            pres = raw_pres

        raw_refs = k_dict.get("references")
        if raw_refs is None:
            refs: Any = []
        elif isinstance(raw_refs, list):
            refs = [
                ReferenceRef.from_dict(r) if isinstance(r, Mapping) else r
                for r in raw_refs
            ]
        else:
            refs = raw_refs

        raw_files = k_dict.get("files")
        if raw_files is None:
            files: Any = FilesState()
        elif isinstance(raw_files, Mapping):
            files = FilesState.from_dict(raw_files)
        else:
            files = raw_files

        raw_tc = k_dict.get("toolchain")
        if raw_tc is None:
            tc: Any = Toolchain()
        elif isinstance(raw_tc, Mapping):
            tc = Toolchain.from_dict(raw_tc)
        else:
            tc = raw_tc

        raw_ui = k_dict.get("ui")
        if raw_ui is None:
            ui: Any = UiState()
        elif isinstance(raw_ui, Mapping):
            ui = UiState.from_dict(raw_ui)
        else:
            ui = raw_ui

        raw_run = k_dict.get("run")
        if raw_run is None:
            run: Any = RunConfig()
        elif isinstance(raw_run, Mapping):
            run = RunConfig.from_dict(raw_run)
        else:
            run = raw_run

        raw_settings = k_dict.get("settings")
        if raw_settings is None:
            settings: Any = {}
        elif isinstance(raw_settings, Mapping):
            settings = dict(raw_settings)
        else:
            settings = raw_settings

        raw_cues = k_dict.get("cues")
        cues: Any = [] if raw_cues is None else (list(raw_cues) if isinstance(raw_cues, list) else raw_cues)

        return cls(
            schema_version=k_dict.get("schema_version", SCHEMA_VERSION),
            project_id=k_dict.get("project_id", ""),
            name=k_dict.get("name", ""),
            created_utc=k_dict.get("created_utc", ""),
            last_opened_utc=k_dict.get("last_opened_utc", ""),
            workspace_type=k_dict.get("workspace_type", "code_and_presentation"),
            language=k_dict.get("language", "c"),
            presentation=pres,
            references=refs,
            files=files,
            toolchain=tc,
            ui=ui,
            run=run,
            settings=settings,
            cues=cues,
            extra=extra,
        )


def new_manifest(
    name: str,
    *,
    language: str,
    workspace_type: str,
    clock: Clock,
    uuid_factory: Optional[Callable[[], str]] = None,
) -> Manifest:
    """Create a fresh Manifest initialized with a new UUID and current UTC timestamps."""
    factory = uuid_factory or (lambda: str(uuid.uuid4()))
    now_str = clock.utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
    return Manifest(
        schema_version=SCHEMA_VERSION,
        project_id=factory(),
        name=name,
        created_utc=now_str,
        last_opened_utc=now_str,
        workspace_type=workspace_type,
        language=language,
    )
