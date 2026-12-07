"""Slack Incoming Webhook connector.

Sends plain-language alerts for:
  - needs_review    (flagged invoices awaiting human review)
  - saved           (approved / auto-approved invoices)
  - rejected        (invoices rejected by a human reviewer)
  - delivery_failed (when another downstream connector fails)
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


def _safe_text(value: Any, max_len: int = 160) -> str:
    """Neutralize Slack control characters and mass mentions in untrusted fields."""
    raw = str(value or "").strip()
    cleaned = (
        raw.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("@everyone", "@ everyone")
        .replace("@channel", "@ channel")
        .replace("@here", "@ here")
    )
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned


def resolve_slack_webhook(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, str]:
    """Return `(enabled, webhook_url)` respecting company isolation."""
    if company_id is not None:
        enabled, cfg = get_company_connector(db, company_id, "slack")
        url = str(cfg.get("webhook_url") or "").strip()
        if enabled or cfg:
            return enabled, url

        company = db.get(Company, company_id)
        if company is not None and company.is_creator and settings.slack_webhook_url:
            return True, settings.slack_webhook_url.strip()
        return False, ""

    env_url = settings.slack_webhook_url.strip()
    return bool(env_url), env_url


def _format_amount(payload: dict[str, Any]) -> str:
    currency = _safe_text(payload.get("currency") or "", max_len=8)
    total = _safe_text(payload.get("total") or "?", max_len=32)
    return f"{currency} {total}".strip()


def build_slack_message(
    event_kind: str,
    payload: dict[str, Any],
    *,
    detail: str | None = None,
) -> str:
    """Format a clear, non-technical Slack message for an invoice event."""
    vendor = _safe_text(payload.get("vendor") or "Unknown vendor", max_len=120)
    inv_num = _safe_text(payload.get("invoice_number") or "No number", max_len=64)
    amount = _format_amount(payload)
    filename = _safe_text(payload.get("filename") or "document", max_len=120)
    rec_id = _safe_text(payload.get("record_id") or "", max_len=48)

    if event_kind == "saved":
        return (
            f"*[AuditFlow] Approved & Saved*\n"
            f"• Vendor: {vendor}\n"
            f"• Invoice: `{inv_num}` ({amount})\n"
            f"• File: {filename}\n"
            f"• Record ID: `{rec_id}`"
        )

    if event_kind == "needs_review":
        flags = payload.get("flags") or []
        flag_lines = []
        for f in flags[:5]:
            if isinstance(f, dict):
                rule = _safe_text(f.get("rule_id") or f.get("code") or "Flag", max_len=24)
                msg = _safe_text(f.get("message") or f.get("detail") or "", max_len=160)
                flag_lines.append(f"  - *{rule}*: {msg}")
            else:
                flag_lines.append(f"  - {_safe_text(f, max_len=160)}")
        flags_text = "\n".join(flag_lines) if flag_lines else "  - Flagged for manual review"
        return (
            f"*[AuditFlow] Needs Human Review*\n"
            f"• Vendor: {vendor}\n"
            f"• Invoice: `{inv_num}` ({amount})\n"
            f"• File: {filename}\n"
            f"• Issues:\n{flags_text}\n"
            f"• Record ID: `{rec_id}`"
        )

    if event_kind == "rejected":
        reason = _safe_text(detail or "No reason provided", max_len=240)
        return (
            f"*[AuditFlow] Invoice Rejected*\n"
            f"• Vendor: {vendor}\n"
            f"• Invoice: `{inv_num}` ({amount})\n"
            f"• Reason: {reason}\n"
            f"• Record ID: `{rec_id}`"
        )

    if event_kind == "delivery_failed":
        err = _safe_text(detail or "Delivery failed", max_len=240)
        return (
            f"*[AuditFlow] Delivery Alert*\n"
            f"• Vendor: {vendor}\n"
            f"• Invoice: `{inv_num}` ({amount})\n"
            f"• Issue: {err}\n"
            f"• Record ID: `{rec_id}`"
        )

    raise PermanentConnectorError(f"Unsupported Slack event_kind: {event_kind}")


def post_slack_webhook(
    webhook_url: str,
    text: str,
    *,
    timeout_seconds: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Send a JSON message to a Slack Incoming Webhook URL."""
    url = (webhook_url or "").strip()
    if not (url.startswith("https://") or url.startswith("http://")):
        raise PermanentConnectorError("Slack webhook URL must start with https:// or http://")

    client_kwargs: dict[str, Any] = {"timeout": timeout_seconds}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(url, json={"text": text})
    raise_for_http_status(resp, "Slack")
    return {"status_code": resp.status_code, "body": (resp.text or "")[:120]}


def send_slack_notification(
    db: Session,
    record: Record,
    *,
    event_kind: str = "saved",
    detail: str | None = None,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    """Deliver an invoice status notification to Slack with full guardrails."""
    enabled, webhook_url = resolve_slack_webhook(db, record.company_id)
    if not enabled:
        return ConnectorResult(
            ok=True,
            status="skipped",
            connector_name="slack",
            response_payload={"reason": "connector_disabled"},
        )

    if not webhook_url:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="slack",
            error_message="Slack is enabled but webhook_url is missing.",
        )

    base_payload = record_to_payload(record)
    message_text = build_slack_message(event_kind, base_payload, detail=detail)
    safe_log_payload = {
        "event_kind": event_kind,
        "record_id": base_payload["record_id"],
        "vendor": base_payload["vendor"],
        "invoice_number": base_payload["invoice_number"],
        "total": base_payload["total"],
        "currency": base_payload["currency"],
        "message_preview": message_text[:400],
    }

    connector_name = "slack" if event_kind == "saved" else f"slack:{event_kind}"
    require_approved = event_kind == "saved"
    allow_duplicate = event_kind == "delivery_failed"

    return deliver_with_guardrails(
        db,
        connector_name=connector_name,
        record=record,
        request_payload=safe_log_payload,
        require_approved=require_approved,
        allow_duplicate=allow_duplicate,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=lambda _p: post_slack_webhook(
            webhook_url,
            message_text,
            transport=transport,
        ),
    )


def verify_slack_webhook(
    webhook_url: str,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Send a lightweight verification ping from Settings -> Test."""
    if not webhook_url.strip():
        return {"ok": False, "message": "Slack webhook URL is missing."}
    try:
        post_slack_webhook(
            webhook_url,
            "*[AuditFlow]* Test connection succeeded — Slack alerts are active.",
            transport=transport,
        )
        return {"ok": True, "message": "Slack test alert sent successfully."}
    except Exception as exc:
        return {"ok": False, "message": f"Slack test failed: {exc}"}
