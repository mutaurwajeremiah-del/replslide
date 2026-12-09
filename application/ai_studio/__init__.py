"""ReplSlide AI Studio application orchestration layer (Qt-free)."""
from __future__ import annotations

from application.ai_studio.consent import ConsentGate, ConsentToken, TransmissionManifest, build_transmission_manifest
from application.ai_studio.pedagogy_engine import build_lesson_plan, lint_pedagogy
from application.ai_studio.router import classify_intent, identify_missing_info, plan_from_request
from application.ai_studio.service import AIStudioService

__all__ = [
    "AIStudioService",
    "ConsentGate",
    "ConsentToken",
    "TransmissionManifest",
    "build_lesson_plan",
    "build_transmission_manifest",
    "classify_intent",
    "identify_missing_info",
    "lint_pedagogy",
    "plan_from_request",
]
