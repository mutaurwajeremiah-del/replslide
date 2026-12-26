"""End-to-end orchestration service for ReplSlide AI Studio (Qt-free)."""
from __future__ import annotations

import dataclasses
import functools
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from application.ai_studio.attachments import AttachmentText, prompt_excerpt, read_attachments, sent_passages
from application.ai_studio.drafted import citation_ok, code_artifacts
from application.ai_studio.follow_up import FollowUpMixin
from application.ai_studio.call_log import CallLog
from application.ai_studio.guardrails import review
from application.ai_studio.local_models import LocalModel, is_cloud_model, speed_note
from application.ai_studio.bridge import BRIDGE_MODEL_ID, BRIDGE_PROVIDER_ID, bridge_prompt
from application.ai_studio.capabilities import ADVISOR_SYSTEM_PROMPT, AppCapability, catalogue_prompt, parse_advice, recommend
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
from application.ai_studio.outline import (
    OUTLINE_SYSTEM_PROMPT,
    OutlineDraft,
    apply_outline,
    build_outline_user_prompt,
    parse_outline,
)
from application.ai_studio.reply_repair import describe_found, fix_request, read_pasted
from application.ai_studio.pedagogy_engine import build_lesson_plan, lint_pedagogy
from application.ai_studio.provider_status import ProviderStatusSummary, describe_provider_status
from application.ai_studio.research_library import library_sources, videos_from_prompt
from application.ai_studio.router import _infer_topic_title, _modules_for_intent, classify_intent, plan_from_request
from application.ai_studio import skill_builders as sb
from application.ai_studio.skill_orchestrator import (
    BUILD_PREAMBLE,
    LOCAL_BRIEF_CHARS,
    SkillSelection,
    provider_brief,
    select_skills,
    selection_for,
)
from application.ai_studio.skill_validators import SkillCheckContext, run_validators
from application.ai_studio.skills import SkillLibrary
from contracts.errors import AppError, ValidationError
from core.atomicio import atomic_write_text
from domain.ai_studio.deck_spec import DeckSpec, ImageSpec, SlideSpec, validate_deck_spec
from domain.ai_studio.models import (
    ArtifactProvenance,
    ClaimRecord,
    CodeArtifactSpec,
    IssueSeverity,
    LessonPlanSpec,
    ResearchSource,
    StudioProjectState,
    StudioRequest,
    ValidationIssue,
    ValidationReport,
    VideoReference,
    WorkspaceStage,
)
from infrastructure.ai_studio import media_search, ollama, source_search
from infrastructure.ai_studio.image_gen import generate_image as _generate_image
from infrastructure.ai_studio.image_gen import CLOUDFLARE_ACCOUNT_KEY, CLOUDFLARE_TOKEN_KEY, POLLINATIONS_KEY, image_support
from infrastructure.ai_studio.provider_http import AIProviderAdapter, build_provider_adapter
from infrastructure.ai_studio.secrets_store import MemorySecretStore, SecretStore
from infrastructure.ai_studio.storage import AIStudioStorage
from infrastructure.powerpoint.pptx_builder import build_pptx_from_deck_spec
from infrastructure.powerpoint.pptx_qa import PptxQaReport, inspect_pptx

#: source-search services the Research tab offers: key -> label
SOURCE_SERVICES: Dict[str, str] = {k: v[0] for k, v in source_search.SERVICES.items()}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# A full outline from a large hosted model can take well over the adapters' 30 s default.
PROVIDER_TIMEOUT_S = 120.0

STORY_SKILL = "replslide.presentation-storytelling"
QA_SKILL = "replslide.pptx-visual-qa"

#: Credential Manager entry for each provider that needs a key.
API_KEY_NAMES: Dict[str, str] = {"openai_compatible": "openai_api_key", "anthropic": "anthropic_api_key", "gemini": "gemini_api_key"}
# picture-service secrets the teacher can save from the Research tab (never written to project files)
PICTURE_SECRET_NAMES = (CLOUDFLARE_ACCOUNT_KEY, CLOUDFLARE_TOKEN_KEY, POLLINATIONS_KEY)
_NO_CHOICE = ("", "none", "same_as_text")

TEST_SYSTEM_PROMPT = 'Reply with ONE JSON object and nothing else: {"ok": true, "model": "<your model name>"}'
TEST_USER_PROMPT = "Connection test from the ReplSlide teaching app. No lesson content is included."

#: why nothing can be built from a pasted chatbot reply, by what ``read_pasted`` found
NOT_BUILT: Dict[str, str] = {
    "no_json": "The pasted reply has no JSON object in it. Paste the chatbot's whole answer (it should start with '{').",
    "unreadable": (
        "ReplSlide couldn't read the JSON in the pasted reply; part of it may be missing or changed. Copy the "
        "chatbot's whole answer again, or ask it to put the JSON in a code block and copy that block."
    ),
    "no_sections": (
        "The pasted answer has no objectives, slides, misconceptions or polls, so nothing was built. "
        "Ask the chatbot to send the lesson again."
    ),
}


def _on_the_saved_lesson(method):
    """Start from what is saved: an assistant may have changed the lesson since the app read it."""
    @functools.wraps(method)
    def start(self, *args, **kwargs):
        self.refresh()
        return method(self, *args, **kwargs)

    return start


