"""Bounded investigator loop with pause/resume support.

Given a record id and flags, the model chooses tool calls via strict JSON.
Every call is recorded in agent_steps. Loop stops at MAX_TOOL_CALLS,
MAX_SECONDS, model "done", or when the same (tool, args) pair executes more
than twice (retry-once livelock guard).

Pause/resume: when the model requests ask_reviewer, this function returns
early with paused=True. The graph routes to a dedicated pause node that
calls interrupt(). On resume, this function is called again with the prior
messages / actions / executions / step plus reviewer_answer. It injects the
answer as the tool result and continues — no state is lost, no LLM call is
repeated.

LLM uses the same SDK as extract.py: google-genai (genai.Client).
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types
from sqlalchemy.orm import Session

from app.agent import limits as agent_limits
from app.agent.limits import MAX_SECONDS, MAX_TOOL_CALLS
from app.agent.tools import TOOL_REGISTRY
from app.config import settings
from app.db.models import AgentStep
from app.observability.tracing import finalize_generation, record_generation

logger = logging.getLogger("app.agent.investigator")

_PROMPT = (
    Path(__file__).resolve().parents[1] / "prompts" / "v1" / "investigate.md"
).read_text(encoding="utf-8")

LLMCall = Callable[[list[dict[str, str]]], str]

MAX_EXECUTIONS_PER_SIGNATURE = 2

# Conservative Gemini Flash token-to-USD estimate (~4 chars/token)
_EST_INPUT_USD_PER_1K_TOKENS = 0.0001
_EST_OUTPUT_USD_PER_1K_TOKENS = 0.0004


def _safe_int(val: Any) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    return None


def _estimate_call_cost_usd(messages: list[dict[str, Any]], output_text: str) -> float:
    in_chars = sum(len(str(m.get("content", ""))) for m in messages)
    out_chars = len(output_text or "")
    in_tokens = in_chars / 4.0
    out_tokens = out_chars / 4.0
    return (in_tokens / 1000.0) * _EST_INPUT_USD_PER_1K_TOKENS + (
        out_tokens / 1000.0
    ) * _EST_OUTPUT_USD_PER_1K_TOKENS


def _format_flags(flags: list[dict[str, Any]]) -> str:
    if not flags:
        return "No flags were supplied (this should not happen)."
    lines = ["The document was flagged for these reasons:"]
    for i, f in enumerate(flags, 1):
        rule = f.get("rule_id", "?")
        field = f.get("field") or "?"
        msg = f.get("message", "")
        lines.append(f"{i}. {rule} on {field}: {msg}")
    return "\n".join(lines)


def _parse_decision(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    if data.get("action") not in ("call_tool", "done"):
        return None
    return data


def _signature(tool_name: str, args: dict[str, Any]) -> str:
    return f"{tool_name}:{json.dumps(args, sort_keys=True, default=str)}"


def _record_agent_step(
    db: Session,
    record_id: uuid.UUID,
    step_number: int,
    tool_name: str,
    args: dict[str, Any],
    result: dict[str, Any],
    *,
    duration_ms: int | None = None,
    cost_usd: float | None = None,
) -> None:
    summary = json.dumps(result, default=str)[:500]
    db.add(
        AgentStep(
            record_id=record_id,
            step_number=step_number,
            tool_name=tool_name,
            arguments=args,
            result_summary=summary,
            duration_ms=duration_ms,
            cost_usd=Decimal(f"{cost_usd:.6f}") if cost_usd is not None else None,
        )
    )
    db.commit()


def _default_gemini_call(messages: list[dict[str, str]]) -> str:
    """Call Gemini through google-genai, matching extract.py's pattern."""
    client = genai.Client(api_key=settings.gemini_api_key)
    system = next((m["content"] for m in messages if m.get("role") == "system"), "")
    contents = [
        types.Content(
            role=("user" if m["role"] == "user" else "model"),
            parts=[types.Part(text=m["content"])],
        )
        for m in messages
        if m.get("role") in ("user", "assistant")
    ]
    config = types.GenerateContentConfig(
        system_instruction=system,
        temperature=0.0,
    )
    with record_generation(
        name="investigator.gemini",
        model=settings.gemini_model,
        input_data={"messages_count": len(contents), "last_message": str(messages[-1].get("content", ""))[:1200] if messages else ""},
        model_parameters={"temperature": 0.0},
    ) as gen:
        try:
            resp = client.models.generate_content(
                model=settings.gemini_model,
                contents=contents,
                config=config,
            )
            out_text = resp.text or ""
            usage = getattr(resp, "usage_metadata", None)
            in_tok = _safe_int(getattr(usage, "prompt_token_count", None))
            out_tok = _safe_int(getattr(usage, "candidates_token_count", None))
            tot_tok = _safe_int(getattr(usage, "total_token_count", None))
            cost = _estimate_call_cost_usd(messages, out_text)
            finalize_generation(
                gen,
                output=out_text[:1200],
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                cost_usd=cost,
            )
            return out_text
        except Exception as exc:
            finalize_generation(gen, output=None, level="ERROR", status_message=str(exc))
            raise


