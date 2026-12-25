"""Score what a model writes for AI Studio.

    python tools/eval_ai_studio.py --reply answer.txt          score a saved chatbot answer
    python tools/eval_ai_studio.py --provider anthropic        show what would be sent
    python tools/eval_ai_studio.py --provider anthropic --send build three test lessons and score them

``--send`` uses the key saved in Windows Credential Manager (or a running Ollama), sends only
the built-in test requests below, and costs whatever the provider charges for them.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from application.ai_studio.consent import ConsentToken  # noqa: E402
from application.ai_studio.scorecard import Score, score_lesson, score_reply  # noqa: E402
from application.ai_studio.service import AIStudioService  # noqa: E402
from domain.ai_studio.models import StudioRequest, StudioSettings  # noqa: E402
from infrastructure.ai_studio.secrets_store import default_secret_store  # noqa: E402

REQUESTS = (
    "Make a 30 minute lecture on binary search with slides, code and a poll",
    "Make a lecture on photosynthesis for first years with slides and a poll",
    "Make a 20 minute lecture on why floating point sums differ, with slides, code and a poll",
)
_PROVIDERS = {"anthropic": "anthropic", "openai": "openai_compatible", "gemini": "gemini", "ollama": "ollama_local"}


def _report(title: str, score: Score) -> None:
    print(f"{title}: {score.value:.0%}")
    for name, why in score.failed:
        print(f"  - {name}: {why}")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score what a model writes for AI Studio.")
    parser.add_argument("--reply", type=Path, help="a saved answer to score")
    parser.add_argument("--provider", choices=sorted(_PROVIDERS))
    parser.add_argument("--model", default="")
    parser.add_argument("--send", action="store_true", help="really send the test requests")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if args.reply:
        score = score_reply(args.reply.read_text(encoding="utf-8", errors="replace"))
        _report(args.reply.name, score)
        return 0 if not score.failed else 1
    if not args.provider:
        parser.error("give --reply or --provider")
    if not args.send:
        print(f"Nothing was sent. With --send, {args.provider} would receive these test requests (and ReplSlide's lesson format):")
        for text in REQUESTS:
            print(f"  - {text}")
        return 2

    total = 0.0
    for text in REQUESTS:
        with tempfile.TemporaryDirectory() as folder:
            service = AIStudioService(secrets=default_secret_store())
            service.bind_project(Path(folder))
            settings = StudioSettings(provider_id=_PROVIDERS[args.provider], model_id=args.model, allow_external_transmission=True)
            request = StudioRequest(text, settings=settings)
            service.create_plan(request)
            manifest = service.prepare_transmission_manifest(request)
            started = time.monotonic()
            try:
                service.build_artifacts(Path(folder), consent_token=ConsentToken(manifest.digest, manifest.provider_id, True))
                score = score_lesson(service.lesson_document(), text)
            except Exception as exc:  # one failure should not hide the other scores
                score = Score(failed=[("built", str(exc))])
            entry = (service.call_log() or [{}])[-1]
            _report(text, score)
            print(f"  {time.monotonic() - started:.0f} s, {entry.get('input_tokens', 0)} in / {entry.get('output_tokens', 0)} out")
            total += score.value
    print(f"Average: {total / len(REQUESTS):.0%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
