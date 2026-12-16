"""Shared connector guardrails: idempotency, retries, logging, and payload shaping.

Every external connector (Slack, Google Sheets, Excel, Word, Xero) routes its
delivery through `deliver_with_guardrails()` so that:
  1. Unapproved records cannot be pushed to financial/export targets.
  2. A record is never delivered twice to the same connector (idempotent via ConnectorLog).
  3. Only transient errors (timeouts, 429, 5xx, file locks) are retried.
  4. Every attempt is recorded in `connector_log` and `audit_events`.
  5. Delivery failures never mutate or roll back the saved invoice Record.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    wait_none,
)

from app.connectors.crypto import decrypt_config, encrypt_config
from app.db.models import AuditEvent, CompanyConnector, ConnectorLog, Record

logger = logging.getLogger("app.connectors.base")

APPROVED_RECORD_STATUSES = frozenset({"approved", "auto_approved"})


class TransientConnectorError(Exception):
    """Temporary error worth retrying (network timeout, 429, 5xx, file lock)."""


class PermanentConnectorError(Exception):
    """Non-retryable error (bad credentials, 4xx validation, missing config)."""


@dataclass
class ConnectorResult:
    """Standard outcome returned by every connector delivery call."""

    ok: bool
    status: str  # "success" | "failed" | "skipped"
    connector_name: str
    attempts: int = 0
    external_id: str | None = None
    response_payload: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None


def _extract_error_summary(response: httpx.Response) -> str:
    text = response.text or ""
    try:
        data = response.json()
    except Exception:
        return text[:300]
    if isinstance(data, dict):
        msgs: list[str] = []
        for el in data.get("Elements") or []:
            if not isinstance(el, dict):
                continue
            for ve in el.get("ValidationErrors") or []:
                if isinstance(ve, dict) and ve.get("Message"):
                    msgs.append(str(ve["Message"]))
            for li in el.get("LineItems") or []:
                if not isinstance(li, dict):
                    continue
                for ve in li.get("ValidationErrors") or []:
                    if isinstance(ve, dict) and ve.get("Message"):
                        msgs.append(str(ve["Message"]))
        if msgs:
            return "; ".join(dict.fromkeys(msgs))[:500]
    return text[:300]


def raise_for_http_status(response: httpx.Response, service_name: str) -> None:
    """Classify an HTTP response into OK, transient retry, or permanent failure."""
    code = response.status_code
    if 200 <= code < 300:
        return

    snippet = _extract_error_summary(response)
    msg = f"{service_name} returned HTTP {code}: {snippet}".strip()
    if code == 429 or 500 <= code < 600:
        raise TransientConnectorError(msg)
    raise PermanentConnectorError(msg)


def get_company_connector(
    db: Session,
    company_id: uuid.UUID | None,
    connector_type: str,
) -> tuple[bool, dict[str, Any]]:
    """Return `(enabled, decrypted_config_dict)` for a company's connector from DB."""
    if company_id is None:
        return False, {}

    row = db.scalar(
        select(CompanyConnector).where(
            CompanyConnector.company_id == company_id,
            CompanyConnector.connector_type == connector_type,
        )
    )
    if row is None:
        return False, {}
    return bool(row.enabled), decrypt_config(row.config)


def persist_connector_updates(
    db: Session,
    company_id: uuid.UUID | None,
    connector_type: str,
    updates: dict[str, Any],
) -> None:
    """Merge plaintext updates (such as refreshed tokens) and encrypt secrets at rest."""
    if company_id is None:
        return
    row = db.scalar(
        select(CompanyConnector).where(
            CompanyConnector.company_id == company_id,
            CompanyConnector.connector_type == connector_type,
        )
    )
    if row is None:
        return
    plain = decrypt_config(row.config)
    plain.update(updates)
    row.config = encrypt_config(plain)
    db.commit()


def already_delivered(
    db: Session,
    record_id: uuid.UUID | None,
    connector_name: str,
) -> bool:
    """Idempotency guard: True if this record already succeeded for this connector."""
    if record_id is None:
        return False
    existing = db.scalar(
        select(ConnectorLog.id).where(
            ConnectorLog.record_id == record_id,
            ConnectorLog.connector_name == connector_name,
            ConnectorLog.status == "success",
        )
    )
    return existing is not None


def record_to_payload(record: Record) -> dict[str, Any]:
    """Convert an ORM Record (+ Document + LineItems) into a safe JSON dict."""
    doc = getattr(record, "document", None)
    items = getattr(record, "line_items", None) or []
    return {
        "record_id": str(record.id),
        "company_id": str(record.company_id) if record.company_id else None,
        "filename": doc.filename if doc else None,
        "uploaded_by": doc.uploaded_by if doc else None,
        "batch_id": str(doc.batch_id) if doc and doc.batch_id else None,
        "vendor": record.vendor,
        "invoice_number": record.invoice_number,
        "invoice_date": record.invoice_date.isoformat() if record.invoice_date else None,
        "currency": record.currency,
        "subtotal": str(record.subtotal) if record.subtotal is not None else None,
        "tax": str(record.tax) if record.tax is not None else None,
        "total": str(record.total) if record.total is not None else None,
        "status": record.status,
        "flags": list(record.flags or []),
        "line_items": [
            {
                "position": li.position,
                "description": li.description,
                "quantity": str(li.quantity) if li.quantity is not None else None,
                "unit_price": str(li.unit_price) if li.unit_price is not None else None,
                "amount": str(li.amount) if li.amount is not None else None,
            }
            for li in items
        ],
    }


