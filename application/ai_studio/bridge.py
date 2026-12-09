"""External Assistant Bridge: use a FREE chatbot account (ChatGPT, Claude, Gemini) without an API key.

The flow is copy-and-paste, by design:
1. ReplSlide builds the exact prompt (the same strict-JSON outline request a paid API would get,
   with the lesson settings and any attached-file excerpts);
2. the teacher copies it and opens the chatbot in their own browser, signed in as themselves;
3. they paste the chatbot's reply back; ReplSlide validates it like any provider reply and builds
   the deck, code, notes and poll locally.

ReplSlide never logs in, scrapes, automates the browser or touches cookies: the teacher decides
what leaves the computer by pasting it themselves.
"""
from __future__ import annotations

from typing import Dict, Tuple

from application.ai_studio.outline import OUTLINE_SYSTEM_PROMPT

BRIDGE_PROVIDER_ID = "external_assistant_bridge"
BRIDGE_MODEL_ID = "pasted-chatbot-reply"

#: Where the teacher can paste the prompt (opened in their default browser).
CHATBOTS: Dict[str, str] = {
    "ChatGPT": "https://chatgpt.com/",
    "Claude": "https://claude.ai/new",
    "Gemini": "https://gemini.google.com/app",
}


def bridge_prompt(system_prompt: str, user_prompt: str) -> str:
    """One message to paste into a chat window (chat UIs have no separate system prompt)."""
    return (
        f"{system_prompt.strip()}\n\n"
        "Important: answer with the JSON object only (no explanation before or after it). "
        "If you use a code block, put only the JSON inside it.\n\n"
        f"{user_prompt.strip()}\n"
    )


def default_bridge_prompt(user_prompt: str) -> Tuple[str, str]:
    """(label, text) for the outline request used by the build."""
    return "Lesson outline (JSON)", bridge_prompt(OUTLINE_SYSTEM_PROMPT, user_prompt)
