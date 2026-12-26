from __future__ import annotations

import json
import logging
import os
import random
import shutil
import threading
import time
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Collection, Mapping, Optional, Sequence, Tuple
from core.pathsafe import normalize_for_compare
from core.xmltext import xml_escape

from application.autosave_service import AutosaveService
from application.backend_selector import BackendChoice, select_backend
from application.benchmark_service import BenchmarkService, ImplementationSpec
from application.checkpoint_service import (
    CheckpointEntry,
    CheckpointService,
    RunHistoryEntry,
)
from application.cue_service import CueService
from application.command_state import AppSnapshot, Enablement, enablement_map
from application.execution_service import (
    C_SUFFIXES,
    JAVA_SUFFIXES,
    JS_SUFFIXES,
    RUNNABLE_SUFFIXES,
    ExecutionService,
    ExecutionSettings,
    ProcessPort,
)
from application.extension_service import ExtensionService
from application.execution_lens import ExecutionLensService
from application.classroom_page import render_page
from application.polls import POLL_JS, PollService
from application.classroom_share import ClassroomShareService, ShareViewState
from application.clip_studio import ClipExportService, suggest_scenes
from application.find_in_project import SearchHit, search_project
from application.preflight_service import PreflightFacts
from application.powerpoint_diagnosis import (
    PowerPointDiagnosis,
    diagnose_powerpoint,
    fallback_mode_after_com_failure,
)
from application.equation_history import EquationHistoryService
from application.formula_import_service import FormulaImportService
from application.math_ink_service import MathInkService
from application.ai_studio.builders import export_diagram_to_whiteboard
from application.ai_studio.service import AIStudioService
from application.complexity_service import run_study, study_failure_reason
from domain.ai_studio.models import OWN_WORDS, LearnerBand, StudioSettings, TeachingMode, looks_like_api_key
from infrastructure.ai_studio.secrets_store import default_secret_store
from domain.benchmark import records_to_csv
from application.lesson_preview import LessonPreview, read_preview
from application.lesson_packager import PackageOptions, SlideInfo
from application.lesson_template_service import LessonTemplateService
from application.student_work_page import STUDENT_WORK_JS
from application.submissions import QUIZ_VOTE_ROUTE, SUBMIT_MAX_BODY, SUBMIT_ROUTE, QuizService, SubmissionService
from application.replay_video import ReplayVideoService
from application.update_service import UpdateService
from application.session_recorder import RecorderState, SessionRecorder
from application.language_services import LanguageServices
from application.math_tools import MathToolsMonitor
from application.runtime_tools import RuntimeTools
from application.presentation_service import PresentationService, PresentationSettings
from application.project_service import OpenResult, ProjectService
from application.suggestion_machine import EditorSnapshot, SuggestionMachine, TabOutcome
from application.tab_controller import TabController
from contracts.commands import BenchmarkSpec, ProjectSpec
from contracts.enums import (
    AnnotationTool,
    BackendMode,
    BlankKind,
    FocusZone,
    InputPolicy,
    RunState,
    SaveState,
    SessionState,
    TargetPane,
    TimerMode,
)
from contracts.errors import AppError, PersistenceError, ValidationError
from contracts.ports import Clock, Scheduler
from contracts.view_states import (
    MathToolsViewState,
    RuntimeEnv,
    plain_version,
    AnnotationViewState,
    BenchmarkViewState,
    Caret,
    EditorViewState,
    EnvironmentViewState,
    OpenFile,
    PresentationViewState,
    ProblemItem,
    ProblemsViewState,
    ProjectViewState,
    Provenance,
    RunViewState,
    Selection,
    SettingsViewState,
    SpotlightViewState,
    SuggestionView,
)
from core.atomicio import atomic_write_bytes, atomic_write_text, read_bytes_limited
from core.diagnostic_report import build_report, collect_versions
from core.events import EventBus
from core.operations import InFlightGate, OperationRegistry
from core.paths import app_config_dir, app_data_dir, cache_dir, log_dir, migrate_legacy_dirs
from core.pathsafe import (
    detect_cloud_sync,
    resolve_inside,
    to_project_relative,
    validate_name,
)
from core.recents import RecentEntry, RecentProjects
from core.settings import SettingsStore
from domain.diagnostics import DiagnosticStore, find_incomplete, python_syntax_errors
from domain.language_profile import LanguageProfile, LanguageRegistry
from domain.manifest_schema import _is_safe_project_relative
from domain.project import UiState
from domain.whiteboard import WhiteboardDoc, load_board, save_board
from domain.workspace_types import workspace_type
from infrastructure.analysis.completion_engine import CompletionEngine
from infrastructure.analysis.reference_compare import compare as compare_with_reference
from infrastructure.analysis.reference_index import IndexedReference, ReferenceStore
from infrastructure.execution.environment_probe import (
    detect_libreoffice,
    detect_powerpoint,
    detect_qtpdf,
)
from infrastructure.execution.process_runner import (
    ProcessImplementationRunner,
    SubprocessProcessPort,
)
from infrastructure.execution.run_plan import CompilerInfo, InterpreterInfo
from infrastructure.execution.toolchain import ToolchainDetector
from infrastructure.persistence.atomic_file_store import AtomicFileStore
from infrastructure.persistence.journal import RecoveryCandidate, RecoveryJournal
from infrastructure.persistence.project_archive import export_project, import_project
from infrastructure.persistence.project_lock import ProjectLock
from infrastructure.persistence.project_repository import JsonProjectRepository
from infrastructure.powerpoint.backend import PresentationBackend
from infrastructure.rendering.mathtext_renderer import MathtextRenderer
from infrastructure.powerpoint.capability_probe import run_capability_probe
from infrastructure.powerpoint.com_backend import ComPresentationBackend
from infrastructure.powerpoint.elevation import ElevationFacts, probe_elevation
from infrastructure.powerpoint.probe_report import ProbeReport, render_markdown, to_capabilities
from infrastructure.powerpoint.static_backend import (
    LibreOfficePdfBackend,
    OutlineBackend,
    PdfPageRenderer,
    StdlibOutlineBackend,
)
from infrastructure.powerpoint.window_geometry import (
    LeadingTrailingThrottle,
    Rect as GeoRect,
    ScreenInfo,
    aligned_target_rect,
    clamp_onscreen,
)

logger = logging.getLogger(__name__)

APP_VERSION = "2.9.1"


@dataclass(frozen=True)
class WorkspacePaths:
    """Resolved directories used by WorkspaceController."""

    config_dir: Path
    data_dir: Path
    cache_dir: Path
    log_dir: Path


def default_workspace_paths() -> WorkspacePaths:
    """Return default platform directories from core.paths (moving pre-rename folders once)."""
    migrate_legacy_dirs()
    return WorkspacePaths(
        config_dir=app_config_dir(),
        data_dir=app_data_dir(),
        cache_dir=cache_dir(),
        log_dir=log_dir(),
    )


from infrastructure.powerpoint import pptx_parts  # noqa: E402


def _bullet_build_timing(shape_id: int, count: int) -> str:
    """PresentationML timing: each bullet paragraph fades and rises in on its own click."""
    if count <= 0:
        return ""
    ids = iter(range(3, 10_000))
    clicks = []
    for para in range(count):
        outer, group, effect, setter, fade, rise_x, rise_y = (next(ids) for _ in range(7))
        target = f'<p:tgtEl><p:spTgt spid="{shape_id}"><p:txEl><p:pRg st="{para}" end="{para}"/></p:txEl></p:spTgt></p:tgtEl>'
        clicks.append(
            f'<p:par><p:cTn id="{outer}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst>'
            f'<p:par><p:cTn id="{group}" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
            f'<p:par><p:cTn id="{effect}" presetID="42" presetClass="entr" presetSubtype="0" fill="hold" grpId="0" nodeType="clickEffect">'
            '<p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
            f'<p:set><p:cBhvr><p:cTn id="{setter}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>{target}'
            '<p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>'
            f'<p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="{fade}" dur="450"/>{target}</p:cBhvr></p:animEffect>'
            f'<p:anim calcmode="lin" valueType="num"><p:cBhvr><p:cTn id="{rise_x}" dur="450" fill="hold"/>{target}'
            '<p:attrNameLst><p:attrName>ppt_x</p:attrName></p:attrNameLst></p:cBhvr><p:tavLst>'
            '<p:tav tm="0"><p:val><p:strVal val="#ppt_x"/></p:val></p:tav><p:tav tm="100000"><p:val><p:strVal val="#ppt_x"/></p:val></p:tav>'
            '</p:tavLst></p:anim>'
            f'<p:anim calcmode="lin" valueType="num"><p:cBhvr><p:cTn id="{rise_y}" decel="100000" dur="450" fill="hold"/>{target}'
            '<p:attrNameLst><p:attrName>ppt_y</p:attrName></p:attrNameLst></p:cBhvr><p:tavLst>'
            '<p:tav tm="0"><p:val><p:strVal val="#ppt_y+.1"/></p:val></p:tav><p:tav tm="100000"><p:val><p:strVal val="#ppt_y"/></p:val></p:tav>'
            '</p:tavLst></p:anim>'
            '</p:childTnLst></p:cTn></p:par>'
            '</p:childTnLst></p:cTn></p:par>'
            '</p:childTnLst></p:cTn></p:par>'
        )
    return (
        '  <p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
        '<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>'
        + "".join(clicks)
        + '</p:childTnLst></p:cTn>'
        '<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        '<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        '</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst>'
        f'<p:bldLst><p:bldP spid="{shape_id}" grpId="0" build="p"/></p:bldLst></p:timing>\n'
    )


