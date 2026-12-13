"""Structured JSON logging with per-request and per-record context."""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from app.config import settings
from app.observability.tracing import mask_sensitive_data

_request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "ledgewise_request_id", default=None
)
_record_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "ledgewise_record_id", default=None
)
_user_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "ledgewise_user_id", default=None
)

_RESERVED_LOG_RECORD_ATTRS = frozenset({
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "message",
    "asctime",
    "taskName",
})


class JsonLogFormatter(logging.Formatter):
    """Formats every log record as a single JSON line with masked extras."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "service": "ledgewise",
            "environment": settings.environment,
            "version": settings.app_version,
        }

        req_id = _request_id_var.get()
        rec_id = _record_id_var.get()
        usr_id = _user_id_var.get()
        if req_id:
            payload["request_id"] = req_id
        if rec_id:
            payload["record_id"] = rec_id
        if usr_id:
            payload["user_id"] = usr_id

        for key, value in record.__dict__.items():
            if key in _RESERVED_LOG_RECORD_ATTRS or key.startswith("_"):
                continue
            payload[key] = mask_sensitive_data(data={key: value})[key]

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str | None = None) -> logging.Logger:
    """Attach a single JSON StreamHandler to the root logger (idempotent)."""
    resolved = (level or settings.log_level or "INFO").upper()
    numeric_level = getattr(logging, resolved, logging.INFO)

    root = logging.getLogger()
    root.setLevel(numeric_level)

    has_json_handler = any(
        getattr(h, "_ledgewise_json", False) for h in root.handlers
    )
    if not has_json_handler:
        kept: list[logging.Handler] = []
        for h in root.handlers:
            if type(h) is logging.StreamHandler:
                continue
            kept.append(h)
        root.handlers = kept

        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonLogFormatter())
        handler._ledgewise_json = True  # type: ignore[attr-defined]
        root.addHandler(handler)

    return root


@contextmanager
def bind_log_context(
    *,
    request_id: str | None = None,
    record_id: str | None = None,
    user_id: str | None = None,
) -> Iterator[None]:
    """Bind request/record/user IDs to structured JSON logs within a block."""
    tokens: list[tuple[contextvars.ContextVar[str | None], contextvars.Token[str | None]]] = []
    if request_id is not None:
        tokens.append((_request_id_var, _request_id_var.set(request_id)))
    if record_id is not None:
        tokens.append((_record_id_var, _record_id_var.set(record_id)))
    if user_id is not None:
        tokens.append((_user_id_var, _user_id_var.set(user_id)))
    try:
        yield
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)


def log_event(
    logger_obj: logging.Logger,
    level: int,
    event: str,
    message: str | None = None,
    **fields: Any,
) -> None:
    """Emit a structured log record with an explicit event name and fields."""
    logger_obj.log(
        level,
        message or event,
        extra={"event": event, **fields},
    )
