"""The tool loop: ask the model, run the tools it names, send back what they said.

Providers translate to and from their own formats; this module only knows the neutral turns
  {"role": "user", "text": ...}
  {"role": "assistant", "text": ..., "calls": [ToolCall], "raw": <the provider's own turn>}
  {"role": "tool", "results": [{"id", "name", "content", "error"}]}
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from contracts.errors import AppError

MAX_STEPS = 12
#: a last answer that says nothing does not throw away what the tools already did
_UNFINISHED = ("PROVIDER_EMPTY_REPLY", "PROVIDER_CUT_OFF")


@dataclass
class ToolCall:
    id: str
    name: str
    args: Dict[str, Any] = field(default_factory=dict)
    problem: str = ""  # why the arguments could not be read


@dataclass
class ChatReply:
    text: str
    calls: List[ToolCall] = field(default_factory=list)
    raw: Any = None
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class AgentResult:
    text: str = ""
    steps: List[str] = field(default_factory=list)
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    stopped: str = ""  # "cancelled" | "step_limit" | "cut_off" | "" when the model said it was done
    problem: Optional[AppError] = None  # the closing answer that could not be used


def run_agent(
    ask: Callable[[List[dict]], ChatReply],
    instruction: str,
    run_tool: Callable[[str, Dict[str, Any]], tuple[str, str]],
    *,
    cancelled: Callable[[], bool] = lambda: False,
    on_step: Callable[[str], None] = lambda _line: None,
    max_steps: int = MAX_STEPS,
) -> AgentResult:
    """``run_tool(name, args)`` returns (what to tell the model, what to tell the teacher) and
    raises ValueError with a plain reason when it cannot do what was asked."""
    result = AgentResult()
    turns: List[dict] = [{"role": "user", "text": instruction}]
    while True:
        if cancelled():
            result.stopped = "cancelled"
            return result
        if result.requests >= max_steps:
            result.stopped = "step_limit"
            return result
        try:
            reply = ask(turns)
        except AppError as exc:
            if not result.requests or exc.info.code not in _UNFINISHED:
                raise
            result.requests += 1
            result.problem = exc
            result.stopped = "cut_off" if exc.info.code == "PROVIDER_CUT_OFF" else ""
            return result
        result.requests += 1
        result.input_tokens += reply.input_tokens
        result.output_tokens += reply.output_tokens
        result.text = reply.text.strip() or result.text
        if cancelled():  # Stop was pressed while the model was answering
            result.stopped = "cancelled"
            return result
        if not reply.calls:
            return result
        turns.append({"role": "assistant", "text": reply.text, "calls": reply.calls, "raw": reply.raw})
        outcomes: Sequence[dict] = [_run_one(c, run_tool, result, on_step) for c in reply.calls]
        turns.append({"role": "tool", "results": list(outcomes)})


def _run_one(call: ToolCall, run_tool, result: AgentResult, on_step: Callable[[str], None]) -> dict:
    try:
        if call.problem:
            raise ValueError(call.problem)
        told, step = run_tool(call.name, call.args)
        error = False
    except ValueError as exc:
        told, step, error = str(exc), "", True
    except Exception as exc:  # a tool must never end the whole change
        told, step, error = f"the tool failed ({type(exc).__name__})", "", True
    if step:
        result.steps.append(step)
        on_step(step)
    return {"id": call.id, "name": call.name, "content": told, "error": error}
