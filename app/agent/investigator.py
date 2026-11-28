"""Bounded investigator loop.

Given a record id and a list of flags, ask the model which tool to call next,
dispatch the tool, record the step in agent_steps, repeat until done or limits.

Retry enforcement: same (tool, args) pair executes at most twice (initial + 1
retry). A third request for the same pair returns "done" immediately — no
livelock possible.

LLM uses the same SDK as extract.py: google-genai (genai.Client).
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types
from sqlalchemy.orm import Session

from app.agent.limits import MAX_SECONDS, MAX_TOOL_CALLS
from app.agent.tools import TOOL_REGISTRY
from app.config import settings
from app.db.models import AgentStep

logger = logging.getLogger("app.agent.investigator")

_PROMPT = (
    Path(__file__).resolve().parents[1] / "prompts" / "v1" / "investigate.md"
).read_text(encoding="utf-8")

LLMCall = Callable[[list[dict[str, str]]], str]

# Same (tool, args) can execute at most this many times before we stop.
MAX_EXECUTIONS_PER_SIGNATURE = 2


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
) -> None:
    summary = json.dumps(result, default=str)[:500]
    db.add(
        AgentStep(
            record_id=record_id,
            step_number=step_number,
            tool_name=tool_name,
            arguments=args,
            result_summary=summary,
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
    resp = client.models.generate_content(
        model=settings.gemini_model,
        contents=contents,
        config=config,
    )
    return resp.text or ""


def run_investigator(
    db: Session,
    record_id: uuid.UUID,
    flags: list[dict[str, Any]],
    llm_call: LLMCall | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    if llm_call is None:
        llm_call = _default_gemini_call

    messages: list[dict[str, str]] = [
        {"role": "system", "content": _PROMPT},
        {"role": "user", "content": _format_flags(flags)},
    ]
    actions: list[dict[str, Any]] = []
    executions: dict[str, int] = {}
    start = time.perf_counter()
    step = 0

    while step < MAX_TOOL_CALLS:
        if time.perf_counter() - start > MAX_SECONDS:
            return f"Investigator stopped at time limit after {step} tool calls.", actions
        try:
            raw = llm_call(messages)
        except Exception as exc:
            logger.warning("Investigator LLM call failed: %s", exc)
            return f"Investigator LLM call failed: {exc}", actions

        decision = _parse_decision(raw)
        if decision is None:
            return f"Investigator returned unparseable output: {raw[:200]}", actions
        if decision["action"] == "done":
            return str(decision.get("summary", "Investigator finished.")), actions

        tool_name = decision.get("tool", "")
        args = decision.get("args") or {}
        if not isinstance(args, dict):
            args = {}

        sig = _signature(tool_name, args)
        if executions.get(sig, 0) >= MAX_EXECUTIONS_PER_SIGNATURE:
            return (
                f"Investigator stopping: '{tool_name}' with the same arguments "
                f"was already executed {MAX_EXECUTIONS_PER_SIGNATURE} times. "
                f"Unable to proceed without a different request.",
                actions,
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

        executions[sig] = executions.get(sig, 0) + 1
        step += 1
        actions.append(
            {"step": step, "tool": tool_name, "args": args, "status": result.get("status")}
        )
        _record_agent_step(db, record_id, step, tool_name, args, result)
        messages.append({"role": "assistant", "content": raw})
        messages.append(
            {
                "role": "user",
                "content": f"Tool result: {json.dumps(result, default=str)[:1500]}",
            }
        )

    return f"Investigator stopped at tool call limit ({MAX_TOOL_CALLS}).", actions
