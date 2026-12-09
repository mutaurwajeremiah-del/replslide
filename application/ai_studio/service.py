"""End-to-end orchestration service for ReplSlide AI Studio (Qt-free)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

from application.ai_studio.builders import (
    build_code_artifacts,
    build_deck_spec,
    build_diagram_spec,
    render_lesson_markdown,
    write_code_artifacts,
)
from application.ai_studio.consent import (
    ConsentGate,
    ConsentToken,
    TransmissionManifest,
    build_transmission_manifest,
)
from application.ai_studio.pedagogy_engine import build_lesson_plan, lint_pedagogy
from application.ai_studio.router import plan_from_request
from core.atomicio import atomic_write_text
from domain.ai_studio.deck_spec import DeckSpec, validate_deck_spec
from domain.ai_studio.models import (
    ArtifactProvenance,
    ClaimRecord,
    IssueSeverity,
    ResearchSource,
    StudioProjectState,
    StudioRequest,
    ValidationIssue,
    ValidationReport,
    VideoReference,
    WorkspaceStage,
)
from domain.ai_studio.skill_manifest import SkillManifest, SkillRegistry
from infrastructure.ai_studio.provider_http import AIProviderAdapter, build_provider_adapter
from infrastructure.ai_studio.secrets_store import MemorySecretStore, SecretStore
from infrastructure.ai_studio.storage import AIStudioStorage
from infrastructure.powerpoint.pptx_builder import build_pptx_from_deck_spec
from infrastructure.powerpoint.pptx_qa import PptxQaReport, inspect_pptx


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_skill_manifests() -> List[SkillManifest]:
    """Built-in baseline manifest descriptors matching Spec §9.3 future skill families."""
    families = [
        ("replslide.presentation-design", "Presentation Design", ["presentation", "interactive_lesson"]),
        ("replslide.pptx-builder", "Native PPTX Builder", ["presentation", "complete_teaching_bundle"]),
        ("replslide.pptx-qa", "PPTX Visual & Structural QA", ["presentation", "revise_existing_artifact"]),
        ("replslide.master-teacher", "Master Teacher", ["lesson_plan", "interactive_lesson", "complete_teaching_bundle"]),
        ("replslide.assessment-designer", "Assessment & Poll Designer", ["assessment", "poll"]),
    ]
    return [
        SkillManifest(
            id=sid,
            name=name,
            version="1.0.0",
            description=f"Contract placeholder for future {name} modular skill.",
            activation_triggers=triggers,
            inputs=["StudioRequest"],
            outputs=["ArtifactSpec"],
            license="MIT",
            source="replslide/docs/ai-studio/MASTER_SPEC.md",
            attribution="ReplSlide AI Studio",
        )
        for sid, name, triggers in families
    ]


class AIStudioService:
    """Coordinates Create -> Plan -> Research -> Build -> Preview -> Validate -> Package."""

    def __init__(
        self,
        *,
        secrets: Optional[SecretStore] = None,
        now_fn: Callable[[], str] = _utc_now,
    ) -> None:
        self._secrets: SecretStore = secrets or MemorySecretStore()
        self._now = now_fn
        self._consent_gate = ConsentGate()
        self.skills = SkillRegistry(default_skill_manifests())
        self.state = StudioProjectState()
        self._project_root: Optional[Path] = None
        self._storage: Optional[AIStudioStorage] = None
        self._last_qa: Optional[PptxQaReport] = None

    @property
    def last_pptx_qa(self) -> Optional[PptxQaReport]:
        return self._last_qa

    def bind_project(self, project_root: Optional[Path]) -> None:
        self._project_root = Path(project_root) if project_root is not None else None
        self._storage = AIStudioStorage(self._project_root) if self._project_root is not None else None
        if self._storage is not None:
            loaded = self._storage.load_state()
            if loaded is not None:
                self.state = loaded
                return
        self.state = StudioProjectState()

    def _persist(self) -> None:
        if self._storage is not None:
            self._storage.save_state(self.state)

    def get_provider(self, request: StudioRequest) -> AIProviderAdapter:
        return build_provider_adapter(
            request.settings.provider_id,
            secrets=self._secrets,
            model_id=request.settings.model_id,
            endpoint=request.settings.endpoint,
        )

    def prepare_transmission_manifest(self, request: StudioRequest) -> TransmissionManifest:
        provider = self.get_provider(request)
        return build_transmission_manifest(
            request,
            provider_id=provider.provider_id,
            destination_host=provider.destination_host,
        )

    def create_plan(self, request: StudioRequest) -> StudioProjectState:
        plan = plan_from_request(request, auto_route=True)
        self.state.request = request
        self.state.plan = plan
        self.state.stage = WorkspaceStage.PLAN
        self._persist()
        return self.state

    def gather_research(
        self,
        request: StudioRequest,
        *,
        consent_token: Optional[ConsentToken] = None,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> StudioProjectState:
        if cancelled():
            return self.state
        if self.state.plan is None:
            self.create_plan(request)
        plan = self.state.plan
        assert plan is not None

        topic = plan.title
        # Offline verified pedagogy & reference sources
        sources = [
            ResearchSource(
                id="R10",
                title="Peer Instruction: Ten years of experience and results",
                author_or_institution="Crouch & Mazur (Harvard Univ.)",
                url="https://doi.org/10.1119/1.1374249",
                year_or_date="2001",
                source_type="peer_reviewed_paper",
                license_note="Metadata & principles only",
                verified=True,
                summary="30%-70% poll branching heuristic and mandatory post-poll debrief.",
            ),
            ResearchSource(
                id="R28",
                title="A time for telling",
                author_or_institution="Schwartz & Bransford",
                url="https://doi.org/10.1207/s1532690xci1604_4",
                year_or_date="1998",
                source_type="peer_reviewed_paper",
                license_note="Metadata & principles only",
                verified=True,
                summary="Contrasting cases create differentiated schemas before formal explanation.",
            ),
        ]
        videos: List[VideoReference] = []
        if "video_reference" in plan.selected_modules or "eigen" in topic.lower() or "linear" in topic.lower():
            videos.append(
                VideoReference(
                    id="V8",
                    title="Linear transformations and matrices (Essence of linear algebra)",
                    creator="Grant Sanderson / 3Blue1Brown",
                    url="https://www.youtube.com/watch?v=kYB8IZa5AuE",
                    start_time="00:45",
                    end_time="02:15",
                    published_date="2016-08-07",
                    description="Static reference grid and basis vector tracking.",
                    is_external_link=True,
                    requires_internet=True,
                    license_note="Standard YouTube License (link only, not redistributed)",
                    pedagogical_focus="Observe which directions stay on their span.",
                )
            )
        claims = [
            ClaimRecord(
                claim=f"Lesson for {topic} sequences contrasting cases before formalization and enforces prediction before execution.",
                source_ids=["R10", "R28"],
                status="grounded",
            )
        ]

        provider = self.get_provider(request)
        if provider.requires_network:
            manifest = self.prepare_transmission_manifest(request)
            self._consent_gate.authorize(
                manifest,
                allow_external_transmission=request.settings.allow_external_transmission,
                token=consent_token,
            )
            provider.generate_structured(
                system_prompt="Return JSON research notes for technical teaching.",
                user_prompt=request.prompt,
                consent_token=consent_token,
                cancelled=cancelled,
            )

        self.state.sources = sources
        self.state.video_references = videos
        self.state.claims = claims
        self.state.stage = WorkspaceStage.RESEARCH
        self._persist()
        return self.state

    def build_artifacts(
        self,
        output_dir: Optional[Path] = None,
        *,
        consent_token: Optional[ConsentToken] = None,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> StudioProjectState:
        if cancelled():
            return self.state
        if self.state.request is None:
            raise ValueError("Create a request and plan before building artifacts.")
        request = self.state.request
        if self.state.plan is None:
            self.create_plan(request)
        plan = self.state.plan
        assert plan is not None

        provider = self.get_provider(request)
        if provider.requires_network:
            manifest = self.prepare_transmission_manifest(request)
            self._consent_gate.authorize(
                manifest,
                allow_external_transmission=request.settings.allow_external_transmission,
                token=consent_token,
            )

        out_root = Path(output_dir) if output_dir is not None else (self._project_root or Path.cwd())
        mods = set(plan.selected_modules)
        lesson = build_lesson_plan(plan.title, request.settings, plan.objectives)
        code_arts = build_code_artifacts(plan.title) if "code" in mods else []
        diagram = build_diagram_spec(plan.title) if ("diagram" in mods or "deck" in mods) else None

        self.state.lesson_plan = lesson
        self.state.code_artifacts = code_arts
        self.state.diagrams = [diagram] if diagram else []

        built: Dict[str, str] = {}
        prov: List[ArtifactProvenance] = []
        now = self._now()

        if "notes" in mods or "assessment" in mods or "lesson_plan" in mods or "pedagogy" in mods:
            notes_md = render_lesson_markdown(lesson, self.state.sources)
            notes_path = out_root / "notes" / "ai_studio_lesson.md"
            notes_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(notes_path, notes_md)
            built["lesson_notes"] = str(notes_path)
            prov.append(
                ArtifactProvenance(
                    artifact_id="lesson_notes",
                    artifact_kind="markdown",
                    request_summary=request.prompt[:120],
                    output_path=str(notes_path),
                    provider_id=provider.provider_id,
                    model_id=request.settings.model_id or "local_offline",
                    source_ids=[s.id for s in self.state.sources],
                    created_utc=now,
                )
            )

        if code_arts:
            written_code = write_code_artifacts(out_root, code_arts)
            for k, p in written_code.items():
                built[k] = str(p)
            prov.append(
                ArtifactProvenance(
                    artifact_id="code_artifacts",
                    artifact_kind="source_code",
                    request_summary=request.prompt[:120],
                    output_path=str(written_code.get("code_py", "")),
                    provider_id=provider.provider_id,
                    created_utc=now,
                )
            )

        if "poll" in mods and lesson.polls:
            poll_path = out_root / "polls" / "conceptest_poll.json"
            poll_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(poll_path, json.dumps([p.to_dict() for p in lesson.polls], indent=2, ensure_ascii=False))
            built["poll_spec"] = str(poll_path)

        if "deck" in mods and diagram is not None:
            deck_spec = build_deck_spec(
                lesson,
                code_arts,
                diagram,
                self.state.sources,
                self.state.video_references,
                request.settings,
            )
            self.state.deck_spec_dict = deck_spec.to_dict()
            pptx_path = out_root / "presentation" / "ai_studio_deck.pptx"
            res = build_pptx_from_deck_spec(deck_spec, pptx_path)
            built["pptx"] = str(res.pptx_path)
            built["deckspec"] = str(res.deckspec_path)
            prov.append(
                ArtifactProvenance(
                    artifact_id="deck_pptx",
                    artifact_kind="pptx",
                    request_summary=request.prompt[:120],
                    spec_path=str(res.deckspec_path),
                    output_path=str(res.pptx_path),
                    provider_id=provider.provider_id,
                    source_ids=[s.id for s in self.state.sources],
                    created_utc=now,
                )
            )

        self.state.built_files = built
        self.state.provenance = prov
        self.state.stage = WorkspaceStage.BUILD
        self.validate_all()
        self._persist()
        return self.state

    def revise_deck_slide_title(self, slide_id: str, new_title: str, output_dir: Optional[Path] = None) -> StudioProjectState:
        """Revise an existing DeckSpec slide and regenerate the editable PPTX + revision snapshot."""
        if not self.state.deck_spec_dict:
            raise ValueError("No DeckSpec available to revise.")
        spec = DeckSpec.from_dict(self.state.deck_spec_dict)
        updated = False
        for slide in spec.slides:
            if slide.slide_id == slide_id:
                slide.title = new_title.strip() or slide.title
                updated = True
                break
        if not updated:
            raise KeyError(f"Slide '{slide_id}' not found.")
        self.state.deck_spec_dict = spec.to_dict()
        pptx_str = self.state.built_files.get("pptx")
        dest = Path(pptx_str) if pptx_str else (Path(output_dir or self._project_root or Path.cwd()) / "presentation" / "ai_studio_deck.pptx")
        res = build_pptx_from_deck_spec(spec, dest)
        self.state.built_files["pptx"] = str(res.pptx_path)
        self.state.built_files["deckspec"] = str(res.deckspec_path)
        for p in self.state.provenance:
            if p.artifact_id == "deck_pptx":
                p.revision += 1
                if self._storage is not None:
                    self._storage.save_revision("deck_spec", p.revision, json.dumps(spec.to_dict(), indent=2))
        self.validate_all()
        self._persist()
        return self.state

    def validate_all(self) -> ValidationReport:
        issues: List[ValidationIssue] = []
        if self.state.lesson_plan is not None:
            issues.extend(lint_pedagogy(self.state.lesson_plan))
        spec: Optional[DeckSpec] = None
        if self.state.deck_spec_dict is not None:
            spec = DeckSpec.from_dict(self.state.deck_spec_dict)
            issues.extend(validate_deck_spec(spec))
        pptx_str = self.state.built_files.get("pptx")
        if pptx_str:
            qa = inspect_pptx(Path(pptx_str), spec=spec)
            self._last_qa = qa
            for qi in qa.issues:
                if not any(existing.code == qi.code and existing.artifact_id == qi.artifact_id for existing in issues):
                    issues.append(qi)
        errors = sum(1 for i in issues if i.severity == IssueSeverity.ERROR)
        warnings = sum(1 for i in issues if i.severity == IssueSeverity.WARNING)
        rep = ValidationReport(
            ok=errors == 0,
            summary=f"{errors} error(s), {warnings} warning(s)",
            issues=issues,
            checked_utc=self._now(),
        )
        self.state.validation = rep
        return rep