def write_minimal_pptx(
    dest: Path,
    slides: Sequence[Tuple[str, Sequence[str], str]],
    *,
    deck_title: str = "Lecture Slides",
    bullet_builds: bool = False,
) -> Path:
    """Create a valid ECMA-376 .pptx presentation archive using only Python stdlib."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    slide_count = max(1, len(slides))
    entries = list(slides) if slides else [("Slide 1", ("Overview",), "")]

    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '  <Default Extension="xml" ContentType="application/xml"/>',
        '  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '  <Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '  <Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>',
    ]
    for idx in range(1, slide_count + 1):
        content_types.append(
            f'  <Override PartName="/ppt/slides/slide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )
        content_types.append(
            f'  <Override PartName="/ppt/notesSlides/notesSlide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
        )
    content_types.extend(pptx_parts.CONTENT_TYPES_EXTRA)
    content_types.append("</Types>")

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>\n'
        '  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>\n'
        "</Relationships>\n"
    )

    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f"  <dc:title>{xml_escape(deck_title)}</dc:title>\n"
        "</cp:coreProperties>\n"
    )

    pres_rels = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        '  <Relationship Id="rIdMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>',
        '  <Relationship Id="rIdNotesMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="notesMasters/notesMaster1.xml"/>',
        '  <Relationship Id="rIdTheme1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>',
    ]
    sld_ids = []
    for idx in range(1, slide_count + 1):
        pres_rels.append(
            f'  <Relationship Id="rId{idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{idx}.xml"/>'
        )
        sld_ids.append(f'    <p:sldId id="{255 + idx}" r:id="rId{idx}"/>')
    pres_rels.append("</Relationships>")

    pres_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">\n'
        "  <p:sldMasterIdLst>\n"
        '    <p:sldMasterId id="2147483648" r:id="rIdMaster1"/>\n'
        "  </p:sldMasterIdLst>\n"
        '  <p:notesMasterIdLst><p:notesMasterId r:id="rIdNotesMaster1"/></p:notesMasterIdLst>\n'
        "  <p:sldIdLst>\n"
        + "\n".join(sld_ids)
        + "\n  </p:sldIdLst>\n"
        '  <p:sldSz cx="12192000" cy="6858000"/>\n'
        '  <p:notesSz cx="6858000" cy="9144000"/>\n'
        "</p:presentation>\n"
    )

    master_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>\n'
        "</Relationships>\n"
    )
    master_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">\n'
        "  <p:cSld><p:spTree>"
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        "<p:grpSpPr/>"
        "</p:spTree></p:cSld>\n"
        '  <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>\n'
        '  <p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>\n'
        "</p:sldMaster>\n"
    )
    layout_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>\n'
        "</Relationships>\n"
    )
    layout_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank">\n'
        "  <p:cSld><p:spTree>"
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        "<p:grpSpPr/>"
        "</p:spTree></p:cSld>\n"
        "</p:sldLayout>\n"
    )

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "\n".join(content_types))
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("docProps/core.xml", core_xml)
        zf.writestr("ppt/presentation.xml", pres_xml)
        zf.writestr("ppt/_rels/presentation.xml.rels", "\n".join(pres_rels))
        del master_xml, master_rels, layout_xml
        zf.writestr("ppt/slideMasters/slideMaster1.xml", pptx_parts.slide_master_xml())
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", pptx_parts.slide_master_rels())
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", pptx_parts.slide_layout_xml())
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels)
        zf.writestr("ppt/theme/theme1.xml", pptx_parts.theme_xml("Lecture"))
        zf.writestr("ppt/theme/theme2.xml", pptx_parts.theme_xml("Lecture Notes"))
        zf.writestr("ppt/notesMasters/notesMaster1.xml", pptx_parts.notes_master_xml())
        zf.writestr("ppt/notesMasters/_rels/notesMaster1.xml.rels", pptx_parts.notes_master_rels())

        for idx, (s_title, bullets, note_txt) in enumerate(entries, start=1):
            bullet_paras = "\n".join(
                f'          <a:p><a:r><a:rPr lang="en-US" sz="2200"/><a:t>• {xml_escape(b)}</a:t></a:r></a:p>'
                for b in bullets
            ) or '          <a:p><a:endParaRPr lang="en-US"/></a:p>'

            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">\n'
                "  <p:cSld>\n"
                "    <p:spTree>\n"
                '      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>\n'
                "      <p:grpSpPr/>\n"
                "      <p:sp>\n"
                '        <p:nvSpPr><p:cNvPr id="2" name="Title 1"/><p:cNvSpPr/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>\n'
                '        <p:spPr><a:xfrm><a:off x="685800" y="457200"/><a:ext cx="10820400" cy="1143000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>\n'
                "        <p:txBody><a:bodyPr/><a:lstStyle/>\n"
                f'          <a:p><a:r><a:rPr lang="en-US" sz="3600" b="1"/><a:t>{xml_escape(s_title)}</a:t></a:r></a:p>\n'
                "        </p:txBody>\n"
                "      </p:sp>\n"
                "      <p:sp>\n"
                '        <p:nvSpPr><p:cNvPr id="3" name="Content 2"/><p:cNvSpPr/><p:nvPr><p:ph idx="1"/></p:nvPr></p:nvSpPr>\n'
                '        <p:spPr><a:xfrm><a:off x="685800" y="1828800"/><a:ext cx="10820400" cy="4343400"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>\n'
                "        <p:txBody><a:bodyPr/><a:lstStyle/>\n"
                f"{bullet_paras}\n"
                "        </p:txBody>\n"
                "      </p:sp>\n"
                "    </p:spTree>\n"
                "  </p:cSld>\n"
                "  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>\n"
                + ('  <p:transition spd="med"><p:fade/></p:transition>\n' if bullet_builds else "")
                + (_bullet_build_timing(3, len(bullets)) if bullet_builds and idx > 1 else "")
                + "</p:sld>\n"
            )
            slide_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>\n'
                f'  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/>\n'
                "</Relationships>\n"
            )
            notes_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">\n'
                "  <p:cSld><p:spTree>\n"
                '    <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>\n'
                "    <p:grpSpPr/>\n"
                "    <p:sp>\n"
                '      <p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder"/><p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>\n'
                "      <p:spPr/>\n"
                "      <p:txBody><a:bodyPr/><a:lstStyle/>\n"
                f'        <a:p><a:r><a:t>{xml_escape(note_txt)}</a:t></a:r></a:p>\n'
                "      </p:txBody>\n"
                "    </p:sp>\n"
                "  </p:spTree></p:cSld>\n"
                "</p:notes>\n"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml)
            zf.writestr(f"ppt/slides/_rels/slide{idx}.xml.rels", slide_rels)
            zf.writestr(f"ppt/notesSlides/notesSlide{idx}.xml", notes_xml)
            zf.writestr(
                f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster" Target="../notesMasters/notesMaster1.xml"/>'
                f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/>'
                "</Relationships>\n",
            )
    return dest


from application.deck_open_problem import DeckOpenProblem  # noqa: E402  v2x-claude A13

_TRANSIENT_COM_OPEN_ERRORS = frozenset({"COM_TIMEOUT", "COM_BUSY", "COM_BACKEND_GONE", "COM_WORKER_STUCK"})


class _DispatchingPublisher:
    """StatePublisher that hands every publication to the GUI dispatcher (thread-safe)."""

    def __init__(self, bus: EventBus, dispatch: Callable[[Callable[[], None]], None]) -> None:
        self._bus = bus
        self._dispatch = dispatch

    def publish(self, state: object) -> None:
        self._dispatch(lambda st=state: self._bus.publish(st))


MAX_EDITOR_FILE_BYTES = 20 * 1024 * 1024
LIVE_ANALYSIS_MAX_CHARS = 300_000  # live problem checks skip files bigger than this
LIVE_ANALYSIS_DEBOUNCE_S = 0.30


def _looks_like_image(path: Path) -> bool:
    """True when the file starts like a picture format the image viewer can draw."""
    try:
        with path.open("rb") as fh:
            head = fh.read(4096)
    except OSError:
        return False
    if head.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"BM")):
        return True
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True
    return b"<svg" in head.lower()


def _read_source_text(path: Path) -> str:
    """Text of a file for the editor, or a plain ValidationError if it isn't one.

    utf-8 first; then Windows-1252 and Latin-1, so a file saved by an older editor keeps
    its accents (errors="replace" turned each into U+FFFD, and the next save made that
    permanent). Binary files (images, .exe, .o renamed .c) are refused.
    """
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ValidationError("FILE_UNREADABLE", f"Couldn't read {path.name}: {exc.strerror or exc}.") from exc
    if size > MAX_EDITOR_FILE_BYTES:
        raise ValidationError(
            "FILE_TOO_LARGE",
            f"{path.name} is {size // (1024 * 1024)} MB, too large to open in the editor "
            f"(the limit is {MAX_EDITOR_FILE_BYTES // (1024 * 1024)} MB).",
        )
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ValidationError("FILE_UNREADABLE", f"Couldn't read {path.name}: {exc.strerror or exc}.") from exc
    if b"\x00" in data[:8192]:
        raise ValidationError(
            "NOT_TEXT",
            f"{path.name} isn't a text file (it looks like an image, a program or other binary "
            "data), so it can't be opened in the code editor.",
        )
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


@dataclass
class _MemBuffer:
    text: str
    revision: int = 0
    read_only: bool = False
    language: str = ""


class WorkspaceController:
    """Qt-free application facade unifying all ReplSlide services for the UI."""

    _cached_default_compilers: Optional[list[CompilerInfo]] = None

    def __init__(
        self,
        *,
        clock: Clock,
        scheduler: Scheduler,
        paths: Optional[WorkspacePaths] = None,
        safe_mode: bool = False,
        gui_dispatch: Callable[[Callable[[], None]], None] = lambda fn: fn(),
        pdf_renderer: Optional[PdfPageRenderer] = None,
        process_port: Optional[ProcessPort] = None,
        backend_override: Optional[PresentationBackend] = None,
    ) -> None:
        self._clock = clock
        self._scheduler = scheduler
        self._paths = paths or default_workspace_paths()
        self._safe_mode = bool(safe_mode)
        self._gui_dispatch = gui_dispatch
        self._pdf_renderer = pdf_renderer
        self._backend_override = backend_override

        for directory in (
            self._paths.config_dir,
            self._paths.data_dir,
            self._paths.cache_dir,
            self._paths.log_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

        self.bus = EventBus()
        self.operations = OperationRegistry(clock)
        self.gate = InFlightGate(clock, 1.5)

        self.settings = SettingsStore(
            self._paths.config_dir / "settings.json",
            publisher=self.bus,
        )
        self.settings_warnings = self.settings.load()

        self.recents = RecentProjects(
            self._paths.data_dir / "recent_projects.json",
            clock,
            max_len=lambda: int(self.settings.get("general.recent_projects_length")),
        )
        self.recents.load()

        # P2-9 Math Ink: pluggable recognisers; Stage 5 offline recogniser when enabled & not in safe mode.
        self.math_ink = MathInkService()
        # Stage 5 needs NumPy (shipped with matplotlib, not a hard requirement): without it
        # Math Ink keeps working on the earlier stages instead of the app failing to start.
        self.math_ink_stage5 = None
        if not self._safe_mode and bool(self.settings.get("ai_studio.math_ink_stage5_enabled")):
            try:
                from application.math_ink_stage5_service import MathInkStage5Pipeline
                from domain.math_ink_stage5 import GeometricMathRecogniser
            except ImportError as exc:
                logger.warning("Math Ink Stage 5 unavailable (%s); using the earlier stages only.", exc)
            else:
                self.math_ink_stage5 = MathInkStage5Pipeline()
                self.math_ink.register(GeometricMathRecogniser(), first=True)
        # Integrated AI Studio orchestrator (offline-first, OS credential store for keys)
        # Bundled skills plus the teacher's own (in the config folder); safe mode ignores the
        # teacher's skill folder, like other user extensions.
        from application.ai_studio.skills import SkillLibrary, default_user_skills_dir

        self.ai_studio = AIStudioService(
            secrets=default_secret_store(),
            skills=SkillLibrary(user_dir=None if self._safe_mode else default_user_skills_dir()),
        )
        # P3-27: formula pictures use the same gate (stub recogniser until a model is cleared).
        self.formula_import = FormulaImportService()
        # P4-32: provenance for every inserted equation (.pw/equations/), on by default.
        self.equation_history = EquationHistoryService(
            lambda: self.projects.root if not self.projects._read_only else None,
            enabled=lambda: bool(self.settings.get("notes.equation_history")),
        )

        # P3-22 session replay: off by default; one recorder per open project when started.
        self.recorder: Optional[SessionRecorder] = None
        self.bus.subscribe(PresentationViewState, self._timeline_on_presentation)
        self.bus.subscribe(RunViewState, self._timeline_on_run)

        self.lesson_templates = LessonTemplateService()
        self._template_starter: Optional[Tuple[str, str]] = None

        # P3-23 Execution Lens: trace in a child process, then step through the recording.
        self.lens = ExecutionLensService(
            adapter_for=self._lens_adapter,
            publish=self.bus.publish,
            gui_dispatch=self._gui_dispatch,
            caps=lambda: (int(self.settings.get("lens.max_steps") or 5000),
                          int(self.settings.get("lens.max_mb") or 20) * 1024 * 1024),
        )

        # P3-24 Classroom Share: off by default; local network only; stops with the project.
        self._last_bench: Optional[BenchmarkViewState] = None
        self.bus.subscribe(BenchmarkViewState, lambda st: setattr(self, "_last_bench", st))
        self.share = ClassroomShareService(
            server_factory=self._make_share_server,
            build_snapshot=self._share_snapshot,
            page=lambda: render_page(POLL_JS + STUDENT_WORK_JS),
            clock=self._clock.monotonic,
            scheduler=self._scheduler,
            publish=self.bus.publish,
            lan_addresses=self.share_addresses,
        )

        # P3-25 polls ride on Classroom Share (anonymous, aggregate only).
        self.polls = PollService(
            self.share,
            publish=self.bus.publish,
            gui_dispatch=self._gui_dispatch,
            results_path=lambda: (self.projects.root / ".pw" / "poll_results.jsonl") if self.projects.root else None,
        )
        # R3-7: students hand in code and answer quizzes on the same page, only while the lecturer allows it.
        self.submissions = SubmissionService(
            lambda: None if self.projects._read_only else self.projects.root,
            clock=self._clock.monotonic,
            suggest_filename=self._suggested_hand_in_name,
            on_change=lambda: self._gui_dispatch(self._publish_student_work),
        )
        self.quizzes = QuizService(clock=self._clock.monotonic,
                                   on_change=lambda: self._gui_dispatch(self._publish_student_work))
        self.share.routes = {
            SUBMIT_ROUTE: (lambda body, token, address: self.submissions.handle_submit(address, body, token),
                           SUBMIT_MAX_BODY),
            QUIZ_VOTE_ROUTE: (self.quizzes.post_vote, 1024),
        }
        self.share.snapshot_parts = {"submit": self.submissions.public_state, "quiz": self.quizzes.public_state}
        self.bus.subscribe(ShareViewState, self._stop_student_work_with_share)
        # v2x-claude: Pause & Predict (Build File 3.1.13) on top of the poll; totals only.
        from application.pause_predict import PredictService
        from application.polls import PollViewState

        self.predict = PredictService(
            self.polls,
            self.share,
            publish=self.bus.publish,
            results_path=lambda: (self.projects.root / ".pw" / "predict_results.jsonl") if self.projects.root else None,
        )
        self.bus.subscribe(PollViewState, self.predict.on_poll)

        # P3-28 optional language services: opt-in, discovered on PATH, never required.
        self.language_services = LanguageServices(
            enabled=lambda: bool(self.settings.get("lsp.enabled")),
            discover=self._discover_language_servers,
            client_factory=self._make_lsp_client,
            sink=self._on_lsp_diagnostics,
            gui_dispatch=self._gui_dispatch,
            scheduler=self._scheduler,
        )

        # P3-31: R / LaTeX / Python maths stack, cached between launches, refreshed in the background.
        self.math_tools = MathToolsMonitor(
            self._paths.config_dir / "math_tools.json",
            probe_factory=self._make_math_probe,
            publish=self.bus.publish,
            gui_dispatch=self._gui_dispatch,
        )

        # P4-31 Lesson-to-Clip Studio: local ffmpeg + system voice, never bundled.
        self.clips = ClipExportService(
            find_ffmpeg=lambda: self._clip_media().find_ffmpeg(str(self.settings.get("clip.ffmpeg_path") or "auto")),
            voice_factory=self._clip_voice,
            build_command=lambda *a, **k: self._clip_media().build_command(*a, **k),
            run_ffmpeg=lambda *a, **k: self._clip_media().run_ffmpeg(*a, **k),
            publish=self.bus.publish,
            gui_dispatch=self._gui_dispatch,
            job_factory=self._clip_jobs(),
        )

        # R3-5: a recorded session as an MP4, with the same ffmpeg setting as Clip Studio.
        self.replay_video = ReplayVideoService(
            find_ffmpeg=self.clips._find,
            publish=self.bus.publish,
            gui_dispatch=self._gui_dispatch,
            job_factory=self._clip_jobs(),
        )

        self.updates = UpdateService(current_version=APP_VERSION)  # R3-8: asked for in Help, or on start if switched on

        self.extensions = ExtensionService(
            extensions_dir=self._paths.config_dir / "extensions",
            on_disabled_changed=lambda ids: self.settings.set("extensions.disabled_ids", list(ids)),
            safe_mode=self._safe_mode,
        )
        if not self._safe_mode:
            saved_disabled = self.settings.get("extensions.disabled_ids")
            if isinstance(saved_disabled, (list, tuple)):
                for ext_id in saved_disabled:
                    try:
                        self.extensions.set_enabled(str(ext_id), False)
                    except ValidationError:
                        pass

        self.project_repo = JsonProjectRepository(
            clock,
            starter_provider=self._starter_for_language,
        )
        self.projects = ProjectService(
            repository=self.project_repo,
            recents=self.recents,
            clock=clock,
            publisher=self.bus,
            lock_factory=lambda root, pid: ProjectLock(root, pid, clock),
            journal_factory=lambda jdir, pid: RecoveryJournal(
                jdir,
                pid,
                clock,
                app_version=APP_VERSION,
            ),
            app_version=APP_VERSION,
        )

        self.tabs = TabController()
        # P1-5: offline LaTeX for the Notes preview (lazy: matplotlib loads on first formula).
        self.math_renderer = MathtextRenderer(cache_dir=self._paths.cache_dir / "mathtext")
        self.diagnostics = DiagnosticStore()
        self.references = ReferenceStore()
        self.completion_engine = CompletionEngine(self.references)
        self.suggestions = SuggestionMachine(self.completion_engine)
        self.checkpoints = CheckpointService(clock)

        self._buffers: dict[str, _MemBuffer] = {}
        self._last_slide_seen: Optional[int] = None
        self._buffer_epoch = 0
        self._analysis_timers: dict[str, TimerHandle] = {}
        self._autosave: Optional[AutosaveService] = None
        self._caret = Caret(1, 1)
        self._selection: Optional[Selection] = None
        self._tab_moves_focus = False
        self._show_ref_differences = True
        self._recent_error_codes: list[str] = []

        # Toolchain & Environment state
        self.detector = ToolchainDetector()
        self._interpreters: list[InterpreterInfo] = []
        self._compilers: list[CompilerInfo] = []
        self._environment = EnvironmentViewState()
        self._probe_report: Optional[ProbeReport] = None
        self._com_probe_ok: Optional[bool] = None
        self._soffice_path: str = ""

        # Execution & Benchmark services
        port = process_port or SubprocessProcessPort(dispatch=self._gui_dispatch)
        self.runtimes = RuntimeTools(
            {"jdk": lambda: self.detector.detect_jdk(), "node": lambda: self.detector.detect_node()},
            on_found=self._publish_environment,
            gui_dispatch=self._gui_dispatch,
        )
        self.execution = ExecutionService(
            port=port,
            detector=self.detector,
            clock=clock,
            scheduler=scheduler,
            publisher=self.bus,
            project_root=lambda: self.projects.root,
            settings=self._execution_settings,
            interpreter=self.selected_interpreter,
            compiler=self.selected_compiler,
            jdk=lambda: self.runtimes.get("jdk"),
            node=lambda: self.runtimes.get("node"),
            before_run=self._before_run_hook,
            problems_sink=self._on_run_problems,
        )
        self._bench_cancel = False
        self._cpp_compiler_cache: dict[tuple[str, str], CompilerInfo] = {}
        self._bench_thread: Optional[threading.Thread] = None
        self._runnable_cache: Optional[tuple[Path, float, tuple[ImplementationSpec, ...]]] = None
        self.benchmarks = BenchmarkService(
            ProcessImplementationRunner(
                project_root=lambda: self.projects.root,
                interpreter=self.selected_interpreter,
                compiler=self.selected_compiler,
                extra_flags=lambda: str(self.settings.get("run.extra_flags") or ""),
                cancel=lambda: self._bench_cancel,
                cpp_compiler=self._verified_cpp_compiler,
                # One Problems source per implementation, so a second failing build doesn't
                # overwrite the first, and a clean rebuild clears only its own entries.
                on_build_problems=lambda path, items: self._gui_dispatch(
                    lambda: self._on_run_problems(f"build:{path}", items)
                ),
            ),
            rng=random.Random(42),
            clock=clock,
            # The benchmark runs on a worker thread; its view states must reach Qt
            # subscribers on the GUI thread, never directly from the worker.
            publisher=_DispatchingPublisher(self.bus, self._gui_dispatch),
            cancel=lambda: self._bench_cancel,
        )

        # Presentation service
        self._slide_change_listeners: list[Callable[[int], None]] = []
        self.presentation = PresentationService(
            backend=backend_override,
            clock=clock,
            scheduler=scheduler,
            publisher=self.bus,
            deck_changed_probe=self._safe_deck_changed_probe,
            on_slide_changed=self._notify_slide_listeners,
        )
        self._sync_presentation_settings()
        self._pending_stage_target: Optional[Tuple[Tuple[int, int, int, int], float]] = None
        self._align_throttle = LeadingTrailingThrottle(
            self._apply_pending_stage_align,
            scheduler,
            clock,
        )

        # Subscribe to RunViewState to capture Run History entries on FINISHED
        self._last_recorded_run_key: str = ""
        self.bus.subscribe(RunViewState, self._on_run_view_published)
        self.settings.subscribe("", self._on_setting_changed)

        # P1-1 Lecture Cue Engine
        self.cues = CueService(
            load=lambda: self.projects.manifest.cues if self.projects.manifest is not None else [],
            save=self._save_cues,
            file_exists=self._project_file_exists,
            checkpoint_exists=lambda cid: any(e.id == cid for e in self.list_checkpoints()),
            mode=lambda: self.settings.get("cues.mode"),
            publish=self.bus.publish,
            slide_count=lambda: self.presentation.view_state().slide_count,
            defer=lambda fn: scheduler.call_later(0.0, fn),
            position=self._cue_position,
        )
        self.bus.subscribe(PresentationViewState, self._observe_cue_position)

        # Presenter Remote: the lecturer's phone as a paired, approved controller. It rides
        # on the Classroom Share server and is revoked whenever sharing stops.
        from application.presenter_remote import PresenterRemoteService
        from application.presenter_remote_page import render_remote_page

        self.remote = PresenterRemoteService(
            clock=self._clock.monotonic,
            gui_dispatch=self._gui_dispatch,
            presentation=self.presentation,
            page=render_remote_page,
            publish=self.bus.publish,
            share_url=lambda: self.share.view_state().url,
            share_active=lambda: self.share.active,
        )
        self.share.remote = self.remote
        self.bus.subscribe(PresentationViewState, self.remote.on_presentation)

    @property
    def paths(self) -> WorkspacePaths:
        return self._paths

    @property
    def safe_mode(self) -> bool:
        return self._safe_mode

    def on_slide_changed(self, cb: Callable[[int], None]) -> None:
        """Register callback fired whenever presentation slide index changes."""
        self._slide_change_listeners.append(cb)

    def _notify_slide_listeners(self, slide: int) -> None:
        self._remember_slide(slide)
        for cb in list(self._slide_change_listeners):
            try:
                cb(slide)
            except Exception as exc:
                logger.debug("Slide listener error: %s", exc)

    def record_error_code(self, code: str) -> None:
        if code:
            self._recent_error_codes.append(code)
            if len(self._recent_error_codes) > 30:
                del self._recent_error_codes[:-30]

    # -- Environment & Backend Selection ----------------------------------

    def probe_environment(self, *, run_com_probe: bool = False) -> EnvironmentViewState:
        """Detect Python interpreters, C compilers, PowerPoint, LibreOffice, and QtPdf."""
        root = self.projects.root
        getattr(self, "_cpp_compiler_cache", {}).clear()  # a re-probe re-verifies the C++ drivers too
        pref_py = str(self.settings.get("run.python_interpreter") or "")
        pref_cc = str(self.settings.get("run.c_compiler") or "")
        self._interpreters = self.detector.detect_python(
            project_root=root,
            configured=None if pref_py in ("", "auto") else pref_py,
        )
        if pref_cc in ("", "auto") and WorkspaceController._cached_default_compilers is not None:
            self._compilers = list(WorkspaceController._cached_default_compilers)
        else:
            self._compilers = self.detector.detect_c_compilers(
                configured=None if pref_cc in ("", "auto") else pref_cc,
            )
            if pref_cc in ("", "auto"):
                WorkspaceController._cached_default_compilers = list(self._compilers)
        ppt = detect_powerpoint()
        lo = detect_libreoffice()
        qtpdf = detect_qtpdf()
        self._soffice_path = shutil.which("soffice") or ""
        if not self._soffice_path and os.name == "nt":
            cand = Path(r"C:\Program Files\LibreOffice\program\soffice.exe")
            if cand.is_file():
                self._soffice_path = str(cand)

        if run_com_probe and ppt.found and not self._safe_mode:
            self._probe_report = run_capability_probe(
                work_dir=self._paths.cache_dir / "probe",
                clock=self._clock,
            )
            caps = to_capabilities(self._probe_report)
            self._com_probe_ok = any(
                c.status.value == "supported" for c in caps.values()
            )

        self._environment = self.detector.environment_view(
            self._interpreters,
            self._compilers,
            powerpoint=ppt,
            libreoffice=lo,
            qtpdf_available=qtpdf,
        )
        if hasattr(self, "runtimes"):  # the first probe runs before the services exist
            self.runtimes.forget()
            self._look_for_runtime(self.tabs.active or "")
        self._publish_environment()
        return self._environment

    def _publish_environment(self) -> None:
        """Publish the machine's tools, with Java and Node.js as far as they are known."""
        if hasattr(self, "runtimes"):
            jdk, node = self.runtimes.known("jdk"), self.runtimes.known("node")
            self._environment = replace(
                self._environment,
                jdk=jdk and RuntimeEnv(jdk.available, jdk.version, jdk.javac_path, jdk.note),
                node=node and RuntimeEnv(node.available, node.version, node.path, node.note),
            )
        self.bus.publish(self._environment)

    @staticmethod
    def _runtime_key(path: str) -> str:
        """The runtime a file needs beyond Python and C: "jdk", "node" or ""."""
        suffix = Path(path).suffix.lower()
        return "jdk" if suffix in JAVA_SUFFIXES else ("node" if suffix in JS_SUFFIXES else "")

    def _look_for_runtime(self, path: str) -> None:
        key = self._runtime_key(path)
        if key:
            self.runtimes.look_in_background(key)

    def environment_view(self) -> EnvironmentViewState:
        return self._environment

    # -- Execution Lens (P3-23) -----------------------------------------------

    def _lens_adapter(self, key: str):
        from infrastructure.execution.job_object import JobObject, job_objects_available

        jobs = (lambda: JobObject(kill_on_close=True)) if job_objects_available() else None
        ext = Path(key).suffix.lower()
        env = self._environment
        if ext == ".py":
            from infrastructure.execution.python_tracer import PythonTraceAdapter

            return PythonTraceAdapter(env.python.path if env.python.found else "", job_factory=jobs)
        if ext in (".c", ".cpp", ".cc", ".cxx"):
            from infrastructure.execution.gdb_mi import GdbTraceAdapter

            cc = env.c_compiler.path if env.c_compiler.found else None
            return GdbTraceAdapter(compiler=cc, job_factory=jobs)
        return None

    def trace_active_file(self) -> bool:
        """Save, then trace the active file with the Execution Lens (background)."""
        root = self.projects.root
        key = self.tabs.active
        if root is None or not key:
            return False
        if key in self._buffers and not self.projects._read_only:
            self.save_file(key)  # trace what is on screen
        return self.lens.trace_async(str(root / key), key, str(root))

    # -- Classroom Share (P3-24) ----------------------------------------------

    @staticmethod
    def _make_share_server(*args, **kw):
        from infrastructure.network.lan_server import ClassroomServer

        return ClassroomServer(*args, **kw)

    @staticmethod
    def share_addresses() -> list:
        from infrastructure.network.lan_info import lan_addresses

        return lan_addresses()

    @staticmethod
    def share_qr(text: str):
        from infrastructure.network.lan_info import qr_matrix

        return qr_matrix(text)

    def slide_picture_for(self, label: str) -> str:
        """The picture of a recorded slide, when the same deck is open; "" otherwise."""
        for s in self.presentation.view_state().slides:
            if label == f"Slide {s.index}" + (f": {s.title}" if s.title else ""):
                return s.thumbnail_path if s.thumbnail_path and Path(s.thumbnail_path).is_file() else ""
        return ""

    def _publish_student_work(self) -> None:
        self.bus.publish(self.submissions.view_state())

    def _stop_student_work_with_share(self, st: ShareViewState) -> None:
        if not st.active:
            self.submissions.close_session()
            self.quizzes.close()

    def _suggested_hand_in_name(self) -> str:
        manifest = self.projects.manifest
        language = str(getattr(manifest, "language", "") or "")
        return {"python": "answer.py", "c": "answer.c", "cpp": "answer.cpp"}.get(language, "answer.txt")

    def _share_snapshot(self, opts):
        from domain.classroom_share import (
            ShareSnapshot,
            equations_in,
            equations_note,
            fmt_ns,
            shared_code,
            shared_notes,
        )

        st = self.presentation.view_state()
        title = st.slides[st.slide_index - 1].title if 1 <= st.slide_index <= len(st.slides) else ""
        key = self.tabs.active or ""
        code = ""
        # Code goes out only while the lecturer is actually showing it (main or second view).
        if opts.code and key in self._buffers and "code" in self.share.presenting:
            code = shared_code(self._buffers[key].text)
        notes = ""
        if opts.notes and self.projects.root is not None:
            try:
                notes = shared_notes(self.load_notes())
                eq_note = equations_note(notes)
                if eq_note:
                    notes = f"{notes}\n\n{eq_note}"
            except Exception:
                logger.debug("shared notes unavailable", exc_info=True)
        bench = ()
        if opts.benchmarks and self._last_bench is not None:
            bench = tuple((r.implementation_id, "" if r.input_size is None else str(r.input_size), fmt_ns(r.median_ns))
                          for r in self._last_bench.rows[:50])
        return ShareSnapshot(
            deck=st.deck_name if opts.slide else "",
            slide_index=st.slide_index if opts.slide else 0,
            slide_count=st.slide_count if opts.slide else 0,
            slide_title=title if opts.slide else "",
            file=key if code else "",
            language=Path(key).suffix.lstrip(".") if code else "",
            code=code,
            notes=notes,
            equations=equations_in(notes),
            benchmarks=bench,
            code_line=int(getattr(self._caret, "line", 0) or 0) if code else 0,
        )

    # -- Optional language services (P3-28) -----------------------------------

    @staticmethod
    def _discover_language_servers():
        from infrastructure.analysis.lsp.client import discover_servers

        return discover_servers()

    @staticmethod
    def _make_lsp_client(spec, root, **kw):
        from infrastructure.analysis.lsp.client import LspClient

        return LspClient(spec, root, **kw)

    def _on_lsp_diagnostics(self, key: str, items: list) -> None:
        if items:
            self.diagnostics.set_source(f"lsp:{key}", items)
        else:
            self.diagnostics.clear_source(f"lsp:{key}")
        self._publish_editor_and_problems()

    def language_server_completions(self, key: str, line0: int, char: int) -> list:
        """Separate, opt-in list. Never mixed with reference-backed suggestions."""
        if not self.settings.get("lsp.completions"):
            return []
        return self.language_services.completions(key, line0, char)

    # -- Maths tools (P3-31) --------------------------------------------------

    @staticmethod
    def _make_math_probe():
        from infrastructure.execution.math_toolchain import MathToolProbe

        return MathToolProbe()

    def math_tools_view(self) -> MathToolsViewState:
        return self.math_tools.state

    def refresh_math_tools(self, on_done: Callable[[], None] = lambda: None) -> bool:
        """Probe R, LaTeX and the Python maths stack off the UI thread. False if already running."""
        paths = [str(getattr(i, "path", "")) for i in (self._interpreters or [])]
        return self.math_tools.refresh_async(paths, on_done)

    # -- Lesson-to-Clip Studio (P4-31) ----------------------------------------

    @staticmethod
    def _clip_media():
        from infrastructure.media import ffmpeg_clip

        return ffmpeg_clip

    @staticmethod
    def _clip_jobs():
        from infrastructure.execution.job_object import JobObject, job_objects_available

        return (lambda: JobObject(kill_on_close=True)) if job_objects_available() else None

    def _clip_voice(self):
        from infrastructure.media.speech import NoVoice, SystemVoice

        return SystemVoice() if self.settings.get("clip.narration") else NoVoice()

    def clip_scene_suggestions(self, board_png: str = "") -> list:
        st = self.presentation.view_state()
        key = self.tabs.active or ""
        code = self._buffers[key].text if key in self._buffers and Path(key).suffix.lower() in (
            ".c", ".cpp", ".cc", ".h", ".hpp", ".py") else ""
        notes = ""
        if self.projects.root is not None:
            try:
                notes = self.load_notes()
            except Exception:
                logger.debug("notes unavailable for clip draft", exc_info=True)
        return suggest_scenes(deck=st.deck_name, slides=st.slides, code_file=key if code else "", code_text=code,
                              notes=notes, board_png=board_png)

    def interpreters(self) -> Tuple[InterpreterInfo, ...]:
        return tuple(self._interpreters)

    def compilers(self) -> Tuple[CompilerInfo, ...]:
        return tuple(self._compilers)

    def selected_interpreter(self) -> Optional[InterpreterInfo]:
        pref = str(self.settings.get("run.python_interpreter") or "auto")
        return self.detector.pick_python(
            self._interpreters,
            preferred=None if pref == "auto" else pref,
        )

    def selected_compiler(self) -> Optional[CompilerInfo]:
        pref = str(self.settings.get("run.c_compiler") or "auto")
        return self.detector.pick_compiler(
            self._compilers,
            preferred=None if pref == "auto" else pref,
        )

    def build_presentation_backend(
        self,
        *,
        forced_mode: Optional[BackendMode] = None,
    ) -> Tuple[Optional[PresentationBackend], BackendChoice]:
        """Instantiate the best available PresentationBackend per fallback ladder."""
        if self._backend_override is not None and forced_mode is None:
            choice = BackendChoice(
                mode=self._backend_override.mode,
                reason="Using configured backend.",
                alternatives=(),
            )
            return self._backend_override, choice

        pref = (
            forced_mode.value
            if forced_mode is not None
            else ("outline_only" if self._safe_mode else str(self.settings.get("presentation.backend_order") or "auto"))
        )
        exclusions = (
            (BackendMode.COM_LIVE, BackendMode.COM_STILLS)
            if self._safe_mode and forced_mode is None
            else ()
        )
        choice = select_backend(
            self._environment,
            preference=pref,
            com_probe_ok=self._com_probe_ok,
            outline_available=True,
            exclusions=exclusions,
        )

        honour_timings = bool(self.settings.get("presentation.honour_timings"))
        presenter_view = bool(self.settings.get("presentation.show_presenter_view"))
        verified_caps = (
            to_capabilities(self._probe_report)
            if self._probe_report is not None
            else None
        )

        if choice.mode in (BackendMode.COM_LIVE, BackendMode.COM_STILLS):
            try:
                backend: PresentationBackend = ComPresentationBackend(
                    self._clock,
                    mode=choice.mode,
                    honour_timings=honour_timings,
                    show_presenter_view=presenter_view,
                    verified_capabilities=verified_caps,
                )
                return backend, choice
            except Exception as exc:
                logger.warning("COM backend init failed (%s), falling back to outline.", exc)
                return StdlibOutlineBackend(), BackendChoice(
                    mode=BackendMode.OUTLINE_ONLY,
                    reason=f"PowerPoint did not start ({exc}). The outline is shown instead.",
                    alternatives=(),
                )

        if choice.mode is BackendMode.LIBREOFFICE_PDF and self._pdf_renderer is not None and self._soffice_path:
            cache_dir = (
                self.projects.root / ".pw" / "cache"
                if self.projects.root is not None
                else self._paths.cache_dir
            )
            return (
                LibreOfficePdfBackend(
                    soffice_path=self._soffice_path,
                    cache_dir=cache_dir,
                    page_renderer=self._pdf_renderer,
                ),
                choice,
            )

        if choice.mode is BackendMode.OUTLINE_ONLY:
            try:
                import pptx as _pptx  # noqa: F401
                return OutlineBackend(), choice
            except ImportError:
                return StdlibOutlineBackend(), choice

        return None, choice

    # -- Project Lifecycle & Sample Project -------------------------------

    def recent_projects(self) -> list[RecentEntry]:
        return self.recents.entries()

    def lesson_previews(self, more: Sequence[RecentEntry] = ()) -> dict[str, LessonPreview]:
        """What Home shows of each recent lesson and of ``more``, read without opening them."""
        root = self.projects.root
        out: dict[str, LessonPreview] = {}
        for entry in (*self.recents.entries(), *more):
            if not entry.missing and entry.path not in out:
                is_open = root is not None and normalize_for_compare(entry.path) == normalize_for_compare(str(root))
                out[entry.path] = read_preview(Path(entry.path), slide=self._last_slide_seen if is_open else None)
        return out

    def remove_recent_project(self, path: str) -> None:
        self.recents.remove(path)

    def check_cloud_sync_warning(self, path: Path) -> Optional[str]:
        return detect_cloud_sync(path)

    def create_project(self, spec: ProjectSpec, *, lesson_template: str = "", topic: str = "") -> OpenResult:
        """Create and open a project, optionally filled from a lesson template (R3-1)."""
        notes: list[str] = []
        if lesson_template:
            # Prepared before anything is created, so a bad template leaves nothing half made.
            uses_code = workspace_type(spec.workspace_type).uses_code
            template = self.lesson_templates.get(lesson_template)
            if template is not None and uses_code and template.language:
                spec = replace(spec, language=template.language)
            for rel, text in self.lesson_templates.render(lesson_template, topic=topic, project_name=spec.name):
                if rel.startswith("notes/"):
                    notes.append(text.strip())
                elif uses_code:
                    self._template_starter = (rel.rsplit("/", 1)[-1], text)
        try:
            res = self.projects.create(spec)
        finally:
            self._template_starter = None
        if notes and self.projects.root is not None:
            # The Notes pane shows this one file, so all of the template's notes go there.
            atomic_write_text(self.projects.root / "notes" / "notes.md", "\n\n".join(notes) + "\n")
        self._after_project_activated()
        return res

    def set_breakpoints(self, key: str, lines: set[int]) -> None:
        """Remember a file's breakpoints, now and for the next time the project is opened."""
        self.lens.set_breakpoints(key, lines)
        self._save_breakpoints()

    def _save_breakpoints(self) -> None:
        root = self.projects.root
        if root is None or self.projects._read_only:
            return
        if not self.lens.has_breakpoints and not (root / ".pw" / "breakpoints.json").exists():
            return
        try:
            self.lens.save_breakpoints(root)
        except (OSError, AppError):
            logger.warning("Breakpoints could not be saved", exc_info=True)

    def open_project(self, root: Path) -> OpenResult:
        res = self.projects.open(root)
        self._after_project_activated()
        return res

    def create_or_open_sample_project(self, parent_dir: Optional[Path] = None) -> OpenResult:
        """Create (or reopen) a complete, runnable Sorting Lesson sample project."""
        # Keep template revisions side by side so an upgrade never overwrites a
        # teacher's edits in the sample project created by an earlier release.
        base_dir = parent_dir or (self._paths.data_dir / "samples" / "v3")
        base_dir.mkdir(parents=True, exist_ok=True)
        sample_root = base_dir / "Sorting_Algorithms_Lesson"
        deck_file = base_dir / "Sorting_Algorithms_Slides.pptx"

        if not deck_file.is_file():
            write_minimal_pptx(
                deck_file,
                deck_title="Sorting Algorithms — Live Lecture",
                bullet_builds=True,
                slides=[
                    (
                        "Sorting Algorithms & Time Complexity",
                        (
                            "Compare O(n^2) Bubble Sort against O(n log n) Quick Sort",
                            "Observe live execution and benchmark medians side by side",
                            "Use Spotlight (Ctrl+Shift+L) to guide student attention",
                        ),
                        "Welcome the class and introduce today's live benchmark goal.",
                    ),
                    (
                        "Bubble Sort Invariant",
                        (
                            "Adjacent inversions are swapped pass by pass",
                            "After pass i, the largest i+1 elements sit at the end",
                            "Early-exit flag detects an already-sorted array in O(n)",
                        ),
                        "Point out the inner loop bound n - 1 - i in bubble_sort.c.",
                    ),
                    (
                        "Divide & Conquer: Quick Sort",
                        (
                            "Partition elements around a pivot in O(n) linear scan",
                            "Recursively sort left and right sub-arrays",
                            "Average-case O(n log n), cache-friendly in-place swaps",
                        ),
                        "Switch to quick_sort.c or python_sort.py and run a live test.",
                    ),
                    (
                        "Measured time and growth",
                        (
                            "Wall-clock measurements include startup and I/O overhead",
                            "Always check output correctness before timing trials",
                            "Open Tools > Benchmark to compare C and Python on identical input",
                        ),
                        "Remind students: empirical runtime hints at scaling, not formal proof.",
                    ),
                ],
            )

        if (sample_root / JsonProjectRepository.MANIFEST_NAME).is_file():
            return self.open_project(sample_root)

        if sample_root.exists():
            shutil.rmtree(sample_root, ignore_errors=True)

        res = self.projects.create(
            ProjectSpec(
                name="Sorting_Algorithms_Lesson",
                location=str(base_dir),
                presentation_path=str(deck_file),
                presentation_mode="copy",
                workspace_type="code_and_presentation",
                language="c",
            )
        )
        root = self.projects.root
        assert root is not None

        bubble_c = (
            "#include <stdio.h>\n\n"
            "static void swap_int(int *a, int *b) {\n"
            "    int tmp = *a;\n"
            "    *a = *b;\n"
            "    *b = tmp;\n"
            "}\n\n"
            "void sort_array(int *arr, int n) {\n"
            "    for (int i = 0; i < n - 1; ++i) {\n"
            "        for (int j = 0; j < n - 1 - i; ++j) {\n"
            "            if (arr[j] > arr[j + 1]) {\n"
            "                swap_int(&arr[j], &arr[j + 1]);\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n\n"
            "int main(void) {\n"
            "    int data[] = {42, 17, 8, 99, 23, 4, 15, 16};\n"
            "    int n = (int)(sizeof(data) / sizeof(data[0]));\n"
            "    sort_array(data, n);\n"
            "    for (int i = 0; i < n; ++i) {\n"
            '        printf("%d%s", data[i], (i + 1 == n) ? "\\n" : " ");\n'
            "    }\n"
            "    return 0;\n"
            "}\n"
        )
        py_sort = (
            "def sort_array(values: list[int]) -> list[int]:\n"
            "    return sorted(values)\n\n\n"
            "def main() -> None:\n"
            "    data = [42, 17, 8, 99, 23, 4, 15, 16]\n"
            "    ordered = sort_array(data)\n"
            '    print(" ".join(str(x) for x in ordered))\n\n\n'
            'if __name__ == "__main__":\n'
            "    main()\n"
        )
        ref_c = (
            "#include <stdbool.h>\n"
            "#include <stdio.h>\n\n"
            "static void swap_int(int *a, int *b) {\n"
            "    int tmp = *a;\n"
            "    *a = *b;\n"
            "    *b = tmp;\n"
            "}\n\n"
            "void sort_array(int *arr, int n) {\n"
            "    for (int i = 0; i < n - 1; ++i) {\n"
            "        bool swapped = false;\n"
            "        for (int j = 0; j < n - 1 - i; ++j) {\n"
            "            if (arr[j] > arr[j + 1]) {\n"
            "                swap_int(&arr[j], &arr[j + 1]);\n"
            "                swapped = true;\n"
            "            }\n"
            "        }\n"
            "        if (!swapped) {\n"
            "            break;\n"
            "        }\n"
            "    }\n"
            "}\n"
        )
        notes_md = (
            "# Lecture Notes — Sorting and timing\n\n"
            "1. Walk through Slides 1–2 and highlight the loop invariant.\n"
            "2. Run `src/main.c` (`Ctrl+F5`) and inspect output in **Terminal**.\n"
            "3. Compare `src/main.c` against `references/sort_ref.c` in **Problems** (notice the early-exit `swapped` flag).\n"
            "4. Run **Tools > Benchmark** comparing `src/main.c` and `src/sort_demo.py`.\n"
        )

        store = AtomicFileStore(root, backup_dir=".pw/backups")
        store.write_text("src/main.c", bubble_c)
        store.write_text("src/sort_demo.py", py_sort)
        store.write_text("notes/notes.md", notes_md)

        ref_staging = base_dir / "sort_ref.c"
        atomic_write_text(ref_staging, ref_c)
        self.projects.attach_reference(ref_staging, copy=True)

        self._after_project_activated()
        self.open_file("src/main.c")
        self.open_file("src/sort_demo.py", activate=False)
        return res

    def _after_project_activated(self) -> None:
        root = self.projects.root
        manifest = self.projects.manifest
        if root is None or manifest is None:
            return

        self.settings.attach_project(self.projects.settings_port())
        self.language_services.set_root(root)
        self.ai_studio.bind_project(root)
        if self._autosave is not None:
            # Timers of the previous project's autosave would otherwise write the new
            # project's buffers into the old project's files (cross-project overwrite).
            self._autosave.dispose()
            self._autosave = None
        self._buffers.clear()
        self._buffer_epoch += 1
        self.invalidate_runnable_files()
        self.tabs = TabController()
        self.diagnostics = DiagnosticStore()
        self._load_diagnostic_marks(root)
        self.lens.clear()
        self.lens.load_breakpoints(root)
        self._last_slide_seen = None
        self.references = ReferenceStore()
        self.completion_engine = CompletionEngine(self.references)
        self.suggestions = SuggestionMachine(self.completion_engine)
        self.checkpoints.clear_run_history()

        # Bind AutosaveService
        store = AtomicFileStore(root, backup_dir=".pw/backups")
        journal = self.projects.journal
        if journal is not None and not self.projects._read_only:
            class _Provider:
                def __init__(self, outer: WorkspaceController) -> None:
                    self._outer = outer

                def get(self, rel_path: str) -> Tuple[str, int]:
                    buf = self._outer._buffers.get(rel_path)
                    if buf is not None:
                        return (buf.text, buf.revision)
                    if store.exists(rel_path):
                        return (store.read_text(rel_path), 0)
                    return ("", 0)

            class _Writer:
                def write(self, rel_path: str, text: str) -> None:
                    store.write_text(rel_path, text, keep_backup=True)

            self._autosave = AutosaveService(
                journal=journal,
                writer=_Writer(),
                provider=_Provider(self),
                scheduler=self._scheduler,
                clock=self._clock,
                publisher=self.bus,
                project_view=lambda state, count: self.projects.view_state(
                    save_state=state,
                    dirty_count=count,
                ),
                snapshot_debounce_s=float(self.settings.get("editor.recovery_debounce_s")),
                file_interval_s=float(self.settings.get("editor.autosave_interval_s")),
                file_autosave=True,
            )
        else:
            self._autosave = None

        # Index attached references
        for ref in manifest.references:
            ref_path = Path(ref.path) if ref.link and Path(ref.path).is_absolute() else (root / ref.path)
            if ref_path.is_file():
                lang = ref.language or ("python" if ref_path.suffix.lower() == ".py" else "c")
                lang = "c" if lang.lower() in ("cpp", "c++", "cxx", "cc") else lang
                if lang in ("c", "python"):
                    try:
                        self.references.add(ref_path, lang)
                    except ValidationError as exc:
                        logger.warning("Skipping reference %s: %s", ref_path, exc)

        # Restore open tabs or open starter files in src/
        opened_any = False
        open_list = manifest.files.open if isinstance(manifest.files.open, list) else []
        active_rel = manifest.files.active
        for rel in open_list:
            try:
                if store.exists(rel):
                    self.open_file(rel, activate=(rel == active_rel))
                    opened_any = True
            except ValidationError:
                continue
        if not opened_any:
            src_dir = root / "src"
            if src_dir.is_dir():
                for item in sorted(src_dir.iterdir()):
                    if item.is_file() and item.suffix.lower() in (*RUNNABLE_SUFFIXES, ".h", ".hpp"):
                        rel = to_project_relative(root, item)
                        self.open_file(rel, activate=not opened_any)
                        opened_any = True

        # Open presentation if attached, then resume at the slide the talk was left on.
        # PowerPoint opens the deck in the background (the window stays responsive); the
        # resume and the cue reload run once the slides are ready (cues stay unloaded until
        # then, so neither the open nor the resume can fire one).

        def _after_deck(opened_root: Path = root) -> None:
            if self.projects.root != opened_root:
                return  # a different project was opened meanwhile
            self._resume_last_slide(manifest)
            self.cues.reload()  # P1-1: after resume, so opening a project never fires a cue

        self._load_attached_presentation(then=_after_deck)
        self._publish_editor_and_problems()

    def _load_attached_presentation(
        self,
        *,
        forced_mode: Optional[BackendMode] = None,
        then: Optional[Callable[[], None]] = None,
    ) -> None:
        """Open the project's attached deck. With ``then``, a slow backend (real PowerPoint)
        opens in the background and ``then`` runs once the deck is ready or has failed;
        without it the open is synchronous, as before."""
        root = self.projects.root
        manifest = self.projects.manifest
        if root is None or manifest is None or manifest.presentation is None:
            self.presentation.close_deck()
            if then is not None:
                then()
            return
        pres = manifest.presentation
        deck_path = Path(pres.path) if pres.mode == "link" else (root / pres.path)
        if not deck_path.is_file():
            self.presentation.close_deck()
            if then is not None:
                then()
            return
        backend, _choice = self.build_presentation_backend(forced_mode=forced_mode)
        self.presentation.set_backend(backend)
        self._sync_presentation_settings()
        cache_dir = root / ".pw" / "cache"

        def finish(st: PresentationViewState) -> None:
            self._finish_attached_open(st, backend, deck_path, cache_dir, forced_mode)
            if then is not None:
                then()

        if then is not None and getattr(backend, "opens_slowly", False):
            self.presentation.open_deck_in_background(deck_path, cache_dir=cache_dir, on_done=finish)
            return
        finish(self.presentation.open_deck(deck_path, cache_dir=cache_dir))

    def _finish_attached_open(
        self,
        st: PresentationViewState,
        backend: Optional[PresentationBackend],
        deck_path: Path,
        cache_dir: Path,
        forced_mode: Optional[BackendMode],
    ) -> None:
        """Retry a cold PowerPoint once, then fall back to Outline mode if the open failed."""
        if st.session_state is not SessionState.ERROR and self.deck_open_problem is not None:
            self._set_deck_open_problem(None)  # v2x-claude A13: opened fine now, no stale banner
        if (
            st.session_state is SessionState.ERROR
            and st.error is not None
            and st.error.code in _TRANSIENT_COM_OPEN_ERRORS
            and backend is not None
            and backend.mode in (BackendMode.COM_LIVE, BackendMode.COM_STILLS)
        ):
            # A cold or busy PowerPoint (first launch, a startup dialog, an update) can miss
            # the open deadline once; a fresh worker usually succeeds before Outline is needed.
            logger.info("PowerPoint open hit %s; retrying once with a fresh instance.", st.error.code)
            backend, _choice = self.build_presentation_backend(forced_mode=backend.mode)
            # set_backend shuts the stuck backend down and reopens the same deck on the new one.
            self.presentation.set_backend(backend)
            self._sync_presentation_settings()
            st = self.presentation.view_state()
        if (
            forced_mode is None
            and st.session_state is SessionState.ERROR
            and backend is not None
            and backend.mode is not BackendMode.OUTLINE_ONLY
        ):
            if st.error is not None:
                # Keep the real cause (ACCESS_DENIED, elevation...) for Preflight's diagnosis.
                self.record_error_code(st.error.code)
            full = str(deck_path.resolve())
            logger.warning(  # v2x-claude A13: the full path and HRESULT, not just the name
                "Primary presentation backend %s failed to open %s (%s: %s); falling back to Outline mode.",
                backend.mode,
                full,
                st.error.code if st.error is not None else "?",
                (st.error.detail or st.error.safe_message) if st.error is not None else "",
            )
            fallback_backend, _ = self.build_presentation_backend(
                forced_mode=BackendMode.OUTLINE_ONLY
            )
            self.presentation.set_backend(fallback_backend)
            self.presentation.open_deck(deck_path, cache_dir=cache_dir)
            if st.error is not None:
                self._set_deck_open_problem(DeckOpenProblem(st.error, full, BackendMode.OUTLINE_ONLY))

    # -- v2x-claude A13: say why PowerPoint isn't showing the deck, and offer the fix
    deck_open_problem: Optional["DeckOpenProblem"] = None

    def _set_deck_open_problem(self, problem: Optional["DeckOpenProblem"]) -> None:
        self.deck_open_problem = problem
        self.bus.publish(problem if problem is not None else DeckOpenProblem())

    def retry_powerpoint(self) -> None:
        """"Try PowerPoint again" after a fall back (the deck reopens on a fresh instance)."""
        self._set_deck_open_problem(None)
        self.switch_presentation_mode(BackendMode.COM_LIVE)

    def unblock_deck(self) -> bool:
        """Remove the Mark of the Web from the deck (only on the lecturer's click), then retry."""
        from infrastructure.powerpoint.open_diagnosis import unblock

        problem = self.deck_open_problem
        if problem is None or not problem.path:
            return False
        if not unblock(Path(problem.path)):
            return False
        self.retry_powerpoint()
        return True

    def switch_presentation_mode(self, mode: BackendMode) -> None:
        """Switch active presentation backend to a user-chosen mode (e.g. COM_STILLS or OUTLINE_ONLY)."""
        backend, _choice = self.build_presentation_backend(forced_mode=mode)
        self.presentation.set_backend(backend)

    def fallback_from_com_error(self) -> BackendMode:
        """P1-7: one-click recovery from COM_ACCESS_DENIED to a backend that needs no automation."""
        mode = fallback_mode_after_com_failure(self._environment)
        if mode is BackendMode.LIBREOFFICE_PDF and (self._pdf_renderer is None or not self._soffice_path):
            mode = BackendMode.OUTLINE_ONLY  # PDF stills need both soffice and a page renderer
        self.switch_presentation_mode(mode)
        return mode

    def diagnose_powerpoint(self, elevation: Optional[ElevationFacts] = None) -> PowerPointDiagnosis:
        """P1-7: tell 'not installed' apart from 'blocked by elevation' (used by Preflight)."""
        facts = elevation if elevation is not None else probe_elevation()
        err = self.presentation.view_state().error
        last_code = err.code if err is not None else ""
        if not last_code and self._recent_error_codes:
            last_code = self._recent_error_codes[-1]
        return diagnose_powerpoint(
            installed=self._environment.powerpoint.found,
            last_error_code=last_code,
            probe_ok=self._com_probe_ok,
            app_elevated=facts.app_elevated,
            powerpoint_elevated=facts.powerpoint_elevated,
        )

    # -- Diagnostic marks & recent-slide memory (persisted per project) -----

    _MARKS_FILE = "diagnostic_marks.json"

    def _load_diagnostic_marks(self, root: Path) -> None:
        path = root / ".pw" / self._MARKS_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError, RecursionError) as exc:
            logger.warning("Ignoring unreadable diagnostic marks: %s", exc)
            return
        marks = data.get("marks") if isinstance(data, dict) else None
        if isinstance(marks, list):
            self.diagnostics.import_marks([m for m in marks if isinstance(m, dict)])

    def _save_diagnostic_marks(self) -> None:
        root = self.projects.root
        if root is None or self.projects.read_only:
            return
        try:
            payload = {"version": 1, "marks": self.diagnostics.export_marks()}
            atomic_write_text(root / ".pw" / self._MARKS_FILE, json.dumps(payload, indent=2) + chr(10))
        except OSError as exc:
            logger.warning("Could not save diagnostic marks: %s", exc)

    def dismiss_problem(self, item_id: str) -> None:
        if self.diagnostics.dismiss(item_id):
            self._save_diagnostic_marks()
        self._publish_editor_and_problems()

    def mark_problem_intentional(self, item_id: str) -> None:
        if self.diagnostics.mark_intentional(item_id):
            self._save_diagnostic_marks()
        self._publish_editor_and_problems()

    def restore_problem(self, item_id: str) -> None:
        if self.diagnostics.restore(item_id):
            self._save_diagnostic_marks()
        self._publish_editor_and_problems()

    def _remember_slide(self, slide: int) -> None:
        if self.projects.root is not None and int(slide) >= 1:
            self._last_slide_seen = int(slide)

    def _persist_last_slide(self) -> None:
        """Save where the talk was left: the slide, and the code tabs that were open."""
        manifest = self.projects.manifest
        root = self.projects.root
        if manifest is None or root is None or self.projects.read_only:
            return
        changed = False
        slide = self._last_slide_seen
        if slide is not None and manifest.ui.last_slide != slide:
            manifest.ui.last_slide = slide
            changed = True
        store = AtomicFileStore(root)
        open_tabs: list[str] = []
        for key in self.tabs.order:
            try:
                if _is_safe_project_relative(key) and store.exists(key):
                    open_tabs.append(key)
            except Exception:
                continue  # an untitled, reference or other non-file tab
        active = self.tabs.active if self.tabs.active in open_tabs else (open_tabs[0] if open_tabs else None)
        if open_tabs and (manifest.files.open != open_tabs or manifest.files.active != active):
            manifest.files.open = open_tabs
            manifest.files.active = active
            changed = True
        if not changed:
            return
        try:
            self.projects._save_current_manifest()
        except Exception as exc:
            logger.warning("Could not save the last slide and open tabs: %s", exc)

    def _resume_last_slide(self, manifest) -> None:
        slide = getattr(getattr(manifest, "ui", None), "last_slide", None)
        if not isinstance(slide, int) or slide <= 1:
            return
        st = self.presentation.view_state()
        if st.slide_count >= slide:
            try:
                self.presentation.goto_slide(slide)
            except Exception as exc:
                logger.debug("Could not resume at slide %s: %s", slide, exc)

    def close_project(self) -> None:
        """Flush snapshots, stop running processes/shows, and close the active project."""
        self.stop_session_recording()
        self.recorder = None  # P3-22: never record into the closed project's file
        self.polls.end()
        if self.share.active:
            self.share.stop("Classroom Share stopped because the project closed.")
        self._persist_last_slide()
        self._save_breakpoints()
        self.lens.clear()  # a trace belongs to the project it was recorded in
        self.lens.clear_breakpoints()
        if self.execution.view_state().state in (RunState.COMPILING, RunState.RUNNING):
            self.execution.stop()
        self.presentation.close_deck()
        self.ai_studio.bind_project(None)
        self.language_services.set_root(None)
        self.settings.attach_project(None)
        if self._autosave is not None:
            self._autosave.dispose()
        self._cancel_analysis_timer()
        self.projects.close()
        self.cues.reload()
        self._buffers.clear()
        self._buffer_epoch += 1
        self._autosave = None
        self.invalidate_runnable_files()
        self.tabs = TabController()
        self.diagnostics = DiagnosticStore()
        self.references = ReferenceStore()
        self._publish_editor_and_problems()

    # -- Files, Buffers, Editor, Suggestions, Diagnostics -----------------

    def language_registry(self) -> LanguageRegistry:
        return self.extensions.build_language_registry()

    def language_for_path(self, path: str) -> Optional[LanguageProfile]:
        return self.extensions.language_for_path(path)

    def open_file(self, rel_or_abs: str, *, read_only: Optional[bool] = None, activate: bool = True) -> str:
        """Open a project or linked reference file into a tab and return its tab key."""
        root = self.projects.root
        if root is None:
            raise ValidationError("NO_PROJECT_OPEN", "Open a project first.")
        p = Path(rel_or_abs)
        is_ref_ro = False
        if p.is_absolute():
            try:
                key = to_project_relative(root, p)
                full_path = resolve_inside(root, key)
            except ValidationError:
                key = str(p.resolve())
                full_path = p.resolve()
                is_ref_ro = True
        else:
            key = rel_or_abs.replace("\\", "/")
            full_path = resolve_inside(root, key)

        if key.startswith("references/"):
            is_ref_ro = True
        ro = bool(is_ref_ro or self.projects._read_only) if read_only is None else bool(read_only)

        if key not in self._buffers:
            if not full_path.is_file():
                raise ValidationError("FILE_NOT_FOUND", f"File '{full_path.name}' was not found.")
            text = _read_source_text(full_path)
            prof = self.language_for_path(key)
            self._buffers[key] = _MemBuffer(
                text=text,
                revision=0,
                read_only=ro,
                language=prof.id if prof is not None else "",
            )

        self.tabs.open(key, read_only=ro, activate=activate)
        if activate:
            self._look_for_runtime(key)
            self.analyze_buffer(key)
        self._publish_editor_and_problems()
        return key

    def create_source_file(self, filename: str, *, template_lang: Optional[str] = None) -> str:
        """Create a new source file inside src/, populate starter template, and open it."""
        root, _ = self.projects._require_writable()
        safe_name = validate_name(filename, what="source filename")
        rel = f"src/{safe_name}"
        dest = resolve_inside(root, rel)
        if dest.exists():
            raise ValidationError("FILE_EXISTS", f"'{safe_name}' already exists in src/.")
        prof = (
            self.language_registry().get(template_lang)
            if template_lang
            else self.language_for_path(safe_name)
        )
        initial = prof.templates.get("main", "") if prof is not None else ""
        if prof is not None and prof.id == "java":  # Java wants the class named after its file
            initial = initial.replace("class Main", f"class {Path(safe_name).stem}")
        store = AtomicFileStore(root, backup_dir=".pw/backups")
        store.write_text(rel, initial)
        return self.open_file(rel, read_only=False, activate=True)

    def copy_reference_to_project(self, ref_key: str, new_filename: Optional[str] = None) -> str:
        """Explicitly copy a read-only reference file into src/ as a writable file (R-046)."""
        root, _ = self.projects._require_writable()
        buf = self._buffers.get(ref_key)
        if buf is not None:
            content = buf.text
        else:
            p = Path(ref_key) if Path(ref_key).is_absolute() else resolve_inside(root, ref_key)
            content = p.read_text(encoding="utf-8", errors="replace")
        base_name = new_filename or f"editable_{Path(ref_key).name}"
        safe_name = validate_name(base_name, what="filename")
        rel = f"src/{safe_name}"
        idx = 2
        while resolve_inside(root, rel).exists():
            stem = Path(safe_name).stem
            suf = Path(safe_name).suffix
            rel = f"src/{stem}_{idx}{suf}"
            idx += 1
        AtomicFileStore(root, backup_dir=".pw/backups").write_text(rel, content)
        return self.open_file(rel, read_only=False, activate=True)

    def replace_buffer_text(self, key: str, text: str) -> None:
        """Replace a buffer from outside the editor (undo-trash, recovery) and force the
        editor view to reload it even though the active path did not change."""
        buf = self._buffers.get(key)
        if buf is None or buf.read_only:
            return
        self._buffer_epoch += 1
        self.update_buffer(key, text)

    @property
    def config_dir(self) -> Path:
        """Per-user configuration folder (settings, window placement)."""
        return self._paths.config_dir

    def move_tab(self, key: str, new_index: int) -> None:
        """Keep the controller's tab order in step with a tab dragged in the tab bar."""
        if key in self.tabs.order:
            self.tabs.move(key, new_index)

    def buffer_text(self, key: str) -> str:
        buf = self._buffers.get(key)
        return buf.text if buf is not None else ""

    def is_buffer_read_only(self, key: str) -> bool:
        buf = self._buffers.get(key)
        return True if buf is None else buf.read_only

    def _cancel_analysis_timer(self, key: Optional[str] = None) -> None:
        if key is None:
            for handle in self._analysis_timers.values():
                try:
                    handle.cancel()
                except Exception:
                    pass
            self._analysis_timers.clear()
            return
        handle = self._analysis_timers.pop(key, None)
        if handle is not None:
            try:
                handle.cancel()
            except Exception:
                pass

    def _schedule_live_analysis(self, key: str) -> None:
        self._cancel_analysis_timer(key)
        holder: list[TimerHandle] = []

        def _run_debounced() -> None:
            if holder and self._analysis_timers.get(key) is holder[0]:
                self._analysis_timers.pop(key, None)
            if key not in self._buffers:
                return
            self.analyze_buffer(key)
            # Both: the editor state carries diagnostics_summary, which this analysis changed.
            self._publish_editor_and_problems()

        handle = self._scheduler.call_later(LIVE_ANALYSIS_DEBOUNCE_S, _run_debounced)
        holder.append(handle)
        self._analysis_timers[key] = handle

    def update_buffer(
        self,
        key: str,
        text: str,
        *,
        caret: Optional[Caret] = None,
        selection: Optional[Selection] = None,
    ) -> None:
        """Update in-memory buffer text, notify autosave & suggestion token, and debounce live analysis."""
        buf = self._buffers.get(key)
        if buf is None or buf.read_only:
            return
        if caret is not None:
            self._caret = caret
        self._selection = selection
        changed = buf.text != text
        if changed:
            if self.recorder is not None:
                self.recorder.on_buffer_change(key, buf.text, text)  # P3-22 (in-memory only)
            buf.text = text
            buf.revision += 1
            self.tabs.set_dirty(key, True)
            if self._autosave is not None:
                self._autosave.buffer_changed(key, buf.revision)
        self.suggestions.notify(self._editor_snapshot(key))
        self._publish_editor_only()
        if changed:
            self._schedule_live_analysis(key)

    def update_caret_and_selection(
        self,
        key: str,
        caret: Caret,
        selection: Optional[Selection],
    ) -> None:
        self._caret = caret
        self._selection = selection
        if key in self._buffers:
            self.suggestions.notify(self._editor_snapshot(key))
        self._publish_editor_only()

    def save_active_file(self) -> bool:
        active = self.tabs.active
        if active is None:
            return False
        return self.save_file(active)

    def flush_recovery_snapshots(self) -> Optional[bool]:
        """Copy every unsaved buffer to the recovery folder now, skipping the autosave wait.

        Used by the crash handler so its message can say truthfully what was kept. Returns
        True when the copy was made, False when it failed, and None when no project is open.
        """
        if self._autosave is None:
            return None
        try:
            self._autosave.flush_snapshots()
            return True
        except Exception:
            logger.exception("Could not copy unsaved work to the recovery folder")
            return False

    def save_file(self, key: str) -> bool:
        root = self.projects.root
        buf = self._buffers.get(key)
        if root is None or buf is None or buf.read_only:
            return False
        if self._autosave is not None:
            ok = self._autosave.save(key)
        else:
            AtomicFileStore(root, backup_dir=".pw/backups").write_text(key, buf.text, keep_backup=True)
            ok = True
        if ok:
            self.tabs.set_dirty(key, False)
            self._publish_editor_and_problems()
        return ok

    def last_save_error(self) -> str:
        """Plain words for the latest failed save ('' when the last save worked)."""
        err = self._autosave.last_error if self._autosave is not None else None
        return str(err) if err is not None else ""

    def save_all(self) -> bool:
        if self._autosave is not None:
            ok = self._autosave.save_all()
            if ok:
                for key in self.tabs.order:
                    self.tabs.set_dirty(key, False)
            self._publish_editor_and_problems()
            return ok
        for key in list(self.tabs.order):
            if self.tabs.is_dirty(key):
                self.save_file(key)
        return True

    def close_tab(self, key: str) -> Optional[str]:
        self._cancel_analysis_timer(key)
        nxt = self.tabs.close(key)
        self._buffers.pop(key, None)
        if self._autosave is not None:
            # A closed (or trashed) buffer must never be autosaved again; otherwise the
            # 30 s file timer recreates a deleted file as an empty one.
            self._autosave.discard_file(key)
        self.diagnostics.clear_source(f"live:{key}")
        self.diagnostics.clear_source(f"ref:{key}")
        self.diagnostics.clear_source(f"ext:{key}")
        self.diagnostics.clear_source(f"lsp:{key}")  # P3-28
        try:
            self.language_services.close(key)
        except Exception as exc:
            logger.debug("Language services close ignored: %s", exc)
        self._publish_editor_and_problems()
        return nxt

    def on_editor_tab_key(self, *, ime_active: bool = False) -> Optional[TabOutcome]:
        active = self.tabs.active
        if active is None or active not in self._buffers:
            return None
        snap = self._editor_snapshot(active, ime_active=ime_active)
        outcome = self.suggestions.on_tab(snap)
        self._publish_editor_only()
        return outcome

    def dismiss_suggestion(self) -> bool:
        consumed = self.suggestions.on_escape()
        if consumed:
            self._publish_editor_only()
        return consumed

    def set_show_reference_differences(self, show: bool) -> None:
        self._show_ref_differences = bool(show)
        if self.tabs.active:
            self.analyze_buffer(self.tabs.active)
        self._publish_editor_and_problems()

    def analyze_buffer(self, key: str) -> None:
        """Run incomplete-code heuristics, Python AST syntax check, extension hints, and reference compare."""
        self._cancel_analysis_timer(key)
        buf = self._buffers.get(key)
        if buf is None:
            return
        lang = buf.language or ("python" if key.lower().endswith(".py") else "c")
        live_items: list[ProblemItem] = []
        if len(buf.text) > LIVE_ANALYSIS_MAX_CHARS:
            # A data dump or generated file: parsing it on every keystroke froze the window
            # for minutes (5 MB file, hardening sweep 2026-12-10). Running it still reports errors.
            for source in ("live", "ext", "ref"):
                self.diagnostics.clear_source(f"{source}:{key}")
            return
        if lang in ("c", "cpp", "python"):
            live_items.extend(find_incomplete(buf.text, "python" if lang == "python" else "c", file=key))
            if lang == "python":
                live_items.extend(python_syntax_errors(buf.text, file=key))
        self.diagnostics.set_source(f"live:{key}", live_items)

        ext_items = self.extensions.evaluate_diagnostics(buf.text, lang, file=key)
        self.diagnostics.set_source(f"ext:{key}", ext_items)

        if lang in ("c", "cpp", "python") and self._show_ref_differences and not buf.read_only:
            refs = [r for r in self.references.all() if r.language == ("python" if lang == "python" else "c")]
            ref_items: list[ProblemItem] = []
            for ref in refs:
                ref_items.extend(
                    compare_with_reference(
                        buf.text,
                        key,
                        ref,
                        id_prefix=f"ref:{key}:{Path(ref.path).name}",
                    )
                )
            self.diagnostics.set_source(f"ref:{key}", ref_items)
        else:
            self.diagnostics.clear_source(f"ref:{key}")
        self.language_services.on_buffer(key, buf.text, lang)  # P3-28 (no-op unless opted in)

    def attach_reference_file(self, path: Path, *, copy: bool = True) -> None:
        ref = self.projects.attach_reference(path, copy=copy)
        root = self.projects.root
        assert root is not None
        ref_path = Path(ref.path) if ref.link and Path(ref.path).is_absolute() else (root / ref.path)
        lang = ref.language or ("python" if ref_path.suffix.lower() == ".py" else "c")
        lang = "c" if lang.lower() in ("cpp", "c++", "cxx", "cc") else lang
        if lang in ("c", "python") and ref_path.is_file():
            self.references.add(ref_path, lang)
        if self.tabs.active:
            self.analyze_buffer(self.tabs.active)
        self._publish_editor_and_problems()

    def attach_presentation_file(self, path: Path, *, mode: Optional[str] = None) -> None:
        chosen_mode = mode or str(self.settings.get("presentation.link_or_copy") or "link")
        self.projects.attach_presentation(path, chosen_mode)
        self._load_attached_presentation()

    def ai_studio_settings(self) -> StudioSettings:
        """Build a StudioSettings snapshot from the current SettingsStore."""
        try:
            band = LearnerBand(str(self.settings.get("ai_studio.learner_band") or "novice"))
        except ValueError:
            band = LearnerBand.NOVICE
        try:
            mode = TeachingMode(str(self.settings.get("ai_studio.teaching_mode") or "intuition_first"))
        except ValueError:
            mode = TeachingMode.INTUITION_FIRST
        model = str(self.settings.get("ai_studio.model") or "").strip()
        if looks_like_api_key(model):
            # a key typed into the model field sits in settings.json as plain text: remove it
            self.settings.set("ai_studio.model", "")
            model = ""
        return StudioSettings(
            audience=str(self.settings.get("ai_studio.audience") or "First-year university students"),
            class_notes=str(self.settings.get("ai_studio.class_notes") or ""),
            learner_band=band,
            teaching_mode=mode,
            duration_min=int(self.settings.get("ai_studio.duration_min") or 50),
            design_theme=str(self.settings.get("ai_studio.deck_theme") or "studio_light"),
            technical_depth=str(self.settings.get("ai_studio.technical_depth") or "balanced"),
            tone=str(self.settings.get("ai_studio.tone") or "clear_academic"),
            interactivity_level=str(self.settings.get("ai_studio.interactivity_level") or "high"),
            presentation_style=str(self.settings.get("ai_studio.presentation_style") or "auto"),
            **{name: str(self.settings.get(f"ai_studio.{name}") or "") for name in OWN_WORDS},
            provider_id=str(self.settings.get("ai_studio.provider") or "local_offline"),
            model_id=model,
            endpoint=str(self.settings.get("ai_studio.endpoint") or ""),
            image_provider=str(self.settings.get("ai_studio.image_provider") or "same_as_text"),
            image_fallback=str(self.settings.get("ai_studio.image_fallback") or "none"),
            fallback_provider=str(self.settings.get("ai_studio.fallback_provider") or "none"),
            allow_external_research=bool(self.settings.get("ai_studio.allow_external_research")),
            allow_external_transmission=bool(self.settings.get("ai_studio.allow_external_transmission")),
        )

    def ai_studio_export_whiteboard(self, diagram: Any, overwrite_confirmed: bool) -> Path:
        """Write an AI Studio DiagramSpec to whiteboards/ai_studio_diagram.board.json."""
        root = self.projects.root
        if root is None:
            raise ValidationError("NO_PROJECT_OPEN", "Open a project first.")
        return export_diagram_to_whiteboard(
            diagram,
            root / "whiteboards" / "ai_studio_diagram.board.json",
            overwrite_confirmed=overwrite_confirmed,
        )

    def ai_studio_start_poll(self, poll_spec: Any) -> None:
        """Launch an AI Studio PollSpec on the existing Classroom Share PollService."""
        self.polls.start(poll_spec.question, kind=poll_spec.kind, options=tuple(poll_spec.options))

    def pending_recovery_paths(self) -> list[str]:
        """Return project-relative paths with pending crash recovery snapshots."""
        if self.projects.root is None or self.projects.journal is None:
            return []
        return self.projects.recover("review")

    def recovery_diff_for(self, rel_path: str) -> str:
        """v2x-claude A14: what restoring ``rel_path`` would change (disk vs recovered copy)."""
        from application.recovery_diff import recovery_diff

        journal, root = self.projects.journal, self.projects.root
        entry = journal.latest(rel_path) if journal is not None else None
        if entry is None or root is None:
            return "No recovered copy of this file."
        try:
            recovered = journal.read_snapshot(entry)
        except Exception:
            logger.warning("Could not read the recovered copy of %s", rel_path, exc_info=True)
            return "The recovered copy could not be read."
        target = root / rel_path
        disk = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else None
        return recovery_diff(rel_path, disk, recovered)

    def pending_recovery_candidates(self) -> list[Any]:
        """Return pending crash recovery candidates with direction and snapshot metadata."""
        if self.projects.root is None or self.projects.journal is None:
            return []
        return self.projects.pending_recovery_candidates()

    def recover_project(self, choice: str, only: Optional[Collection[str]] = None) -> list[str]:
        """Execute crash recovery ('restore_all' or 'discard') and reload open buffers."""
        restored = self.projects.recover(choice, only=only)
        if choice == "restore_all" and self.projects.root is not None:
            root = self.projects.root
            self._buffer_epoch += 1
            for rel in restored:
                full = resolve_inside(root, rel)
                if full.is_file() and rel in self._buffers:
                    self._buffers[rel].text = full.read_text(encoding="utf-8", errors="replace")
                    self._buffers[rel].revision += 1
                    self.tabs.set_dirty(rel, False)
                    self.analyze_buffer(rel)
            self._publish_editor_and_problems()
        return restored

    def reference_sources(self) -> list[Tuple[str, str]]:
        """Return (display_name, text) pairs for all attached reference files."""
        out: list[Tuple[str, str]] = []
        for ref in self.references.all():
            p = Path(ref.path)
            if p.is_file():
                out.append((p.name, p.read_text(encoding="utf-8", errors="replace")))
        return out

    def toolchain_choices(self) -> Tuple[list[Tuple[str, str]], list[Tuple[str, str]]]:
        """Return (python_options, compiler_options) as (label, setting_value) pairs."""
        def automatic(best: str) -> list[Tuple[str, str]]:
            return [(f"Automatic ({best})" if best else "Automatic", "auto")]

        py = self.detector.pick_python(self._interpreters, preferred=None)
        cc = self.detector.pick_compiler(self._compilers, preferred=None)
        py_opts = automatic(py.version if py is not None else "")
        for interp in self._interpreters:
            py_opts.append((f"Python {interp.version}, {interp.path}", str(interp.path)))
        cc_opts = automatic(f"{cc.kind.upper()} {plain_version(cc.version)}" if cc is not None else "")
        for comp in self._compilers:
            cc_opts.append((f"{comp.kind.upper()} {plain_version(comp.version)}, {comp.path}", str(comp.path)))
        return py_opts, cc_opts

    # -- Notes, Whiteboard, Images, Archive, Find-in-Project --------------

    def load_notes(self) -> str:
        root = self.projects.root
        if root is None:
            return ""
        notes_file = root / "notes" / "notes.md"
        if notes_file.is_file():
            return notes_file.read_text(encoding="utf-8", errors="replace")
        return ""

    def save_notes(self, markdown_text: str) -> None:
        root = self.projects.root
        if root is None or self.projects._read_only:
            return
        notes_file = root / "notes" / "notes.md"
        if notes_file.is_file():
            try:
                if notes_file.read_text(encoding="utf-8", errors="replace") == markdown_text:
                    return
            except OSError:
                pass
        elif not markdown_text:
            return
        AtomicFileStore(root, backup_dir=".pw/backups").write_text("notes/notes.md", markdown_text)

    def load_whiteboard(self) -> WhiteboardDoc:
        root = self.projects.root
        if root is None:
            return WhiteboardDoc()
        board_file = root / ".pw" / "whiteboard.json"
        if board_file.is_file():
            try:
                return load_board(board_file)
            except Exception as exc:
                logger.warning("Could not load whiteboard.json: %s", exc)
        return WhiteboardDoc()

    # -- Session replay (P3-22) ----------------------------------------------

    def timeline_store(self):
        """The project's ``.pw/session_timeline.jsonl`` store, or None without a project."""
        from infrastructure.persistence.timeline_store import JsonlTimelineStore

        root = self.projects.root
        return None if root is None else JsonlTimelineStore(root / ".pw" / "session_timeline.jsonl")

    def start_session_recording(self) -> str:
        if self.recorder is not None and self.recorder.state is not RecorderState.OFF:
            return self.recorder.session_id
        store = self.timeline_store()
        if store is None or self.projects._read_only:
            raise ValidationError("NO_PROJECT", "Open a writable project to record a session.")
        self.recorder = SessionRecorder(store, self._clock, self._scheduler, self.bus.publish)
        buffers = {k: b.text for k, b in self._buffers.items() if not b.read_only}
        sid = self.recorder.start(buffers)
        st = self.presentation.view_state()
        if st.slide_index:
            self.recorder.on_slide(st.slide_index, self._slide_title(st))
        return sid

    def write_text_file(self, path: str, text: str) -> None:
        """Write an exported file the user chose (atomic)."""
        atomic_write_text(Path(path), text)

    def stop_session_recording(self) -> None:
        if self.recorder is not None:
            self.recorder.stop()

    @staticmethod
    def _slide_title(st: PresentationViewState) -> str:
        if 1 <= st.slide_index <= len(st.slides):
            return st.slides[st.slide_index - 1].title
        return ""

    def _timeline_on_presentation(self, st: PresentationViewState) -> None:
        if self.recorder is not None and st.slide_index:
            self.recorder.on_slide(st.slide_index, self._slide_title(st))

    def _timeline_on_run(self, st: RunViewState) -> None:
        if self.recorder is not None and st.run_id:
            self.recorder.on_run(st.run_id, st.command_preview or "Run")

    # -- Whiteboard trace-over underlay (P3-26) ----------------------------------

    _UNDERLAY_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")
    _UNDERLAY_MAX_BYTES = 30 * 1024 * 1024

    def set_board_underlay(self, source: Path) -> str:
        """Copy a picture into ``.pw/board_underlay.<ext>`` (replacing any previous one) and
        return its file name for ``WhiteboardDoc.underlay``. The source file is never changed."""
        root, _ = self.projects._require_writable()
        src = Path(source)
        ext = src.suffix.lower()
        if ext not in self._UNDERLAY_EXTS:
            raise ValidationError("UNSUPPORTED_IMAGE", "Choose a PNG, JPEG, BMP, GIF or WebP picture.")
        data = read_bytes_limited(src, max_bytes=self._UNDERLAY_MAX_BYTES)
        pw = root / ".pw"
        pw.mkdir(parents=True, exist_ok=True)
        self.clear_board_underlay()
        name = f"board_underlay{'.jpg' if ext == '.jpeg' else ext}"
        atomic_write_bytes(pw / name, data)
        return name

    def board_underlay_path(self, name: str) -> Optional[Path]:
        root = self.projects.root
        if root is None or Path(name).name != name or not name.startswith("board_underlay."):
            return None
        p = root / ".pw" / name
        return p if p.is_file() else None

    def clear_board_underlay(self) -> None:
        root = self.projects.root
        if root is None:
            return
        for ext in self._UNDERLAY_EXTS:
            try:
                (root / ".pw" / f"board_underlay{ext}").unlink()
            except FileNotFoundError:
                pass
            except OSError:
                logger.debug("could not remove old underlay", exc_info=True)

    def save_whiteboard(self, doc: WhiteboardDoc) -> None:
        root = self.projects.root
        if root is None or self.projects._read_only:
            return
        board_file = root / ".pw" / "whiteboard.json"
        board_file.parent.mkdir(parents=True, exist_ok=True)
        save_board(board_file, doc)
        if self.recorder is not None:
            self.recorder.on_whiteboard()

    def _starter_for_language(self, language_id: str) -> Optional[Tuple[str, str]]:
        if self._template_starter is not None:
            return self._template_starter  # R3-1: the lesson template brings its own first file
        if not language_id:
            return None
        try:
            prof = self.language_registry().get(language_id)
        except ValidationError:
            return None
        tmpl = prof.templates.get("main")
        if tmpl is None or not prof.extensions:
            return None
        return (f"main{prof.extensions[0]}", tmpl)

    def project_images(self) -> list[Path]:
        root = self.projects.root
        if root is None:
            return []
        exts = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".svg"}
        found: list[Path] = []
        for sub in ("assets", "images"):
            d = root / sub
            if d.is_dir():
                found.extend(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in exts)
        return sorted(found, key=lambda p: p.name.lower())

    def import_image(self, src: Path) -> Path:
        root, _ = self.projects._require_writable()
        if not src.is_file():
            raise ValidationError("IMAGE_NOT_FOUND", f"Image '{src.name}' was not found.")
        safe_name = validate_name(src.name, what="image filename")
        if not _looks_like_image(src):
            # Random bytes named .png imported "successfully" and then showed nothing.
            raise ValidationError(
                "NOT_AN_IMAGE",
                f"{src.name} isn't a picture ReplSlide can show (PNG, JPEG, GIF, BMP, WebP or SVG). "
                "It may be damaged, or another kind of file renamed.",
                recovery_action="choose_another_file",
            )
        dest = resolve_inside(root, f"assets/{safe_name}")
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.resolve() != src.resolve():
                shutil.copy2(src, dest)
        except OSError as exc:
            raise PersistenceError(
                "IMAGE_COPY_FAILED",
                f"Couldn't copy {src.name} into the project ({exc.strerror or exc}).",
                recovery_action="retry",
                detail=str(exc),
                cause=exc,
            ) from exc
        return dest

    def search_project(
        self,
        query: str,
        *,
        case_sensitive: bool = False,
        whole_word: bool = False,
    ) -> list[SearchHit]:
        root = self.projects.root
        if root is None or not query:
            return []
        return search_project(
            root,
            query,
            case_sensitive=case_sensitive,
            whole_word=whole_word,
            include_globs=(*(f"*{s}" for s in RUNNABLE_SUFFIXES), "*.h", "*.hpp", "*.md", "*.txt"),
        )

    def export_project_zip(self, dest_zip: Path) -> int:
        root, _ = self.projects._require_open()
        self.save_all()
        return export_project(root, dest_zip)

    def import_project_zip(self, zip_path: Path, dest_parent: Path) -> OpenResult:
        imported_root = import_project(zip_path, dest_parent)
        return self.open_project(imported_root)

    # -- Checkpoints, Execution, and Benchmarks ---------------------------

    def create_checkpoint(self, label: str) -> CheckpointEntry:
        root, _ = self.projects._require_writable()
        active = self.tabs.active
        if active is None or active not in self._buffers:
            raise ValidationError("NO_ACTIVE_FILE", "Open a code file before creating a checkpoint.")
        entry = self.checkpoints.create(
            root,
            rel_path=active,
            label=label,
            content=self._buffers[active].text,
        )
        if self.recorder is not None:
            self.recorder.mark("checkpoint", f"Checkpoint: {label}")
        return entry

    def list_checkpoints(self, *, active_only: bool = False) -> Tuple[CheckpointEntry, ...]:
        rel = self.tabs.active if active_only else None
        return self.checkpoints.list_checkpoints(self.projects.root, rel_path=rel)

    def restore_checkpoint(self, checkpoint_id: str) -> Tuple[CheckpointEntry, str]:
        root, _ = self.projects._require_writable()
        cur_entries = self.checkpoints.list_checkpoints(root)
        target = next((e for e in cur_entries if e.id == checkpoint_id), None)
        if target is None:
            raise ValidationError("CHECKPOINT_NOT_FOUND", "Checkpoint not found.")
        if target.rel_path in self._buffers:
            cur_text = self.buffer_text(target.rel_path)
        else:
            try:
                cur_text = AtomicFileStore(root).read_text(target.rel_path)
            except Exception:
                cur_text = ""
        entry, restored = self.checkpoints.restore(
            root,
            checkpoint_id,
            current_content=cur_text,
            # The pre-restore text is kept as a visible checkpoint instead of a crash
            # journal snapshot: a journal entry that never matches the saved file made
            # the Recovery dialog reappear on every later open.
            journal=None,
        )
        if cur_text and cur_text != restored:
            try:
                self.checkpoints.create(
                    root,
                    rel_path=entry.rel_path,
                    label=f"Before restoring '{entry.label}'",
                    content=cur_text,
                )
            except Exception as exc:
                logger.warning("Could not keep a pre-restore checkpoint: %s", exc)
        self.open_file(entry.rel_path, activate=True)
        self.replace_buffer_text(entry.rel_path, restored)
        self.save_file(entry.rel_path)
        return entry, restored

    def build_active(self) -> None:
        root = self.projects.root
        active = self.tabs.active
        if root is None or active is None:
            raise ValidationError("NO_ACTIVE_FILE", "Open a C or C++ source file first.")
        full = resolve_inside(root, active)
        self.execution.build(full)

    def run_active(self, input_policy: InputPolicy = InputPolicy.INTERACTIVE) -> None:
        root = self.projects.root
        active = self.tabs.active
        if root is None or active is None:
            raise ValidationError("NO_ACTIVE_FILE", "Open a runnable source file first.")
        full = resolve_inside(root, active)
        self.execution.run(full, input_policy=input_policy)

    def invalidate_runnable_files(self) -> None:
        """Forget the cached src/ listing (call after files are created, deleted, or imported)."""
        self._runnable_cache = None

    def runnable_project_files(self) -> list[ImplementationSpec]:
        root = self.projects.root
        if root is None:
            return []
        # The listing feeds command enablement, which is refreshed on caret moves and
        # timer ticks; walking the disk every time stalls the GUI thread on large or
        # cloud-synced projects, so it is cached briefly and invalidated on file changes.
        now = time.monotonic()
        cached = self._runnable_cache
        if cached is not None and cached[0] == root and now - cached[1] < 2.0:
            return list(cached[2])
        src_dir = root / "src"
        if not src_dir.is_dir():
            self._runnable_cache = (root, now, ())
            return []
        specs: list[ImplementationSpec] = []
        for item in sorted(src_dir.rglob("*")):
            if not item.is_file():
                continue
            suf = item.suffix.lower()
            if suf in (".c", ".cpp", ".cc", ".cxx", ".py"):
                rel = to_project_relative(root, item)
                lang = "Python" if suf == ".py" else ("C++" if suf != ".c" else "C")
                # The id must be unique: sort.c / sort.cpp / sort.py and a/main.c / b/main.c
                # would all collide on the file stem and alias each other's outputs.
                impl_id = rel[4:] if rel.startswith("src/") else rel
                specs.append(ImplementationSpec(id=impl_id, path=rel, language=lang))
        self._runnable_cache = (root, now, tuple(specs))
        return specs

    def run_benchmark_async(
        self,
        spec: BenchmarkSpec,
        input_bytes: bytes = b"",
        *,
        on_done: Callable[[], None] = lambda: None,
    ) -> None:
        """Run BenchmarkService on a background worker thread so UI stays responsive."""
        if self._bench_thread is not None and self._bench_thread.is_alive():
            raise ValidationError("BENCHMARK_RUNNING", "A benchmark is already running.")
        self.save_all()
        self.invalidate_runnable_files()
        all_impls = {imp.path: imp for imp in self.runnable_project_files()}
        chosen = [all_impls[p] for p in spec.implementations if p in all_impls]
        if len(chosen) < 2:
            raise ValidationError(
                "NEED_TWO_IMPLEMENTATIONS",
                "Select at least two runnable source files to benchmark.",
            )
        self._bench_cancel = False

        def _worker() -> None:
            try:
                self.benchmarks.run(spec, chosen, input_bytes)
            except Exception as exc:  # surfaced in the log; the UI is told it finished
                logger.exception("Benchmark worker failed: %s", exc)
            finally:
                self._gui_dispatch(on_done)

        self._bench_thread = threading.Thread(target=_worker, name="pw-benchmark", daemon=True)
        self._bench_thread.start()

    def run_complexity_study_async(
        self,
        spec,
        *,
        repetitions: int = 5,
        warmups: int = 1,
        on_progress: Callable[[int, int, int], None] = lambda *_a: None,
        on_done: Callable[[object], None] = lambda _r: None,
    ) -> None:
        """P2-10: run the Complexity Studio on the benchmark worker thread."""
        if self._bench_thread is not None and self._bench_thread.is_alive():
            raise ValidationError("BENCHMARK_RUNNING", "A benchmark is already running.")
        self.save_all()
        self.invalidate_runnable_files()
        all_impls = {imp.path: imp for imp in self.runnable_project_files()}
        chosen = [all_impls[p] for p in spec.implementations if p in all_impls]
        if not chosen:
            raise ValidationError("NEED_ONE_IMPLEMENTATION", "Select at least one runnable source file.")
        self._bench_cancel = False
        runs_per_size = max(1, int(getattr(spec, "repetitions", 0) or repetitions))

        def _round(n: int, data: bytes) -> dict:
            bspec = BenchmarkSpec(
                implementations=tuple(i.path for i in chosen),
                input_size=n, repetitions=runs_per_size, warmups=warmups,
            )
            records = self.benchmarks.run(bspec, chosen, data)
            by_id = {i.id: i.path for i in chosen}
            return {
                by_id.get(r.implementation_id, r.implementation_id): (
                    r.median_ns, r.peak_memory_bytes, r.raw_ns, study_failure_reason(r),
                )
                for r in records
            }

        def _worker() -> None:
            result = None
            try:
                result = run_study(
                    spec, _round,
                    on_progress=lambda i, t, n: self._gui_dispatch(lambda: on_progress(i, t, n)),
                    cancelled=lambda: self._bench_cancel,
                )
            except Exception as exc:
                logger.exception("Complexity study failed: %s", exc)
            finally:
                self._gui_dispatch(lambda: on_done(result))

        self._bench_thread = threading.Thread(target=_worker, name="pw-complexity", daemon=True)
        self._bench_thread.start()

    def test_study_input_async(
        self,
        paths: Sequence[str],
        input_bytes: bytes,
        on_done: Callable[[list], None],
        *,
        timeout_s: float = 10.0,
    ) -> None:
        """Complexity Studio "Test with N=10" (spec 2.7): build and run each file once with
        the exact stdin the study will send, and report (path, stdout, stderr, exit code).
        Catches input-format mismatches before a long study."""
        if self._bench_thread is not None and self._bench_thread.is_alive():
            raise ValidationError("BENCHMARK_RUNNING", "A benchmark is already running.")
        self.save_all()
        self.invalidate_runnable_files()
        all_impls = {imp.path: imp for imp in self.runnable_project_files()}
        chosen = [all_impls[p] for p in paths if p in all_impls]
        runner = self.benchmarks._runner
        self._bench_cancel = False

        def _worker() -> None:
            rows: list = []
            for impl in chosen:
                try:
                    prepared = runner.prepare(impl)
                    out = runner.run_once(prepared, input_bytes, timeout_s=timeout_s)
                    stdout = (out.stdout or b"").decode("utf-8", "replace")
                    stderr = (getattr(out, "stderr", b"") or b"").decode("utf-8", "replace")
                    if out.timed_out:
                        stderr = (stderr + "\n" if stderr else "") + f"Timed out after {timeout_s:g} s."
                    rows.append((impl.path, stdout, stderr, None if out.timed_out else out.exit_status))
                except AppError as exc:
                    rows.append((impl.path, "", exc.info.safe_message, None))
                except Exception as exc:  # never leave the dialog waiting
                    logger.exception("Study test run failed: %s", exc)
                    rows.append((impl.path, "", str(exc), None))
            self._gui_dispatch(lambda: on_done(rows))

        self._bench_thread = threading.Thread(target=_worker, name="pw-study-test", daemon=True)
        self._bench_thread.start()

    def lesson_package_options(self, *, end_of_class: bool = False) -> PackageOptions:
        """P2-13: everything the Lesson Packager needs, gathered from the open project."""
        manifest = self.projects.manifest
        st = self.presentation.view_state()
        langs: set[str] = set()
        starters: list[str] = []
        for imp in self.runnable_project_files():
            starters.append(imp.path)
            langs.add({"C": "c", "C++": "c++", "Python": "python"}.get(imp.language, imp.language.lower()))
        slides = [SlideInfo(sl.index, sl.title, tuple(sl.bullets), sl.thumbnail_path) for sl in st.slides if not sl.hidden]
        if not slides and st.slide_count:
            slides = [SlideInfo(i, f"Slide {i}") for i in range(1, st.slide_count + 1)]
        records = self.benchmarks.records()
        return PackageOptions(
            lesson_name=manifest.name if manifest is not None else "Lesson",
            slides=tuple(slides),
            deck_path=self.presentation.deck_path,
            starter_files=tuple(starters),
            reference_files=tuple(Path(r.path) for r in self.references.all()),
            languages=frozenset(langs),
            notes_markdown=self.load_notes() if self.projects.root is not None else "",
            end_of_class=end_of_class,
            benchmark_csv=records_to_csv(records) if records else "",
        )

    def checkpoint_text(self, checkpoint_id: str) -> tuple[str, str]:
        """(rel_path, text) of a saved checkpoint, without restoring it."""
        root = self.projects.root
        entry = next((e for e in self.list_checkpoints() if e.id == checkpoint_id), None)
        if root is None or entry is None:
            raise ValidationError("CHECKPOINT_NOT_FOUND", "The selected checkpoint was not found.")
        snap = resolve_inside(root, f".pw/checkpoints/{entry.id}.snap")
        try:
            return entry.rel_path, snap.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ValidationError("CHECKPOINT_NOT_FOUND", "The selected checkpoint could not be read.") from exc

    def cancel_benchmark(self) -> None:
        """Request cancellation; the runner also kills the trial that is running now."""
        self._bench_cancel = True

    def benchmark_running(self) -> bool:
        return self._bench_thread is not None and self._bench_thread.is_alive()

    def build_diagnostic_report_markdown(self) -> str:
        log_file = self._paths.log_dir / "app.log"
        tail_lines: list[str] = []
        if log_file.is_file():
            try:
                tail_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
            except OSError:
                tail_lines = []
        probe_md = render_markdown(self._probe_report) if self._probe_report is not None else ""
        return build_report(
            versions=collect_versions(APP_VERSION),
            environment=self._environment,
            capabilities=self.presentation.view_state().capabilities,
            probe_summary=probe_md,
            recent_error_codes=self._recent_error_codes,
            log_lines=tail_lines,
        )

    # -- Snapshot & Enablement --------------------------------------------

    def snapshot(
        self,
        *,
        focus_zone: FocusZone = FocusZone.WORKBENCH,
        editor_focus: bool = False,
        console_focus: bool = False,
        console_has_content: bool = False,
        stage_focus: bool = False,
        has_history: bool = False,
        annotation_view: Optional[AnnotationViewState] = None,
        target_pane_exists: bool = True,
    ) -> AppSnapshot:
        proj_vs: Optional[ProjectViewState] = None
        if self.projects.root is not None:
            save_st = self._autosave.save_state() if self._autosave is not None else SaveState.SAVED
            dirty_cnt = len(self._autosave.dirty_paths()) if self._autosave is not None else 0
            proj_vs = self.projects.view_state(save_state=save_st, dirty_count=dirty_cnt)

        pres_vs: Optional[PresentationViewState] = None
        raw_pres = self.presentation.view_state()
        if raw_pres.deck_name:
            pres_vs = raw_pres

        active = self.tabs.active
        active_ext = Path(active).suffix.lower() if active else ""
        is_c_or_cpp = active_ext in C_SUFFIXES
        is_py = active_ext == ".py"
        is_runnable = active_ext in RUNNABLE_SUFFIXES
        runtime_key = self._runtime_key(active or "")
        runtime = self.runtimes.known(runtime_key) if runtime_key else None
        # Not looked for yet counts as available: Run then looks, and says so if it is missing.
        runtime_missing = runtime is not None and not runtime.available
        toolchain_ok = (
            (self.selected_compiler() is not None)
            if is_c_or_cpp
            else (self.selected_interpreter() is not None if is_py else bool(runtime_key) and not runtime_missing)
        )
        writable_code = bool(
            active
            and is_runnable
            and not self.is_buffer_read_only(active)
        )
        marks_present = bool(annotation_view is not None and annotation_view.mark_count > 0)
        spot_active = bool(annotation_view is not None and annotation_view.spotlight.active)
        notes_avail = bool(
            pres_vs is not None
            and (pres_vs.current_notes or any(s.notes for s in pres_vs.slides))
        )

        return AppSnapshot(
            project=proj_vs,
            presentation=pres_vs,
            editor=self.editor_view_state(),
            run=self.execution.view_state(),
            annotation=annotation_view,
            focus_zone=focus_zone,
            editor_focus=editor_focus,
            console_focus=console_focus,
            console_has_content=console_has_content,
            stage_focus=stage_focus,
            active_dirty=bool(active and self.tabs.is_dirty(active)),
            any_dirty=any(self.tabs.is_dirty(p) for p in self.tabs.order),
            has_history=has_history,
            active_is_buildable=is_c_or_cpp or active_ext in JAVA_SUFFIXES,
            toolchain_missing=runtime.note if runtime_missing else "",
            active_is_runnable=is_runnable,
            active_writable_code=writable_code,
            toolchain_ok=toolchain_ok,
            has_reference=len(self.references.all()) > 0,
            has_selection=self._selection is not None,
            tabs_open=len(self.tabs.order),
            implementations_count=len(self.runnable_project_files()),
            marks_present=marks_present,
            target_pane_exists=target_pane_exists,
            notes_available=notes_avail,
            spotlight_active=spot_active,
        )

    def command_enablement(self, **kwargs: Any) -> dict[str, Enablement]:
        return enablement_map(self.snapshot(**kwargs))

    def editor_view_state(self) -> EditorViewState:
        open_files = tuple(
            OpenFile(
                path=p,
                display_name=Path(p).name,
                dirty=self.tabs.is_dirty(p),
                read_only=self.tabs.is_read_only(p),
                language=self._buffers[p].language if p in self._buffers else "",
            )
            for p in self.tabs.order
        )
        sug_view: Optional[SuggestionView] = None
        if self.suggestions.shown is not None:
            s = self.suggestions.shown
            sug_view = SuggestionView(
                text=s.text,
                provenance=Provenance(file=Path(s.provenance_file).name, line=s.provenance_line),
                reason=s.reason,
                token=f"{s.provenance_file}:{s.provenance_line}",
            )
        return EditorViewState(
            open_files=open_files,
            active_path=self.tabs.active,
            caret=self._caret,
            selection=self._selection,
            suggestion=sug_view,
            tab_moves_focus=self._tab_moves_focus,
            reference_files=tuple(Path(r.path).name for r in self.references.all()),
            diagnostics_summary=self.diagnostics.counts(),
            buffer_epoch=self._buffer_epoch,
        )

    def request_stage_alignment(
        self,
        logical_rect: Tuple[int, int, int, int],
        dpr: float,
    ) -> None:
        """Coalesce ~30 Hz stage resize/move updates and align external PowerPoint HWND."""
        self._pending_stage_target = (logical_rect, max(1.0, float(dpr)))
        self._align_throttle.request()

    def request_stage_embed(self, parent_hwnd: int, width: int, height: int) -> None:
        """Place the live slide show inside a pane's native host (physical pixels, 0,0 origin).

        Same ~30 Hz coalescing as alignment; the latest request (pane or projector) wins."""
        self._pending_stage_target = ("embed", int(parent_hwnd), int(width), int(height))
        self._align_throttle.request()

    def _apply_pending_stage_align(self) -> None:
        if self._pending_stage_target is None:
            return
        if self._pending_stage_target[0] == "embed":
            _tag, parent, w, h = self._pending_stage_target
            self.presentation.embed_external_window(parent, 0, 0, w, h)
            return
        (lx, ly, lw, lh), dpr = self._pending_stage_target
        phys = aligned_target_rect(GeoRect(lx, ly, max(1, lw), max(1, lh)), dpr)
        self.presentation.align_external_window(phys.x, phys.y, phys.w, phys.h)

    @staticmethod
    def clamp_window_geometry(
        rect: Tuple[int, int, int, int],
        screens: Sequence[Tuple[str, Tuple[int, int, int, int], Tuple[int, int, int, int], float, bool]],
    ) -> Tuple[int, int, int, int]:
        """Clamp saved window (x, y, w, h) onto currently connected displays."""
        infos = [
            ScreenInfo(
                name=name,
                geometry=GeoRect(*geom),
                available=GeoRect(*avail),
                dpr=dpr,
                dpi=96.0 * dpr,
                is_primary=is_prim,
            )
            for name, geom, avail, dpr, is_prim in screens
        ]
        clamped = clamp_onscreen(GeoRect(*rect), infos)
        return (clamped.x, clamped.y, clamped.w, clamped.h)

    def shutdown(self) -> None:
        """Cleanly shut down running processes, PowerPoint session, and project lock."""
        self._cancel_analysis_timer()
        self._align_throttle.cancel()
        try:
            self.stop_session_recording()  # P3-22: flush buffered replay events
        except Exception as exc:
            logger.debug("Session recording stop on shutdown ignored: %s", exc)
        self.replay_video.cancel()
        self.replay_video.join(10.0)
        self.lens.stop()  # P3-23: kills a tracing child (Job Object on Windows)
        self.share.stop()  # P3-24: never leave a server running
        try:
            self.language_services.shutdown()
        except Exception as exc:
            logger.debug("Language services shutdown ignored: %s", exc)
        try:
            if self.execution.view_state().state in (RunState.COMPILING, RunState.RUNNING):
                self.execution.stop()
        except Exception as exc:
            logger.debug("Execution stop on shutdown ignored: %s", exc)
        # Cancel and wait (bounded) for a benchmark worker before releasing the project.
        bench = self._bench_thread
        if bench is not None and bench.is_alive():
            self._bench_cancel = True
            bench.join(timeout=5.0)
            if bench.is_alive():
                logger.warning("Benchmark worker did not stop within 5 s of shutdown.")
        self._persist_last_slide()
        self._save_breakpoints()
        self.presentation.shutdown()
        if self._autosave is not None:
            # Like close_project: a snapshot timer firing after the project closed raised
            # "No project is currently open" into the crash dialog.
            self._autosave.dispose()
            self._autosave = None
        self._cancel_analysis_timer()
        self.projects.close()

    # -- internal callbacks -----------------------------------------------

    def _execution_settings(self) -> ExecutionSettings:
        enc_raw = str(self.settings.get("run.output_encoding") or "utf-8")
        enc = "cp437" if enc_raw == "oem" else ("mbcs" if enc_raw == "ansi" and os.name == "nt" else "utf-8")
        return ExecutionSettings(
            timeout_s=float(self.settings.get("run.timeout_s") or 30),
            save_before_run=bool(self.settings.get("run.save_before_run")),
            output_max_bytes=int(self.settings.get("run.output_limit_mb") or 5) * 1024 * 1024,
            output_max_lines=int(self.settings.get("run.output_limit_lines") or 50000),
            memory_limit_bytes=int(self.settings.get("run.memory_limit_mb") or 512) * 1024 * 1024,
            encoding=enc,
            extra_flags=str(self.settings.get("run.extra_flags") or ""),
        )

    def _before_run_hook(self) -> None:
        if bool(self.settings.get("run.save_before_run")):
            self.save_all()

    # -- P1-1 Cue Engine plumbing ---------------------------------------------

    def _cue_position(self) -> tuple[int, Optional[int], bool]:
        st = self.presentation.view_state()
        return st.slide_index, st.step_index, st.session_state is SessionState.RUNNING

    def _observe_cue_position(self, st: PresentationViewState) -> None:
        self.cues.observe(
            st.slide_index,
            st.step_index,
            running=st.session_state is SessionState.RUNNING,
        )

    def _save_cues(self, raw: list) -> None:
        manifest = self.projects.manifest
        if manifest is None or self.projects.read_only:
            return
        manifest.cues = list(raw)
        self.projects._save_current_manifest()

    def _project_file_exists(self, rel: str) -> bool:
        root = self.projects.root
        if root is None:
            return False
        try:
            return resolve_inside(root, rel).is_file()
        except ValidationError:
            return False

    def preflight_facts(self, displays, *, powerpoint_check=None) -> PreflightFacts:
        """P1-4: gather the plain facts the Preflight checks run on."""
        langs: set[str] = set()
        for imp in self.runnable_project_files():
            langs.add({"C": "c", "C++": "c++", "Python": "python"}.get(imp.language, imp.language.lower()))
        target = self.settings.get("presentation.timer_target_min")
        cpp_ready, cpp_note = None, ""
        cc = self.selected_compiler() if "c++" in langs else None
        if cc is not None:
            try:
                cpp = self._verified_cpp_compiler(cc)
                cpp_ready, cpp_note = bool(cpp.available), ("" if cpp.available else (cpp.note or ""))
            except Exception:
                logger.debug("C++ compiler check failed", exc_info=True)
        return PreflightFacts(
            presentation=self.presentation.view_state(),
            environment=self._environment,
            displays=tuple(displays),
            project_languages=frozenset(langs),
            keyboard_overrides=dict(self.settings.get("keyboard.overrides") or {}),
            timer_target_min=float(target) if isinstance(target, (int, float)) else None,
            stage_on_external=bool(self.settings.get("display.stage_on_external")),
            powerpoint_check=powerpoint_check,
            cpp_ready=cpp_ready,
            cpp_note=cpp_note,
        )

    def _verified_cpp_compiler(self, c_compiler: CompilerInfo) -> CompilerInfo:
        """P1-8: C++17 driver for the selected C compiler, verified once per path and cached."""
        key = (c_compiler.kind, c_compiler.path)
        cached = self._cpp_compiler_cache.get(key)
        if cached is None:
            cached = self.detector.verify_cpp_compiler(c_compiler)
            self._cpp_compiler_cache[key] = cached
        return cached

    def _on_run_problems(self, source: str, items: Sequence[ProblemItem]) -> None:
        self.diagnostics.set_source(source, items)
        self._publish_editor_and_problems()

    def _on_run_view_published(self, rv: RunViewState) -> None:
        if rv.state is RunState.FINISHED and rv.summary is not None:
            key = f"{rv.command_preview}:{rv.started_at}:{rv.summary.kind.value}:{rv.summary.exit_code}"
            if key != self._last_recorded_run_key:
                self._last_recorded_run_key = key
                self.checkpoints.record_run(
                    RunHistoryEntry(
                        run_id=key[:16],
                        timestamp_utc=self._clock.utc_now().strftime("%H:%M:%S"),
                        source_file=self.tabs.active or "",
                        command_preview=rv.command_preview,
                        elapsed_s=rv.elapsed_s,
                        summary=rv.summary,
                        toolchain=rv.toolchain,
                    )
                )

    def _on_setting_changed(self, key: str, _value: Any) -> None:
        if key == "lsp.enabled" and not _value:
            self.language_services.stop_all()  # P3-28: turning it off stops the servers at once
        if key.startswith("presentation."):
            self._sync_presentation_settings()

    def _sync_presentation_settings(self) -> None:
        t_mode_str = str(self.settings.get("presentation.timer_mode") or "elapsed")
        t_mode = TimerMode.COUNTDOWN if t_mode_str == "countdown" else TimerMode.ELAPSED
        t_min = self.settings.get("presentation.timer_target_min")
        self.presentation.apply_settings(
            PresentationSettings(
                prevent_sleep=bool(self.settings.get("presentation.prevent_sleep")),
                clicker_mode_default=bool(self.settings.get("presentation.clicker_mode_default")),
                timer_mode=t_mode,
                timer_target_min=float(t_min) if isinstance(t_min, (int, float)) else None,
            )
        )

    def _safe_deck_changed_probe(self) -> bool:
        if self.projects.root is None or not bool(self.settings.get("general.check_external_changes")):
            return False
        return self.projects.presentation_changed_on_disk()

    def _editor_snapshot(self, key: str, *, ime_active: bool = False) -> EditorSnapshot:
        buf = self._buffers[key]
        lang = buf.language or ("python" if key.lower().endswith(".py") else "c")
        return EditorSnapshot(
            revision=buf.revision,
            line=self._caret.line,
            col=self._caret.col,
            language="python" if lang == "python" else "c",
            reference_set_version=self.references.version,
            has_selection=self._selection is not None,
            ime_active=ime_active,
            read_only=buf.read_only,
            has_references=len(self.references.all()) > 0,
            text=buf.text,
        )

    def _publish_editor_only(self) -> None:
        self.bus.publish(self.editor_view_state())

    def _publish_editor_and_problems(self) -> None:
        self.bus.publish(self.editor_view_state())
        self.bus.publish(self.diagnostics.view_state())
