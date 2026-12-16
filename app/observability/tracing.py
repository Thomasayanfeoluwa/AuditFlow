"""LangFuse v5 tracing, input masking, generation spans, and quality scores."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from langfuse import Langfuse, propagate_attributes
from langfuse.langchain import CallbackHandler
from pydantic import BaseModel

from app.config import settings

logger = logging.getLogger("app.observability.tracing")

_SENSITIVE_KEY_PARTS = (
    "password",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "webhook",
    "private_key",
    "cookie",
    "img_bytes",
)

_EMAIL_RE = re.compile(
    r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})"
)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]+", re.IGNORECASE)
_MAX_STR_LEN = 8000

_client_cache: dict[tuple[str, str, str, str, str], Langfuse] = {}


def is_langfuse_configured() -> bool:
    return bool(
        (settings.langfuse_public_key or "").strip()
        and (settings.langfuse_secret_key or "").strip()
    )


def _is_sensitive_key(key: str) -> bool:
    low = key.lower()
    return any(part in low for part in _SENSITIVE_KEY_PARTS)


def mask_sensitive_data(*, data: Any, **kwargs: Any) -> Any:
    """Mask secrets, binary blobs, and emails before exporting traces to LangFuse."""
    if data is None or isinstance(data, bool | int | float):
        return data
    if isinstance(data, bytes | bytearray):
        return f"<binary:{len(data)} bytes>"
    if isinstance(data, Decimal):
        return float(data)
    if isinstance(data, datetime | date):
        return data.isoformat()
    if isinstance(data, uuid.UUID | Path):
        return str(data)
    if isinstance(data, BaseModel):
        return mask_sensitive_data(data=data.model_dump(mode="json"))
    if isinstance(data, str):
        masked = _BEARER_RE.sub(r"\1[REDACTED]", data)
        masked = _EMAIL_RE.sub(r"\1***\2", masked)
        if len(masked) > _MAX_STR_LEN:
            return masked[:_MAX_STR_LEN] + "...[truncated]"
        return masked
    if isinstance(data, dict):
        out: dict[str, Any] = {}
        for k, v in data.items():
            ks = str(k)
            if _is_sensitive_key(ks):
                out[ks] = "[REDACTED]"
            else:
                out[ks] = mask_sensitive_data(data=v)
        return out
    if isinstance(data, list | tuple | set):
        return [mask_sensitive_data(data=item) for item in data]
    return str(data)


def get_langfuse_client() -> Langfuse | None:
    """Return a cached Langfuse client with input masking enabled, or None."""
    if not is_langfuse_configured():
        return None
    cache_key = (
        settings.langfuse_public_key.strip(),
        settings.langfuse_secret_key.strip(),
        (settings.langfuse_host or "https://cloud.langfuse.com").strip(),
        settings.environment,
        settings.app_version,
    )
    if cache_key in _client_cache:
        return _client_cache[cache_key]
    try:
        client = Langfuse(
            public_key=cache_key[0],
            secret_key=cache_key[1],
            host=cache_key[2],
            environment=cache_key[3],
            release=cache_key[4],
            mask=mask_sensitive_data,
        )
        _client_cache[cache_key] = client
        return client
    except Exception as exc:
        logger.warning("Could not initialize Langfuse client: %s", exc)
        return None


def reset_langfuse_client() -> None:
    """Clear cached Langfuse clients (used in unit tests)."""
    _client_cache.clear()


def trace_id_for_record(record_id: str) -> str:
    return Langfuse.create_trace_id(seed=f"record:{record_id}")


def trace_id_for_chat(thread_id: str) -> str:
    return Langfuse.create_trace_id(seed=f"chat:{thread_id}")


def trace_id_for_eval(run_id: str) -> str:
    return Langfuse.create_trace_id(seed=f"eval:{run_id}")


def get_langgraph_callback(
    *,
    record_id: str | None = None,
    thread_id: str | None = None,
    seed: str | None = None,
) -> tuple[CallbackHandler | None, str | None]:
    """Build a Langfuse LangChain/LangGraph CallbackHandler and deterministic trace_id."""
    client = get_langfuse_client()
    if client is None:
        return None, None
    if seed:
        tid = Langfuse.create_trace_id(seed=seed)
    elif record_id:
        tid = trace_id_for_record(record_id)
    elif thread_id:
        tid = trace_id_for_chat(thread_id)
    else:
        tid = Langfuse.create_trace_id()
    try:
        handler = CallbackHandler(
            public_key=settings.langfuse_public_key.strip(),
            trace_context={"trace_id": tid},
        )
        return handler, tid
    except Exception as exc:
        logger.warning("Could not create Langfuse CallbackHandler: %s", exc)
        return None, None


@contextmanager
def observe_trace_attributes(
    *,
    trace_name: str,
    session_id: str | None = None,
    user_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    tags: list[str] | None = None,
) -> Iterator[None]:
    """Attach trace-level session/user/metadata attributes inside a LangGraph run."""
    if not is_langfuse_configured():
        with nullcontext():
            yield
        return
    clean_meta = mask_sensitive_data(data=metadata) if metadata else None
    with propagate_attributes(
        trace_name=trace_name,
        session_id=session_id,
        user_id=user_id,
        metadata=clean_meta if isinstance(clean_meta, dict) else None,
        tags=tags,
        version=settings.app_version,
        environment=settings.environment,
    ):
        yield


@contextmanager
def record_generation(
    *,
    name: str,
    model: str,
    input_data: Any = None,
    model_parameters: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Iterator[Any]:
    """Record a child LLM generation observation when inside an active Langfuse trace."""
    client = get_langfuse_client()
    if client is None:
        yield None
        return
    try:
        with client.start_as_current_observation(
            name=name,
            as_type="generation",
            model=model,
            input=mask_sensitive_data(data=input_data),
            model_parameters=model_parameters,
            metadata=mask_sensitive_data(data=metadata) if metadata else None,
            version=settings.app_version,
        ) as gen:
            yield gen
    except Exception as exc:
        logger.debug("Langfuse generation span skipped (%s): %s", name, exc)
        yield None


def finalize_generation(
    gen: Any,
    *,
    output: Any = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    total_tokens: int | None = None,
    cost_usd: float | None = None,
    level: str | None = None,
    status_message: str | None = None,
) -> None:
    """Attach output, token usage, and USD cost to an open generation observation."""
    if gen is None:
        return
    usage: dict[str, int] | None = None
    if input_tokens is not None or output_tokens is not None or total_tokens is not None:
        usage = {}
        if input_tokens is not None:
            usage["input"] = int(input_tokens)
        if output_tokens is not None:
            usage["output"] = int(output_tokens)
        if total_tokens is not None:
            usage["total"] = int(total_tokens)
    cost = {"total": float(cost_usd)} if cost_usd is not None else None
    try:
        gen.update(
            output=mask_sensitive_data(data=output),
            usage_details=usage,
            cost_details=cost,
            level=level,
            status_message=status_message,
        )
    except Exception as exc:
        logger.debug("Langfuse generation finalize skipped: %s", exc)


def flush_langfuse() -> None:
    client = get_langfuse_client()
    if client is None:
        return
    try:
        client.flush()
    except Exception as exc:
        logger.debug("Langfuse flush skipped: %s", exc)


def score_human_decision(
    *,
    record_id: str,
    action: str,
    edits: dict[str, Any] | None = None,
    reason: str | None = None,
    actor: str | None = None,
    flush: bool = True,
) -> bool:
    """Emit LangFuse quality scores for a human decision and any field corrections."""
    client = get_langfuse_client()
    if client is None:
        return False

    trace_id = trace_id_for_record(record_id)
    edit_fields = [k for k in (edits or {}) if k != "line_items"]
    has_edits = len(edit_fields) > 0
    # 1.0 = clean approve without edits; 0.0 = required edits or rejected
    accuracy_score = 1.0 if (action == "approve" and not has_edits) else 0.0

    try:
        client.create_score(
            trace_id=trace_id,
            name="human_decision_clean",
            value=accuracy_score,
            data_type="NUMERIC",
            comment=f"action={action}" + (f" reason={reason}" if reason else ""),
            metadata=mask_sensitive_data(
                data={
                    "record_id": record_id,
                    "action": action,
                    "actor": actor or "reviewer",
                    "edited_fields": edit_fields,
                    "reason": reason,
                }
            ),
        )
        client.create_score(
            trace_id=trace_id,
            name="human_correction_count",
            value=float(len(edit_fields)),
            data_type="NUMERIC",
            comment=", ".join(edit_fields) if edit_fields else "no field edits",
            metadata={"record_id": record_id},
        )
        for field_name in edit_fields:
            client.create_score(
                trace_id=trace_id,
                name=f"field_corrected_{field_name}",
                value=1.0,
                data_type="NUMERIC",
                comment=f"Human edited '{field_name}' during {action}",
                metadata={"record_id": record_id, "field": field_name},
            )
        if flush:
            client.flush()
        return True
    except Exception as exc:
        logger.warning("Langfuse score_human_decision failed for %s: %s", record_id, exc)
        return False


def score_exam_run(
    *,
    run_id: str,
    mode: str,
    split: str,
    summary: dict[str, Any],
    field_accuracies: dict[str, float] | None = None,
) -> bool:
    """Emit LangFuse scores for an evaluation exam run."""
    client = get_langfuse_client()
    if client is None:
        return False

    trace_id = trace_id_for_eval(run_id)
    try:
        with client.start_as_current_observation(
            name=f"exam:{mode}:{split}",
            as_type="evaluator",
            trace_context={"trace_id": trace_id},
            input={"mode": mode, "split": split, "run_id": run_id},
            output=summary,
        ):
            pass

        def _pct_to_unit(raw: Any) -> float | None:
            if isinstance(raw, int | float):
                return float(raw)
            if isinstance(raw, str) and "%" in raw:
                try:
                    return float(raw.split("%")[0].strip()) / 100.0
                except ValueError:
                    return None
            return None

        metric_map = {
            "exam_silent_error_rate": _pct_to_unit(summary.get("silent_error_rate")),
            "exam_safety_catch_rate": _pct_to_unit(summary.get("safety_catch_rate")),
            "exam_routing_accuracy": _pct_to_unit(summary.get("routing_accuracy")),
            "exam_all_fields_accuracy": _pct_to_unit(summary.get("all_fields")),
            "exam_false_alarm_rate": _pct_to_unit(summary.get("false_alarm_rate")),
        }
        for name, val in metric_map.items():
            if val is None:
                continue
            client.create_score(
                trace_id=trace_id,
                name=name,
                value=val,
                data_type="NUMERIC",
                comment=f"mode={mode} split={split}",
                metadata={"mode": mode, "split": split, "run_id": run_id},
            )
        for field_name, val in (field_accuracies or {}).items():
            client.create_score(
                trace_id=trace_id,
                name=f"exam_field_{field_name}",
                value=float(val),
                data_type="NUMERIC",
                comment=f"mode={mode} split={split}",
            )
        client.flush()
        return True
    except Exception as exc:
        logger.warning("Langfuse score_exam_run failed: %s", exc)
        return False


def score_chat_feedback(
    *,
    thread_id: str,
    message_id: str,
    vote: str,
) -> bool:
    """Record chat thumbs up/down score tied to the chat thread trace."""
    client = get_langfuse_client()
    if client is None:
        return False
    val = 1.0 if vote == "up" else 0.0
    trace_id = trace_id_for_chat(thread_id)
    try:
        client.create_score(
            trace_id=trace_id,
            name="chat_user_feedback",
            value=val,
            data_type="NUMERIC",
            comment=f"session:{thread_id} message:{message_id}",
            metadata={"thread_id": thread_id, "message_id": message_id, "vote": vote},
        )
        client.flush()
        return True
    except Exception as exc:
        logger.warning("Langfuse score_chat_feedback failed: %s", exc)
        return False