class AIStudioService(FollowUpMixin):
    """Coordinates Create -> Plan -> Research -> Build -> Preview -> Validate -> Package."""

    def __init__(
        self,
        *,
        secrets: Optional[SecretStore] = None,
        now_fn: Callable[[], str] = _utc_now,
        skills: Optional[SkillLibrary] = None,
    ) -> None:
        self._secrets: SecretStore = secrets or MemorySecretStore()
        self._now = now_fn
        self._consent_gate = ConsentGate()
        #: bundled + teacher skills; without a user folder, switches/settings stay in memory
        self.skills: SkillLibrary = skills if skills is not None else SkillLibrary()
        self.state = StudioProjectState()
        self._project_root: Optional[Path] = None
        self._storage: Optional[AIStudioStorage] = None
        self._last_qa: Optional[PptxQaReport] = None
        self._att_cache: Dict[tuple, AttachmentText] = {}
        self._stamp = 0  # of the saved state last read or written
        self._paid_reply: Optional[tuple] = None  # an answer not yet saved to files
        #: the state the files on disk were built from, once planning has moved on from it
        self._built_from: Optional[Dict[str, Any]] = None
        self._memory_calls: Optional[CallLog] = None

    @property
    def last_pptx_qa(self) -> Optional[PptxQaReport]:
        return self._last_qa

    @property
    def project_root(self) -> Optional[Path]:
        return self._project_root

    def bind_project(self, project_root: Optional[Path]) -> None:
        self._built_from = None
        self._project_root = Path(project_root) if project_root is not None else None
        self._storage = AIStudioStorage(self._project_root) if self._project_root is not None else None
        self._stamp = self._state_stamp()
        if self._storage is not None:
            loaded = self._storage.load_state()
            if loaded is not None:
                self.state = loaded
                return
        self.state = StudioProjectState()

    def _state_stamp(self) -> int:
        path = self._storage.state_path if self._storage is not None else None
        return path.stat().st_mtime_ns if path is not None and path.is_file() else 0

    def refresh(self) -> bool:
        """Take the saved state if something else (an assistant, another window) has changed it."""
        stamp = self._state_stamp()
        if self._storage is None or stamp == self._stamp:
            return False
        loaded = self._storage.load_state()
        self._stamp = stamp
        if loaded is None:
            return False
        self.state = loaded
        return True

    def save(self) -> None:
        self._persist()

    def _persist(self) -> None:
        if self._storage is not None:
            self._storage.save_state(self.state)
            self._stamp = self._state_stamp()

    def _calls(self) -> CallLog:
        if self._storage is not None:
            return CallLog(self._storage.studio_dir / "calls.jsonl")
        if self._memory_calls is None:
            self._memory_calls = CallLog()
        return self._memory_calls

    def call_log(self) -> List[Dict[str, Any]]:
        """Every text request made to a model from this project: size, time and outcome only."""
        return self._calls().read()

    def logged_call(self, kind: str, provider: Any, model: str, call: Callable[[], Any]) -> Any:
        started = time.monotonic()
        outcome, result = "ok", None
        try:
            result = call()
            return result
        except AppError as exc:
            outcome = exc.info.code
            raise
        except Exception as exc:
            outcome = type(exc).__name__.upper()
            raise
        finally:
            self._calls().add(
                kind=kind, provider=provider.provider_id, model=getattr(result, "model_id", "") or model or "default",
                seconds=time.monotonic() - started, outcome=outcome,
                input_tokens=getattr(result, "input_tokens", 0), output_tokens=getattr(result, "output_tokens", 0),
            )

    def local_models(self, endpoint: str = "") -> List[LocalModel]:
        """The models Ollama has on this computer (an error says when it is not running)."""
        return ollama.list_models(endpoint)

    def local_speed_note(self, model: LocalModel) -> str:
        speed = self.state.extra.get("local_speed", {}).get(model.name)
        return speed_note(model, speed)

    def note_usage(self, provider: Any) -> None:
        """Keep the measured speed of a model on this computer, for an honest estimate next time."""
        usage = getattr(provider, "last_usage", None)
        if usage and usage.get("tps"):
            self.state.extra.setdefault("local_speed", {})[provider.model_id] = usage["tps"]

    def get_provider(self, request: StudioRequest) -> AIProviderAdapter:
        return build_provider_adapter(
            request.settings.provider_id,
            secrets=self._secrets,
            model_id=request.settings.model_id,
            endpoint=request.settings.endpoint,
        )

    def provider_status(self, request: StudioRequest) -> ProviderStatusSummary:
        """Single source of truth for the 3-line provider status block (R2-1)."""
        provider = self.get_provider(request)
        return describe_provider_status(
            request.settings,
            has_api_key=self.has_api_key(request.settings.provider_id),
            requires_network=provider.requires_network,
            destination_host=provider.destination_host,
        )

    def _set_stage_run(self, stage: str, status: str, *, summary: str = "", error: str = "") -> None:
        runs = self.state.extra.setdefault("stage_runs", {})
        if not isinstance(runs, dict):
            runs = {}
            self.state.extra["stage_runs"] = runs
        runs[stage] = {
            "status": status,
            "summary": summary,
            "error": error,
            "updated_utc": self._now(),
        }

    # -- attached files -------------------------------------------------------------

    def attachments(self, request: StudioRequest) -> List[AttachmentText]:
        """The teacher's attached files, read locally (cached until a file changes)."""
        out: List[AttachmentText] = []
        for p in request.attached_files:
            try:
                st = Path(p).stat()
                key = (str(p), st.st_mtime_ns, st.st_size)
            except OSError:
                key = (str(p), 0, -1)
            item = self._att_cache.get(key)
            if item is None:
                item = read_attachments([p])[0]
                self._att_cache[key] = item
            out.append(item)
        return out

    def skill_selection(self, request: StudioRequest) -> SkillSelection:
        """The skills this request activates (same routing as the plan; deterministic)."""
        intent = classify_intent(request.prompt)
        return select_skills(self.skills, intent.value, _modules_for_intent(intent, request.prompt), request.prompt)

    def outbound_prompts(self, request: StudioRequest) -> tuple[str, str]:
        """(system, user) for the one provider request; deterministic from the request, the
        attached files' current contents and the skill files, so the consent given matches the
        bytes later sent. Active skills add their short "Brief for the AI" to the system prompt."""
        topic = _infer_topic_title(request.prompt)
        intent = classify_intent(request.prompt).value
        excerpt = prompt_excerpt(self.attachments(request), query=request.prompt)
        system = OUTLINE_SYSTEM_PROMPT + self.skill_brief(request, self.skill_selection(request))
        return system, build_outline_user_prompt(request, topic, intent, excerpt)

    def skill_brief(self, request: StudioRequest, selection: SkillSelection, preamble: str = BUILD_PREAMBLE) -> str:
        """The skill rules one request carries: fewer of them for a model on this computer."""
        budget = LOCAL_BRIEF_CHARS if request.settings.provider_id == "ollama_local" else None
        return provider_brief(self.skills, selection, preamble=preamble, budget=budget)

    def prepare_transmission_manifest(self, request: StudioRequest) -> TransmissionManifest:
        provider = self.get_provider(request)
        system, user = self.outbound_prompts(request)
        manifest = build_transmission_manifest(
            request,
            provider_id=provider.provider_id,
            destination_host=provider.destination_host,
            system_prompt=system,
            user_prompt=user,
            file_names=[a.name for a in self.attachments(request) if a.ok],
            rules=system[len(OUTLINE_SYSTEM_PROMPT):],
        )
        return self.say_if_cloud(manifest, request)

    def say_if_cloud(self, manifest: TransmissionManifest, request: StudioRequest) -> TransmissionManifest:
        """An Ollama "cloud" model is reached through this computer but runs elsewhere: say so."""
        if manifest.provider_id != "ollama_local" or not is_cloud_model(request.settings.model_id):
            return manifest
        warning = "this is an Ollama cloud model: the text leaves this computer"
        return dataclasses.replace(
            manifest, data_categories=[*manifest.data_categories, warning], summary=f"{manifest.summary} Note: {warning}."
        )

    def check_pasted(self, reply: str) -> Tuple[str, str, str]:
        """(what the answer holds, why nothing can be built from it, a fix request to copy)."""
        payload, problem = read_pasted(reply)
        if not problem:
            draft, issues = parse_outline(payload)
            if draft.teaches:
                return describe_found(draft, issues), "", ""
            problem = "no_sections"
        return "", NOT_BUILT.get(problem, NOT_BUILT["unreadable"]), fix_request(problem)

    def bridge_prompt(self, request: StudioRequest) -> str:
        """The text the teacher copies into a free chatbot (External Assistant Bridge)."""
        system, user = self.outbound_prompts(request)
        return bridge_prompt(system, user)

    # -- one-off consented calls (connection test, Ask AI, images, media search) -------

    def _authorize(self, request: StudioRequest, manifest: TransmissionManifest, token: Optional[ConsentToken]) -> None:
        self._consent_gate.authorize(manifest, allow_external_transmission=request.settings.allow_external_transmission, token=token)

    def remove_api_key(self, provider_id: str) -> Optional[str]:
        """Delete the stored key for this provider; returns the entry name removed (None if none)."""
        name = API_KEY_NAMES.get(provider_id)
        if name is None or not self._secrets.get_secret(name):
            return None
        self._secrets.delete_secret(name)
        return name

    def has_api_key(self, provider_id: str) -> bool:
        name = API_KEY_NAMES.get(provider_id)
        return bool(name and self._secrets.get_secret(name))

    def save_picture_secret(self, name: str, value: str) -> None:
        if name not in PICTURE_SECRET_NAMES:
            raise ValueError(f"Unknown picture key '{name}'.")
        value = value.strip()
        if value:
            self._secrets.set_secret(name, value)

    def has_picture_secret(self, name: str) -> bool:
        return name in PICTURE_SECRET_NAMES and bool(self._secrets.get_secret(name))

    def remove_picture_secrets(self) -> List[str]:
        """Delete every saved picture-service secret; returns the entry names removed."""
        gone = [n for n in PICTURE_SECRET_NAMES if self._secrets.get_secret(n)]
        for n in gone:
            self._secrets.delete_secret(n)
        return gone

    def fallback_request(self, request: StudioRequest) -> Optional[StudioRequest]:
        """The same request sent to the teacher's fallback provider (None when there is none).

        The fallback uses that provider's default model and address: the model ID and custom
        endpoint typed for the main provider would be wrong for a different one."""
        fb = (request.settings.fallback_provider or "").strip().lower()
        if fb in _NO_CHOICE or fb == request.settings.provider_id:
            return None
        settings = dataclasses.replace(request.settings, provider_id=fb, model_id="", endpoint="")
        return dataclasses.replace(request, settings=settings)

    def test_manifest(self, request: StudioRequest) -> TransmissionManifest:
        provider = self.get_provider(request)
        return build_transmission_manifest(
            request, provider_id=provider.provider_id, destination_host=provider.destination_host,
            system_prompt=TEST_SYSTEM_PROMPT, user_prompt=TEST_USER_PROMPT, categories=["a fixed connection-test message (no lesson content)"],
        )

    def test_provider(self, request: StudioRequest, *, consent_token: Optional[ConsentToken] = None) -> Dict[str, Any]:
        """Check a linked key: can it answer (text), follow a JSON format, and draw pictures?"""
        provider = self.get_provider(request)
        support = self.picture_support(request)
        report: Dict[str, Any] = {
            "provider_id": provider.provider_id, "destination": provider.destination_host,
            "text": False, "json": False, "model": "", "message": "",
            "images": support.supported, "images_note": support.note,
        }
        ok, msg = provider.health_check()
        if not provider.requires_network:
            report.update(text=ok, json=ok, model="offline", message="Offline mode needs no connection: " + msg)
            return report
        if not ok:
            report["message"] = msg
            return report
        self._authorize(request, self.test_manifest(request), consent_token)
        try:
            res = self.logged_call("test", provider, request.settings.model_id, lambda: provider.generate_structured(
                system_prompt=TEST_SYSTEM_PROMPT, user_prompt=TEST_USER_PROMPT, consent_token=consent_token, timeout_s=60.0))
        except Exception as exc:  # report, do not crash the dialog
            report["message"] = f"The connection test failed: {exc}"
            return report
        report["text"] = bool(res.raw_text.strip() or res.payload)
        report["json"] = res.payload.get("ok") is True
        report["model"] = str(res.payload.get("model") or res.model_id)
        report["message"] = "Connected. " + ("It follows the JSON format ReplSlide needs." if report["json"] else "It answered, but not in the strict JSON format: outlines may be rejected.")
        return report

    def advisor_manifest(self, request: StudioRequest, description: str) -> TransmissionManifest:
        provider = self.get_provider(request)
        return build_transmission_manifest(
            request, provider_id=provider.provider_id, destination_host=provider.destination_host,
            system_prompt=ADVISOR_SYSTEM_PROMPT, user_prompt=catalogue_prompt(description),
            categories=["your lesson description", "ReplSlide's feature list"],
        )

    def ask_ai(self, request: StudioRequest, description: str, *, consent_token: Optional[ConsentToken] = None) -> tuple[List[tuple[AppCapability, str]], str]:
        """Which app features suit this lesson? ([(feature, why)], who answered)."""
        text = (description or request.prompt).strip()
        provider = self.get_provider(request)
        if not provider.requires_network:
            return recommend(text), "ReplSlide's built-in advisor (offline)"
        self._authorize(request, self.advisor_manifest(request, text), consent_token)
        res = self.logged_call("advice", provider, request.settings.model_id, lambda: provider.generate_structured(
            system_prompt=ADVISOR_SYSTEM_PROMPT, user_prompt=catalogue_prompt(text), consent_token=consent_token, timeout_s=PROVIDER_TIMEOUT_S))
        advice = parse_advice(res.payload)
        if not advice:  # the model ignored the format: fall back, and say so
            return recommend(text), f"{res.model_id} gave no usable answer; showing the offline advice"
        return advice, f"{provider.provider_id} ({res.model_id})"

    # -- pictures: generated or free-licensed ----------------------------------------

    def image_support(self, provider_id: str, endpoint: str = ""):
        """Can this provider draw pictures? (for the UI, which may not import infrastructure/)"""
        return image_support(provider_id, endpoint)

    def picture_service(self, request: StudioRequest, service: Optional[str] = None) -> str:
        """Who draws: an explicit service, the chosen picture service, or the text provider."""
        if service:
            return service
        chosen = (request.settings.image_provider or "").strip().lower()
        return request.settings.provider_id if chosen in _NO_CHOICE else chosen

    def picture_support(self, request: StudioRequest, service: Optional[str] = None):
        svc = self.picture_service(request, service)
        # a custom endpoint belongs to the text provider: only use it when that provider draws
        endpoint = request.settings.endpoint if svc == request.settings.provider_id else ""
        return image_support(svc, endpoint, keyed=bool(self._secrets.get_secret(POLLINATIONS_KEY)))

    def picture_fallback(self, request: StudioRequest, failed: str) -> Optional[str]:
        """The picture service to try after ``failed`` (None when there is none)."""
        fb = (request.settings.image_fallback or "").strip().lower()
        return None if fb in _NO_CHOICE or fb == failed else fb

    def image_manifest(self, request: StudioRequest, prompt: str, service: Optional[str] = None) -> TransmissionManifest:
        support = self.picture_support(request, service)
        return build_transmission_manifest(
            request, provider_id=support.provider_id, destination_host=support.destination_host,
            user_prompt=" ".join(prompt.split()), categories=["your picture description"],
        )

    @_on_the_saved_lesson
    def add_image(self, path: Path, *, title: str, alt_text: str, provenance: str, caption: str = "", source: Optional[ResearchSource] = None) -> None:
        """Queue a picture for its own slide in the next build (and in the research record)."""
        imgs = self.state.extra.setdefault("images", [])
        imgs.append({"path": str(path), "title": title[:80] or "Picture", "alt_text": alt_text[:300], "provenance": provenance, "caption": caption[:200]})
        if source is not None and all(s.id != source.id for s in self.state.sources):
            self.state.sources.append(source)
        self._persist()

    @_on_the_saved_lesson
    def clear_images(self) -> None:
        self.state.extra.pop("images", None)
        self._persist()

    def _assets_dir(self, out_dir: Optional[Path], name: str) -> Path:
        return Path(out_dir or self._project_root or Path.cwd()) / "assets" / name

    @_on_the_saved_lesson
    def generate_image(
        self, request: StudioRequest, prompt: str, *, consent_token: Optional[ConsentToken], output_dir: Optional[Path] = None, opener=None, service: Optional[str] = None
    ) -> Path:
        svc = self.picture_service(request, service)
        self._authorize(request, self.image_manifest(request, prompt, svc), consent_token)
        endpoint = request.settings.endpoint if svc == request.settings.provider_id else ""
        data, model = _generate_image(svc, prompt, secrets=self._secrets, consent_token=consent_token, endpoint=endpoint, opener=opener)
        folder = self._assets_dir(output_dir, "ai_images")
        folder.mkdir(parents=True, exist_ok=True)
        n = len(list(folder.glob("ai_image_*"))) + 1
        path = folder / f"ai_image_{n}.{'png' if data[:4] == b'\x89PNG' else 'jpg'}"
        path.write_bytes(data)
        text = " ".join(prompt.split())
        self.add_image(
            path, title=text[:60], alt_text=text,
            provenance=f"AI-generated by {svc} ({model}) from the teacher's description",
            caption=f"AI-generated illustration ({model})",
        )
        self.state.provenance.append(
            ArtifactProvenance(artifact_id=f"ai_image_{n}", artifact_kind="image", request_summary=text[:120], output_path=str(path),
                               provider_id=svc, model_id=model, created_utc=self._now())
        )
        self._persist()
        return path

    def media_manifest(self, request: StudioRequest, query: str, kind: str) -> TransmissionManifest:
        return build_transmission_manifest(
            request, provider_id="wikimedia_commons", destination_host=media_search.COMMONS_HOST,
            user_prompt=media_search.search_url(query, kind), categories=["your search words"],
        )

    def search_media(self, request: StudioRequest, query: str, kind: str = "image", *, consent_token: Optional[ConsentToken], opener=None) -> List["media_search.MediaCandidate"]:
        self._authorize(request, self.media_manifest(request, query, kind), consent_token)
        return media_search.search_commons(query, kind, opener=opener)

    @_on_the_saved_lesson
    def add_media(self, c: "media_search.MediaCandidate", *, output_dir: Optional[Path] = None, opener=None) -> str:
        """Use a Commons result: a picture goes on a slide, a video becomes a linked video slide."""
        n = sum(1 for s in self.state.sources if s.id.startswith("commons_")) + 1
        src = ResearchSource(
            id=f"commons_{n}", title=c.title, author_or_institution=c.author or "Wikimedia Commons contributor",
            url=c.page_url, source_type=c.kind, provenance="wikimedia_commons", verified=False, fact_checked=False,
            license_note=(c.licence + (f" ({c.licence_url})" if c.licence_url else "")) + ("" if c.licence_ok else " - check the licence before use"),
            summary=c.attribution,
        )
        if c.kind == "video":
            vids = self.state.extra.setdefault("picked_videos", [])
            vids.append({"title": c.title, "creator": c.author or "Wikimedia Commons", "url": c.page_url, "license_note": src.license_note})
            if all(s.id != src.id for s in self.state.sources):
                self.state.sources.append(src)
            self._persist()
            return f"Video added: {c.title} (linked from Wikimedia Commons)."
        path = media_search.download_for_slide(c, self._assets_dir(output_dir, "media"), opener=opener)
        self.add_image(path, title=c.title, alt_text=c.title, provenance=f"Wikimedia Commons: {c.page_url}", caption=c.attribution, source=src)
        return f"Picture added: {c.title} ({c.licence or 'licence unknown'})."

    # -- Research & Media Curator: citable sources from the web ---------------------------------

    def source_manifest(self, request: StudioRequest, query: str, service: str = "openalex") -> TransmissionManifest:
        return build_transmission_manifest(
            request, provider_id=f"source_search_{service}", destination_host=source_search.SERVICES[service][1],
            user_prompt=source_search.search_url(query, service), categories=["your search words"],
        )

    def search_sources(self, request: StudioRequest, query: str, service: str = "openalex", *, consent_token: Optional[ConsentToken], opener=None) -> List["source_search.SourceCandidate"]:
        """Search OpenAlex or Wikipedia; only the search words are sent, after the teacher confirms."""
        if service not in source_search.SERVICES:
            raise ValidationError("UNKNOWN_SOURCE_SERVICE", f"Unknown source service '{service}'.")
        self._authorize(request, self.source_manifest(request, query, service), consent_token)
        return source_search.search_sources(query, service, opener=opener)

    @_on_the_saved_lesson
    def add_source(self, c: "source_search.SourceCandidate") -> str:
        """Record a found source; it stays unverified until the teacher has read it."""
        url = f"https://doi.org/{c.doi}" if c.doi else c.url
        known = {s.url for s in self.state.sources if s.url}
        if url in known or c.url in known:
            return f"Already in the sources: {c.title}."
        n = sum(1 for s in self.state.sources if s.id.startswith("web_")) + 1
        kind = "encyclopedia" if c.service == "wikipedia" else ("paper" if c.venue else "reference")
        src = ResearchSource(
            id=f"web_{n}", title=c.title, author_or_institution=c.authors or ("Wikipedia contributors" if c.service == "wikipedia" else "Unknown author"),
            url=url, year_or_date=c.year, source_type=kind, provenance=f"web_search:{c.service}", verified=False, fact_checked=False,
            license_note=("Open access" if c.open_access else "May be paywalled") + f"; found through {source_search.SERVICES[c.service][0]}",
            summary=c.summary or c.citation,
        )
        src.extra["found_by"] = c.service
        self.state.sources.append(src)
        self._persist()
        return f"Added to sources (not yet verified): {c.title}."

    @_on_the_saved_lesson
    def verify_source(self, source_id: str, verified: bool = True) -> None:
        """The teacher has read the source and confirms it supports the lesson."""
        for s in self.state.sources:
            if s.id == source_id:
                s.verified = bool(verified)
                s.fact_checked = bool(verified)
        self._persist()

    @_on_the_saved_lesson
    def approve_content(self, approved: bool = True) -> None:
        """Mark the lesson content as reviewed and approved (or revoke approval) by the teacher."""
        if self.state.validation is None:
            self.validate_all()
        assert self.state.validation is not None
        self.state.validation.content_approved = bool(approved)
        self.state.validation.content_approved_utc = self._now() if approved else ""
        self._persist()

    @_on_the_saved_lesson
    def run_stage(
        self,
        stage: str,
        *,
        request: Optional[StudioRequest] = None,
        output_dir: Optional[Path] = None,
        consent_token: Optional[ConsentToken] = None,
        cancelled: Callable[[], bool] = lambda: False,
        bridge_reply: Optional[str] = None,
    ) -> StudioProjectState:
        """Run or retry a single pipeline stage (plan, research, build, validate)."""
        key = (stage or "").strip().lower()
        req = request or self.state.request
        if key == "plan":
            if req is None:
                raise ValueError("Create a request before running Plan.")
            return self.create_plan(req)
        if key == "research":
            if req is None:
                raise ValueError("Create a request before running Research.")
            return self.gather_research(req, consent_token=consent_token, cancelled=cancelled)
        if key == "build":
            return self.build_artifacts(
                output_dir=output_dir,
                consent_token=consent_token,
                cancelled=cancelled,
                bridge_reply=bridge_reply,
            )
        if key == "validate":
            self.validate_all()
            self._persist()
            return self.state
        raise ValueError(f"Unknown AI Studio stage '{stage}'.")

    @_on_the_saved_lesson
    def create_plan(self, request: StudioRequest) -> StudioProjectState:
        self._set_stage_run("plan", "running", summary="Planning lesson…")
        try:
            plan = plan_from_request(request, auto_route=True)
            if self.state.built_files and self._built_from is None:
                self._built_from = self.state.to_dict()  # Undo goes back to this, not to the new plan
            self.state.request = request
            self.state.plan = plan
            sel = select_skills(self.skills, plan.intent.value, plan.selected_modules, request.prompt)
            self.state.extra["skills"] = sel.to_dict()
            self.state.stage = WorkspaceStage.PLAN
            self._set_stage_run(
                "plan",
                "done",
                summary=f"{plan.title} · {len(plan.objectives)} objective(s) · {len(sel.active)} skill(s)",
            )
            self._persist()
            return self.state
        except Exception as exc:
            self._set_stage_run("plan", "failed", error=str(exc))
            self._persist()
            raise

    @_on_the_saved_lesson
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

        self._set_stage_run("research", "running", summary="Gathering sources…")
        try:
            atts = self.attachments(request)
            teacher = [
                ResearchSource(
                    id=f"teacher_file_{i}",
                    title=a.name,
                    author_or_institution="Teacher-provided material",
                    source_type="teacher_material",
                    provenance="teacher",
                    verified=False,
                    fact_checked=False,
                    license_note="The teacher's own file, read on this computer.",
                    summary="; ".join(a.key_points[:3]),
                )
                for i, a in enumerate(atts, start=1)
                if a.ok
            ]
            self.state.extra["attachments"] = [
                {"name": a.name, "kind": a.kind, "chars": len(a.text), "truncated": a.truncated, "error": a.error, "key_points": a.key_points}
                for a in atts
            ]
            # keep sources added by hand (Commons pictures/videos) across a rebuild
            picked = [s for s in self.state.sources if s.id.startswith(("commons_", "web_"))]
            sources = teacher + list(library_sources()) + picked
            videos = videos_from_prompt(request.prompt)
            for i, v in enumerate(self.state.extra.get("picked_videos", []), start=1):
                videos.append(
                    VideoReference(
                        id=f"commons_video_{i}", title=str(v.get("title", "Video")), creator=str(v.get("creator", "")),
                        url=str(v.get("url", "")), license_note=str(v.get("license_note", "")),
                        description="Chosen by the teacher from Wikimedia Commons (free licence).",
                        pedagogical_focus="Teacher-selected demonstration",
                    )
                )
            # Nothing here is checked against this topic yet, so no claim is marked grounded.
            claims = [
                ClaimRecord(
                    claim=f"The lesson sequence for {plan.title} (prediction before execution, contrasting cases "
                    "before formalisation) follows the cited teaching-method literature.",
                    source_ids=[s.id for s in sources],
                    status="unverified",
                )
            ]
            self.state.sources = sources
            self.state.video_references = videos
            self.state.claims = claims
            self.state.stage = WorkspaceStage.RESEARCH
            self._set_stage_run(
                "research",
                "done",
                summary=f"{len(sources)} source record(s) · {len(videos)} video link(s)",
            )
            self._persist()
            return self.state
        except Exception as exc:
            self._set_stage_run("research", "failed", error=str(exc))
            self._persist()
            raise

    @_on_the_saved_lesson
    def build_artifacts(
        self,
        output_dir: Optional[Path] = None,
        *,
        consent_token: Optional[ConsentToken] = None,
        cancelled: Callable[[], bool] = lambda: False,
        bridge_reply: Optional[str] = None,
    ) -> StudioProjectState:
        """Build every artifact. ``bridge_reply`` is a chatbot answer the teacher pasted (External
        Assistant Bridge): it is validated like a provider reply and nothing is sent anywhere."""
        if cancelled():
            return self.state
        if self.state.request is None:
            raise ValueError("Create a request and plan before building artifacts.")
        request = self.state.request
        if self.state.plan is None:
            self.create_plan(request)
        plan = self.state.plan
        assert plan is not None

        hand_edits = self.keep_teacher_edits()
        previous = (self._built_from or self.state.to_dict()) if self.state.built_files else None
        previous_files = {p: Path(p).read_bytes() for p in self.state.built_files.values() if Path(p).is_file()}
        previous_code = {a.project_rel_path: a.source_code for a in self.state.code_artifacts}
        self._set_stage_run("build", "running", summary="Building lesson artifacts…")
        built: Dict[str, str] = {}
        prov: List[ArtifactProvenance] = []
        now = self._now()

        def _checkpoint_partial() -> None:
            self.state.built_files = dict(built)
            kept_imgs = [p for p in self.state.provenance if p.artifact_kind == "image"]
            self.state.provenance = list(prov) + kept_imgs
            self._persist()

        try:
            provider = self.get_provider(request)
            out_root = Path(output_dir) if output_dir is not None else (self._project_root or Path.cwd())
            mods = set(plan.selected_modules)
            # a duration in the prompt ("a 30-minute lesson") wins over the default in settings
            lesson_settings = dataclasses.replace(request.settings, duration_min=int(plan.estimated_duration_min or request.settings.duration_min))
            lesson = build_lesson_plan(plan.title, lesson_settings, plan.objectives)
            outline_issues: List[ValidationIssue] = []
            drafted_code: List[CodeArtifactSpec] = []
            model_used = "offline-scaffold"
            drafted_by = provider.provider_id
            if bridge_reply is not None:
                payload, problem = read_pasted(bridge_reply)
                if problem:
                    raise ValueError(NOT_BUILT.get(problem, NOT_BUILT["unreadable"]))
                drafted_by, model_used = BRIDGE_PROVIDER_ID, BRIDGE_MODEL_ID
                draft, outline_issues = parse_outline(payload)
                if not draft.teaches:
                    raise ValueError(NOT_BUILT["no_sections"])
                drafted_code, outline_issues = self._adopt_draft(request, lesson, draft, outline_issues, drafted_by, model_used)
            elif provider.requires_network:
                manifest = self.prepare_transmission_manifest(request)
                self._consent_gate.authorize(
                    manifest,
                    allow_external_transmission=request.settings.allow_external_transmission,
                    token=consent_token,
                )
                system, user = self.outbound_prompts(request)
                paid = self._paid_reply
                if paid is not None and paid[0] == (manifest.digest, provider.provider_id, request.settings.model_id):
                    result = paid[1]  # an earlier build got this answer but failed to save it
                else:
                    result = self.logged_call(
                        "build", provider, request.settings.model_id,
                        lambda: provider.generate_structured(
                            system_prompt=system,
                            user_prompt=user,
                            consent_token=consent_token,
                            cancelled=cancelled,
                            timeout_s=PROVIDER_TIMEOUT_S,
                        ),
                    )
                    self._paid_reply = ((manifest.digest, provider.provider_id, request.settings.model_id), result)
                self.note_usage(provider)
                if cancelled():
                    self._set_stage_run("build", "cancelled", summary="Build cancelled.")
                    self._persist()
                    return self.state
                model_used = result.model_id
                draft, outline_issues = parse_outline(result.payload if "text" not in result.payload else {})
                drafted_code, outline_issues = self._adopt_draft(
                    request, lesson, draft, outline_issues, result.provider_id, result.model_id
                )
            else:
                self.state.extra.pop("provider_outline", None)
            code_arts = (drafted_code or build_code_artifacts(plan.title)) if "code" in mods else []
            selection = select_skills(self.skills, plan.intent.value, plan.selected_modules, request.prompt)
            self.state.extra["skills"] = selection.to_dict()
            diagram = None
            if "diagram" in mods or "deck" in mods:
                if selection.has("replslide.visual-explainer"):
                    # the Visual Explainer picks the form and draws it from the lesson's own words
                    form, why = sb.recommend_visual(plan.title, request.prompt)
                    we = lesson.worked_examples[0] if lesson.worked_examples else None
                    diagram = build_diagram_spec(
                        plan.title, form=form, reason=why,
                        steps=list(we.steps) if we else [],
                        ideas=[o.statement for o in lesson.objectives],
                        contrast=we.contrasting_case if we else "",
                    )
                else:
                    diagram = build_diagram_spec(plan.title)

            self.state.lesson_plan = lesson
            self.state.code_artifacts = code_arts
            self.state.diagrams = [diagram] if diagram else []

            # the deck is laid out before the notes, so each note can sit under its own slide number
            deck_spec = None
            if "deck" in mods and diagram is not None:
                deck_spec = build_deck_spec(
                    lesson,
                    code_arts,
                    diagram,
                    self.state.sources,
                    self.state.video_references,
                    request.settings,
                )
                self._augment_deck(deck_spec)
                if selection.has(STORY_SKILL):
                    changes = sb.apply_storytelling(
                        deck_spec, lesson, sb.resolved_style(request.settings, plan.intent.value), self.skills.settings_for(STORY_SKILL)
                    )
                    self.state.extra["storytelling"] = changes

            if "notes" in mods or "assessment" in mods or "lesson_plan" in mods or "pedagogy" in mods:
                notes_md = render_lesson_markdown(lesson, self.state.sources, deck_spec) + self._materials_markdown()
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
                        provider_id=drafted_by,
                        model_id=model_used,
                        source_ids=[s.id for s in self.state.sources],
                        created_utc=now,
                    )
                )
                _checkpoint_partial()

            if code_arts:
                kept_files: List[str] = []
                written_code = write_code_artifacts(out_root, code_arts, kept=kept_files, previous=previous_code)
                if kept_files:
                    outline_issues = list(outline_issues) + [
                        ValidationIssue(
                            code="CODE_FILE_KEPT",
                            message=(
                                f"Kept your existing {', '.join(kept_files)}: it is different from the new demo, so it was "
                                "not overwritten. Rename or move it and build again to get the new version."
                            ),
                            severity=IssueSeverity.WARNING,
                            artifact_id="code_artifacts",
                        )
                    ]
                for k, p in written_code.items():
                    built[k] = str(p)
                prov.append(
                    ArtifactProvenance(
                        artifact_id="code_artifacts",
                        artifact_kind="source_code",
                        request_summary=request.prompt[:120],
                        output_path=str(next(iter(written_code.values()), "")),
                        # the model's examples when it wrote some, else the built-in templates
                        provider_id=drafted_by if drafted_code else "local_offline",
                        model_id=model_used if drafted_code else "offline-scaffold",
                        created_utc=now,
                    )
                )
                _checkpoint_partial()

            if "poll" in mods and lesson.polls:
                poll_path = out_root / "polls" / "conceptest_poll.json"
                poll_path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_text(poll_path, json.dumps([p.to_dict() for p in lesson.polls], indent=2, ensure_ascii=False))
                built["poll_spec"] = str(poll_path)
                _checkpoint_partial()

            if deck_spec is not None:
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
                        provider_id=drafted_by,
                        model_id=model_used,
                        source_ids=[s.id for s in self.state.sources],
                        created_utc=now,
                    )
                )
                _checkpoint_partial()

            prov.extend(self._build_skill_outputs(selection, out_root, built, drafted_by, model_used, now))
            self.state.built_files = built
            # generated pictures keep their own provenance records across rebuilds
            prov.extend(p for p in self.state.provenance if p.artifact_kind == "image")
            self.state.provenance = prov
            self.state.stage = WorkspaceStage.BUILD
            self._outline_issues = list(outline_issues) + hand_edits
            self.remember_written()
            if previous is not None:
                self._history().push("Built the lesson again", previous, previous_files)
            self._built_from = None
            self._paid_reply = None  # saved: the next build is a new request
            self._set_stage_run("build", "done", summary=f"Built {len(built)} artifact(s)")
            self.validate_all(reset_content_approval=True)
            self._persist()
            return self.state
        except Exception as exc:
            if built:
                _checkpoint_partial()
            self._set_stage_run("build", "failed", summary=f"Kept {len(built)} partial artifact(s)" if built else "", error=str(exc))
            self._persist()
            raise

    def _adopt_draft(
        self,
        request: StudioRequest,
        lesson: LessonPlanSpec,
        draft: OutlineDraft,
        issues: List[ValidationIssue],
        provider_id: str,
        model_id: str,
    ) -> tuple[List[CodeArtifactSpec], List[ValidationIssue]]:
        """Put a model's draft into the lesson; returns its code files and what was left out."""
        sent = sent_passages(self.attachments(request), request.prompt)
        for slide in draft.slides:
            if slide.cite and not citation_ok(slide.cite, sent):
                issues = issues + [
                    ValidationIssue(
                        code="PROVIDER_CITATION_REMOVED",
                        message=f"Removed a citation of '{slide.cite}' from '{slide.title}': it was not in the material sent.",
                        severity=IssueSeverity.WARNING,
                        artifact_id="provider_outline",
                    )
                ]
                slide.cite = ""
        apply_outline(lesson, draft)
        known = {s.id for s in self.state.sources}
        self.state.sources.extend(s for s in draft.sources if s.id not in known)
        self.state.extra["provider_outline"] = {
            "provider_id": provider_id,
            "model_id": model_id,
            "objectives": len(draft.objectives),
            "misconceptions": len(draft.misconceptions),
            "polls": len(draft.polls),
            "sources": len(draft.sources),
            "slides": len(draft.slides),
            "code": len(draft.code),
            "issues": [i.to_dict() for i in issues],
        }
        return code_artifacts(lesson.topic, draft.code, model_id), issues

    def _build_skill_outputs(
        self, selection: SkillSelection, out_root: Path, built: Dict[str, str], drafted_by: str, model_used: str, now: str
    ) -> List[ArtifactProvenance]:
        """Files owned by individual skills: lesson plan, concept explanation, assessment and its
        separate answer key, interactive lesson blueprint, source register."""
        lesson = self.state.lesson_plan
        request = self.state.request
        assert request is not None
        written: List[tuple[str, str, Path, str]] = []  # (artifact id, kind, path, text)
        problems: List[str] = []

        def tpl(skill_id: str, name: str) -> str:
            pkg = self.skills.get(skill_id)
            return pkg.template_text(name) if pkg is not None else ""

        if lesson is not None and selection.has("replslide.lesson-planner"):
            text, err = sb.render_lesson_plan(lesson, tpl("replslide.lesson-planner", "lesson_plan.md"))
            written.append(("lesson_plan", "markdown", out_root / "notes" / "lesson_plan.md", text))
            if err:
                problems.append(f"Lesson Planner {err}")
        if lesson is not None and selection.has("replslide.concept-explainer"):
            text, err = sb.render_concept_explanation(lesson, tpl("replslide.concept-explainer", "concept_explanation.md"))
            written.append(("concept_explanation", "markdown", out_root / "notes" / "concept_explanation.md", text))
            if err:
                problems.append(f"Concept Explainer {err}")
        if lesson is not None and selection.has("replslide.assessment-designer"):
            student, key = sb.render_assessment(lesson)
            written.append(("assessment", "markdown", out_root / "assessment" / "assessment.md", student))
            written.append(("answer_key", "markdown", out_root / "assessment" / "answer_key.md", key))
        if lesson is not None and selection.has("replslide.technical-lesson-designer"):
            code_files = [str(Path(a.project_rel_path) / a.file_name).replace("\\", "/") for a in self.state.code_artifacts]
            board = "whiteboards/ai_studio_diagram.board.json" if self.state.diagrams else ""
            bp = sb.build_blueprint(
                lesson,
                deck=self.state.deck_spec_dict if "pptx" in built else None,
                code_files=code_files,
                board_file=board,
                videos=self.state.video_references,
                skills=selection.ids(),
            )
            written.append(("blueprint", "json", out_root / "notes" / "lesson_blueprint.json", json.dumps(bp, indent=2, ensure_ascii=False)))
            written.append(("blueprint_md", "markdown", out_root / "notes" / "lesson_blueprint.md", sb.render_blueprint_markdown(bp)))
        if selection.has("replslide.research-media-curator"):
            text = sb.render_source_register(self.state.sources, self.state.video_references, self.state.extra.get("images", []))
            written.append(("source_register", "markdown", out_root / "notes" / "source_register.md", text))

        prov: List[ArtifactProvenance] = []
        for art_id, kind, path, text in written:
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(path, text)
            built[art_id] = str(path)
            prov.append(
                ArtifactProvenance(
                    artifact_id=art_id,
                    artifact_kind=kind,
                    request_summary=request.prompt[:120],
                    output_path=str(path),
                    provider_id=drafted_by,
                    model_id=model_used,
                    source_ids=[s.id for s in self.state.sources],
                    created_utc=now,
                )
            )
        self.state.extra["skill_output_problems"] = problems
        return prov

    @_on_the_saved_lesson
    def render_and_inspect(self, renderer=None) -> Dict[str, Any]:
        """pptx-visual-qa: render every slide of the built deck to PNG and inspect the pixels.

        ``renderer(pptx, out_dir) -> [png paths]`` defaults to desktop PowerPoint. The result is
        stored in the project state, so the Validate tab can tell an inspected deck from one that
        was only generated."""
        from infrastructure.powerpoint import slide_render

        pptx_str = self.state.built_files.get("pptx")
        if not pptx_str or not Path(pptx_str).is_file():
            raise ValueError("Build the deck first.")
        pptx = Path(pptx_str)
        cfg = self.skills.settings_for(QA_SKILL) or {}
        out_dir = pptx.parent / "render"
        rep: Dict[str, Any] = {"pptx": str(pptx), "pptx_mtime": pptx.stat().st_mtime, "checked_utc": self._now(), "dir": str(out_dir)}
        try:
            files = (renderer or slide_render.render_with_powerpoint)(pptx, out_dir)
            rep["files"] = [str(f) for f in files]
            rep["findings"] = slide_render.inspect_renders(
                files, edge_px=int(cfg.get("edge_margin_px", 6)), min_ink=float(cfg.get("min_ink_share", 0.01))
            )
            rep["status"] = "rendered"
        except slide_render.RenderUnavailable as exc:
            rep.update({"status": "unavailable", "message": str(exc), "files": [], "findings": []})
        self.state.extra["render_qa"] = rep
        self.validate_all()
        self._persist()
        return rep

    def _materials_markdown(self) -> str:
        atts = [a for a in self.state.extra.get("attachments", []) if a.get("key_points")]
        if not atts:
            return ""
        lines = ["", "## From your attached materials", ""]
        for a in atts:
            lines.append(f"**{a['name']}**")
            lines.extend(f"- {p}" for p in a["key_points"])
            lines.append("")
        return "\n".join(lines)

    def _augment_deck(self, deck: DeckSpec) -> None:
        """Teacher material and chosen pictures get their own slides (before the citations)."""
        pictures: List[SlideSpec] = []
        atts = [a for a in self.state.extra.get("attachments", []) if a.get("key_points")]
        if atts and not any(s.slide_id.startswith("s_ai_") for s in deck.slides):  # the model already used them
            points: List[str] = []
            for a in atts:
                points.extend(a["key_points"][: max(2, 6 // len(atts))])
            deck.slides.insert(
                min(1, len(deck.slides)),
                SlideSpec(
                    slide_id="s_materials",
                    layout="bullets",
                    title="From Your Materials",
                    bullets=points[:6],
                    speaker_notes="Key points taken from: " + ", ".join(a["name"] for a in atts) + ". Edit freely.",
                    citations=[f"teacher_file_{i}" for i in range(1, len(atts) + 1)],
                ),
            )
        for i, img in enumerate(self.state.extra.get("images", []), start=1):
            pictures.append(
                SlideSpec(
                    slide_id=f"s_image_{i}",
                    layout="bullets",
                    title=str(img.get("title") or "Picture"),
                    image=ImageSpec(
                        path_or_url=str(img.get("path", "")),
                        alt_text=str(img.get("alt_text") or img.get("title") or "Picture"),
                        provenance=str(img.get("provenance", "")),
                        caption=str(img.get("caption", "")),
                    ),
                    speaker_notes=f"Picture source: {img.get('provenance', '')}",
                )
            )
        if pictures:
            cit = next((k for k, s in enumerate(deck.slides) if s.layout == "citations"), len(deck.slides))
            deck.slides[cit:cit] = pictures

    @_on_the_saved_lesson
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
        self.keep_teacher_edits()
        res = build_pptx_from_deck_spec(spec, dest)
        self.state.built_files["pptx"] = str(res.pptx_path)
        self.state.built_files["deckspec"] = str(res.deckspec_path)
        self.remember_written()
        for p in self.state.provenance:
            if p.artifact_id == "deck_pptx":
                p.revision += 1
                if self._storage is not None:
                    self._storage.save_revision("deck_spec", p.revision, json.dumps(spec.to_dict(), indent=2))
        self.validate_all(reset_content_approval=True)  # the approved wording has changed
        self._persist()
        return self.state

    def _text_to_check(self) -> List[ValidationIssue]:
        """Invented links and order-like sentences in the lesson as it is now."""
        request = self.state.request
        if request is None or self.state.lesson_plan is None:
            return []
        given = [request.prompt, request.settings.class_notes, *(s.url for s in self.state.sources)]
        given += [a.text for a in self.attachments(request) if a.ok]
        return review(self.lesson_document(), " ".join(given))

    def validate_all(self, *, reset_content_approval: bool = False) -> ValidationReport:
        prev = self.state.validation
        approved = False if reset_content_approval else bool(prev and prev.content_approved)
        approved_utc = "" if reset_content_approval or not approved else (prev.content_approved_utc if prev else "")
        issues: List[ValidationIssue] = list(getattr(self, "_outline_issues", []))
        issues += self._text_to_check()
        unverified = [s.id for s in self.state.sources if not s.fact_checked]
        if unverified:
            issues.append(
                ValidationIssue(
                    code="SOURCES_UNVERIFIED",
                    message=(
                        f"{len(unverified)} source(s) are not independently verified ({', '.join(unverified[:6])}"
                        + (", ..." if len(unverified) > 6 else "")
                        + "). Check them before citing; they are marked in the notes and citation slide."
                    ),
                    severity=IssueSeverity.INFO,
                    artifact_id="research",
                )
            )
        checks_run = 0
        if self.state.lesson_plan is not None:
            issues.extend(lint_pedagogy(self.state.lesson_plan))
            checks_run += 1
        spec: Optional[DeckSpec] = None
        if self.state.deck_spec_dict is not None:
            spec = DeckSpec.from_dict(self.state.deck_spec_dict)
            issues.extend(validate_deck_spec(spec))
            checks_run += 1
        pptx_str = self.state.built_files.get("pptx")
        if pptx_str and Path(pptx_str).is_file():
            qa = inspect_pptx(Path(pptx_str), spec=spec)
            self._last_qa = qa
            checks_run += 1
            for qi in qa.issues:
                if not any(existing.code == qi.code and existing.artifact_id == qi.artifact_id for existing in issues):
                    issues.append(qi)
        for art_id, raw_path in self.state.built_files.items():
            if raw_path and not Path(raw_path).exists():
                issues.append(
                    ValidationIssue(
                        code="ARTIFACT_MISSING",
                        message=f"{Path(raw_path).name} is no longer at {Path(raw_path).parent}. Build it again or put it back.",
                        severity=IssueSeverity.ERROR,
                        artifact_id=art_id,
                    )
                )
        structure_checked = bool(checks_run or self.state.built_files)
        skill_issues, skills_checked, skill_checks_run = self._skill_issues_detailed(spec)
        issues.extend(skill_issues)
        checks_run += skill_checks_run
        errors = sum(1 for i in issues if i.severity == IssueSeverity.ERROR)
        warnings = sum(1 for i in issues if i.severity == IssueSeverity.WARNING)
        rep = ValidationReport(
            ok=errors == 0,
            structure_ok=errors == 0,
            structure_checked=structure_checked,
            summary=f"{errors} error(s), {warnings} warning(s)",
            issues=issues,
            checked_utc=self._now(),
            skills_checked=skills_checked,
            checks_run=checks_run,
            content_approved=approved,
            content_approved_utc=approved_utc,
        )
        self.state.validation = rep
        self._set_stage_run(
            "validate",
            "done" if errors == 0 and warnings == 0 else ("warning" if errors == 0 else "failed"),
            summary=f"{errors} error(s), {warnings} warning(s) · {len(skills_checked)} skill(s) checked",
        )
        return rep

    def _skill_issues(self, spec: Optional[DeckSpec]) -> List[ValidationIssue]:
        issues, _checked, _count = self._skill_issues_detailed(spec)
        return issues

    def _skill_issues_detailed(self, spec: Optional[DeckSpec]) -> tuple[List[ValidationIssue], List[str], int]:
        """Run the validators of every active enabled skill and report exact skills/check counts."""
        request, plan = self.state.request, self.state.plan
        if request is None or plan is None:
            return [], [], 0
        sel = selection_for(self.skills, plan.intent.value, plan.selected_modules, request.prompt, self.state.extra.get("skills"))
        ctx = SkillCheckContext(
            state=self.state,
            deck=spec,
            settings=request.settings,
            intent=plan.intent.value,
            schema_dirs={p.id: p.folder for p in self.skills.packages()},
            files=tuple(a.name for a in self.attachments(request) if a.ok),
        )
        issues: List[ValidationIssue] = []
        skills_checked: List[str] = []
        checks_run = 0
        for sid in sel.ids():
            pkg = self.skills.get(sid)
            if pkg is None or not self.skills.is_enabled(sid):
                continue
            if pkg.manifest.validators:
                skills_checked.append(sid)
                checks_run += len(pkg.manifest.validators)
                issues.extend(run_validators(pkg.manifest.validators, ctx, self.skills.settings_for(sid)))
        for msg in self.state.extra.get("skill_output_problems", []):
            issues.append(ValidationIssue("SKILL_TEMPLATE_FALLBACK", msg, IssueSeverity.WARNING, "skills"))
        return issues, skills_checked, checks_run