def _write_log(
    db: Session,
    *,
    record_id: uuid.UUID | None,
    connector_name: str,
    status: str,
    attempt: int,
    request_payload: dict[str, Any] | None,
    response_payload: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> None:
    row = ConnectorLog(
        record_id=record_id,
        connector_name=connector_name,
        status=status,
        attempt=attempt,
        request_payload=request_payload,
        response_payload=response_payload,
        error_message=error_message,
    )
    db.add(row)


def deliver_with_guardrails(
    db: Session,
    *,
    connector_name: str,
    record: Record | None,
    send_fn: Callable[[dict[str, Any]], dict[str, Any] | None],
    request_payload: dict[str, Any] | None = None,
    require_approved: bool = True,
    allow_duplicate: bool = False,
    max_attempts: int = 3,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
) -> ConnectorResult:
    """Execute a connector send with approval, idempotency, retry, and logging.

    Never raises out on delivery failure — logs to `connector_log` and
    `audit_events` and returns a `ConnectorResult`.
    """
    record_id = record.id if record is not None else None
    company_id = record.company_id if record is not None else None

    if require_approved and (
            record is None or record.status not in APPROVED_RECORD_STATUSES
        ):
            status_val = record.status if record is not None else "missing"
            msg = f"Record must be approved before delivery (current status: {status_val})"
            _write_log(
                db,
                record_id=record_id,
                connector_name=connector_name,
                status="failed",
                attempt=0,
                request_payload=request_payload,
                error_message=msg,
            )
            db.commit()
            return ConnectorResult(
                ok=False,
                status="failed",
                connector_name=connector_name,
                attempts=0,
                error_message=msg,
            )

    if not allow_duplicate and already_delivered(db, record_id, connector_name):
        return ConnectorResult(
            ok=True,
            status="skipped",
            connector_name=connector_name,
            attempts=0,
            response_payload={"reason": "already_delivered"},
        )

    payload = (
        dict(request_payload)
        if request_payload is not None
        else (record_to_payload(record) if record is not None else {})
    )

    attempt_counter = 0

    def _before_sleep(retry_state: RetryCallState) -> None:
        exc = retry_state.outcome.exception() if retry_state.outcome else None
        _write_log(
            db,
            record_id=record_id,
            connector_name=connector_name,
            status="retrying",
            attempt=retry_state.attempt_number,
            request_payload=payload,
            error_message=str(exc) if exc else "transient error",
        )
        db.commit()

    wait_policy = (
        wait_none()
        if fast_retry_for_tests
        else wait_exponential(multiplier=0.5, min=0.5, max=4.0)
    )

    try:
        resp_data: dict[str, Any] = {}
        for attempt in Retrying(
            stop=stop_after_attempt(max(1, max_attempts)),
            wait=wait_policy,
            retry=retry_if_exception_type(
                (TransientConnectorError, httpx.TimeoutException, httpx.ConnectError)
            ),
            before_sleep=_before_sleep,
            reraise=True,
        ):
            with attempt:
                attempt_counter = attempt.retry_state.attempt_number
                resp_data = send_fn(payload) or {}

        _write_log(
            db,
            record_id=record_id,
            connector_name=connector_name,
            status="success",
            attempt=attempt_counter,
            request_payload=payload,
            response_payload=resp_data,
        )
        db.add(
            AuditEvent(
                record_id=record_id,
                company_id=company_id,
                event_type="connector.success",
                actor=actor,
                payload={
                    "connector": connector_name,
                    "attempts": attempt_counter,
                    "external_id": resp_data.get("external_id"),
                },
            )
        )
        db.commit()
        return ConnectorResult(
            ok=True,
            status="success",
            connector_name=connector_name,
            attempts=attempt_counter,
            external_id=resp_data.get("external_id"),
            response_payload=resp_data,
        )

    except Exception as exc:
        err_msg = str(exc) or exc.__class__.__name__
        logger.warning(
            "Connector %s failed for record %s after %s attempt(s): %s",
            connector_name,
            record_id,
            attempt_counter or 1,
            err_msg,
        )
        _write_log(
            db,
            record_id=record_id,
            connector_name=connector_name,
            status="failed",
            attempt=attempt_counter or 1,
            request_payload=payload,
            error_message=err_msg,
        )
        db.add(
            AuditEvent(
                record_id=record_id,
                company_id=company_id,
                event_type="connector.failed",
                actor=actor,
                payload={
                    "connector": connector_name,
                    "attempts": attempt_counter or 1,
                    "error": err_msg[:300],
                },
            )
        )
        db.commit()
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name=connector_name,
            attempts=attempt_counter or 1,
            error_message=err_msg,
        )
