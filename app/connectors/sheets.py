"""Google Sheets connector via an Apps Script Web App webhook.

Security & reliability rules:
  - Requires a `webhook_url` and `shared_token` (checked by Apps Script).
  - Never stores `webhook_url` or `shared_token` in `connector_log`.
  - Neutralizes spreadsheet formula prefixes (=, +, -, @) on text cells.
  - Uses `follow_redirects=True` (required by Google Apps Script /macros/s/.../exec).
  - Enforces approval + idempotency + retries via `deliver_with_guardrails()`.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.base import (
    ConnectorResult,
    PermanentConnectorError,
    deliver_with_guardrails,
    get_company_connector,
    raise_for_http_status,
    record_to_payload,
)
from app.db.models import Company, Record

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value: Any) -> str:
    """Prevent spreadsheet formula injection on untrusted text values."""
    text = str(value or "").strip()
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def resolve_sheets_settings(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, str, str]:
    """Return `(enabled, webhook_url, shared_token)` respecting company isolation."""
    if company_id is not None:
        enabled, cfg = get_company_connector(db, company_id, "sheets")
        url = str(cfg.get("webhook_url") or "").strip()
        token = str(cfg.get("shared_token") or "").strip()
        if enabled or cfg:
            return enabled, url, token

        company = db.get(Company, company_id)
        if company is not None and company.is_creator and settings.sheet_webhook_url:
            return (
                True,
                settings.sheet_webhook_url.strip(),
                settings.sheet_webhook_token.strip(),
            )
        return False, "", ""

    return False, "", ""

    env_url = settings.sheet_webhook_url.strip()
    env_token = settings.sheet_webhook_token.strip()
    return bool(env_url), env_url, env_token


def build_sheet_row(payload: dict[str, Any]) -> dict[str, Any]:
    """Build the clean, formula-safe row dictionary sent to Google Sheets."""
    return {
        "record_id": str(payload.get("record_id") or ""),
        "vendor": _safe_cell(payload.get("vendor") or ""),
        "invoice_number": _safe_cell(payload.get("invoice_number") or ""),
        "invoice_date": str(payload.get("invoice_date") or ""),
        "currency": _safe_cell(payload.get("currency") or ""),
        "subtotal": payload.get("subtotal") or "0.00",
        "tax": payload.get("tax") or "0.00",
        "total": payload.get("total") or "0.00",
        "status": str(payload.get("status") or ""),
        "filename": _safe_cell(payload.get("filename") or ""),
    }


def post_sheets_webhook(
    webhook_url: str,
    shared_token: str,
    body: dict[str, Any],
    *,
    timeout_seconds: float = 15.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """POST a row (or ping) to the Google Apps Script Web App."""
    url = (webhook_url or "").strip()
    if not (url.startswith("https://") or url.startswith("http://")):
        raise PermanentConnectorError(
            "Google Sheets webhook URL must start with https:// or http://"
        )
    if not (shared_token or "").strip():
        raise PermanentConnectorError(
            "Google Sheets shared_token is required for security."
        )

    wire_payload = {**body, "token": shared_token.strip()}
    client_kwargs: dict[str, Any] = {
        "timeout": timeout_seconds,
        "follow_redirects": True,
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(url, json=wire_payload)
    raise_for_http_status(resp, "Google Sheets")

    try:
        data = resp.json()
    except Exception:
        data = {"status_code": resp.status_code, "raw": (resp.text or "")[:200]}

    if isinstance(data, dict) and data.get("ok") is False:
        raise PermanentConnectorError(
            str(data.get("error") or "Google Sheets script rejected the request.")
        )

    return data if isinstance(data, dict) else {"result": data}


def send_to_sheets(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    """Append an approved invoice row to Google Sheets with full guardrails."""
    enabled, webhook_url, shared_token = resolve_sheets_settings(
        db, record.company_id
    )
    if not enabled:
        return ConnectorResult(
            ok=True,
            status="skipped",
            connector_name="sheets",
            response_payload={"reason": "connector_disabled"},
        )

    if not webhook_url or not shared_token:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="sheets",
            error_message="Google Sheets is enabled but webhook_url or shared_token is missing.",
        )

    base_payload = record_to_payload(record)
    row_data = build_sheet_row(base_payload)

    return deliver_with_guardrails(
        db,
        connector_name="sheets",
        record=record,
        request_payload=row_data,  # Never includes webhook_url or shared_token
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=lambda row: post_sheets_webhook(
            webhook_url,
            shared_token,
            {"action": "append_row", "row": row},
            transport=transport,
        ),
    )


def verify_sheets_webhook(
    webhook_url: str,
    shared_token: str,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Verify the Apps Script Web App URL and shared token from Settings -> Test."""
    if not (webhook_url or "").strip() or not (shared_token or "").strip():
        return {
            "ok": False,
            "message": "Google Sheets webhook URL and shared token are both required.",
        }
    try:
        post_sheets_webhook(
            webhook_url,
            shared_token,
            {"action": "ping"},
            transport=transport,
        )
        return {"ok": True, "message": "Google Sheets connection verified."}
    except Exception as exc:
        return {"ok": False, "message": f"Google Sheets test failed: {exc}"}