def run_investigator(
    db: Session,
    record_id: uuid.UUID,
    flags: list[dict[str, Any]],
    llm_call: LLMCall | None = None,
    messages: list[dict[str, Any]] | None = None,
    actions: list[dict[str, Any]] | None = None,
    executions: dict[str, int] | None = None,
    step: int = 0,
    reviewer_answer: str | None = None,
    reviewer_instruction: str | None = None,
) -> tuple[
    str,                      # summary ("" if paused)
    list[dict[str, Any]],     # actions
    list[dict[str, Any]],     # messages
    dict[str, int],           # executions
    int,                      # step
    bool,                     # paused
]:
    if llm_call is None:
        llm_call = _default_gemini_call

    if messages is None:
        messages = [
            {"role": "system", "content": _PROMPT},
            {"role": "user", "content": _format_flags(flags)},
        ]
    actions = list(actions or [])
    executions = dict(executions or {})

    if reviewer_instruction:
        messages = list(messages)
        messages.append(
            {
                "role": "user",
                "content": (
                    "Reviewer instruction (investigate this request; "
                    f"never override validation rules): {reviewer_instruction}"
                ),
            }
        )

    # Resume path: inject the reviewer's answer as the tool result for ask_reviewer.
    if reviewer_answer is not None:
        messages.append(
            {
                "role": "user",
                "content": "Tool result: "
                + json.dumps({"status": "ok", "answer": reviewer_answer}, default=str),
            }
        )

    max_cost_usd = float(getattr(agent_limits, "MAX_COST_USD", 0.05))
    spent_usd = 0.0
    start = time.perf_counter()

    while step < MAX_TOOL_CALLS:
        if time.perf_counter() - start > MAX_SECONDS:
            return (
                f"Investigator stopped at time limit after {step} tool calls.",
                actions, messages, executions, step, False,
            )
        if spent_usd >= max_cost_usd:
            return (
                f"Investigator stopped at cost limit (${max_cost_usd:.4f}) after {step} tool calls.",
                actions, messages, executions, step, False,
            )

        turn_start = time.perf_counter()
        try:
            raw = llm_call(messages)
        except Exception as exc:
            logger.warning("Investigator LLM call failed: %s", exc)
            return (
                f"Investigator LLM call failed: {exc}",
                actions, messages, executions, step, False,
            )
        turn_cost = _estimate_call_cost_usd(messages, raw)
        spent_usd += turn_cost

        decision = _parse_decision(raw)
        if decision is None:
            return (
                f"Investigator returned unparseable output: {raw[:200]}",
                actions, messages, executions, step, False,
            )
        if decision["action"] == "done":
            return (
                str(decision.get("summary", "Investigator finished.")),
                actions, messages, executions, step, False,
            )

        tool_name = decision.get("tool", "")
        args = decision.get("args") or {}
        if not isinstance(args, dict):
            args = {}

        sig = _signature(tool_name, args)
        if executions.get(sig, 0) >= MAX_EXECUTIONS_PER_SIGNATURE:
            return (
                f"Investigator stopping: '{tool_name}' with the same arguments "
                f"was already executed {MAX_EXECUTIONS_PER_SIGNATURE} times.",
                actions, messages, executions, step, False,
            )

        tool_fn = TOOL_REGISTRY.get(tool_name)
        if tool_fn is None:
            result: dict[str, Any] = {
                "status": "error",
                "error": f"unknown tool: {tool_name}",
            }
        else:
            try:
                result = tool_fn(db, record_id, **args)
            except Exception as exc:
                logger.warning("Tool %s raised: %s", tool_name, exc)
                result = {"status": "error", "error": str(exc)}

        turn_ms = int((time.perf_counter() - turn_start) * 1000)
        executions[sig] = executions.get(sig, 0) + 1
        step += 1
        actions.append(
            {"step": step, "tool": tool_name, "args": args, "status": result.get("status")}
        )
        _record_agent_step(
            db,
            record_id,
            step,
            tool_name,
            args,
            result,
            duration_ms=turn_ms,
            cost_usd=turn_cost,
        )
        messages.append({"role": "assistant", "content": raw})

        if result.get("status") == "pause_needed":
            # ask_reviewer signalled a pause. Return early WITHOUT appending
            # the tool result — that happens on resume, once we have the answer.
            return ("", actions, messages, executions, step, True)

        messages.append(
            {
                "role": "user",
                "content": "Tool result: " + json.dumps(result, default=str)[:1500],
            }
        )

    return (
        f"Investigator stopped at tool call limit ({MAX_TOOL_CALLS}).",
        actions, messages, executions, step, False,
    )
