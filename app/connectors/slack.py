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
from urllib.parse import urlencode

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
from app.connectors.composio_client import transport_for_composio_connector
from app.db.models import Company, Record

SLACK_AUTH_URL = "https://slack.com/oauth/v2/authorize"
SLACK_TOKEN_URL = "https://slack.com/api/oauth.v2.access"
SLACK_SCOPES = (
    "incoming-webhook,channels:read,channels:history,files:read,users:read"
)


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

    return False, ""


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
            f"*[Ledgewise] Approved & Saved*\n"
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
            f"*[Ledgewise] Needs Human Review*\n"
            f"• Vendor: {vendor}\n"
            f"• Invoice: `{inv_num}` ({amount})\n"
            f"• File: {filename}\n"
            f"• Issues:\n{flags_text}\n"
            f"• Record ID: `{rec_id}`"
        )

    if event_kind == "rejected":
        reason = _safe_text(detail or "No reason provided", max_len=240)
        return (
            f"*[Ledgewise] Invoice Rejected*\n"
            f"• Vendor: {vendor}\n"
            f"• Invoice: `{inv_num}` ({amount})\n"
            f"• Reason: {reason}\n"
            f"• Record ID: `{rec_id}`"
        )

    if event_kind == "delivery_failed":
        err = _safe_text(detail or "Delivery failed", max_len=240)
        return (
            f"*[Ledgewise] Delivery Alert*\n"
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

    _, connector_config = get_company_connector(db, record.company_id, "slack")
    use_composio = (
        str(connector_config.get("auth_method") or "").lower() == "composio"
    )
    channel_id = str(connector_config.get("channel_id") or "").strip()
    if not webhook_url and not use_composio:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="slack",
            error_message="Slack is enabled but webhook_url is missing.",
        )
    if use_composio and not channel_id:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="slack",
            error_message="Configure a Slack channel ID before sending notifications.",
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

    def send(_payload: dict[str, Any]) -> dict[str, Any]:
        if not use_composio:
            return post_slack_webhook(
                webhook_url,
                message_text,
                transport=transport,
            )
        proxy_transport = transport_for_composio_connector(
            company_id=record.company_id,
            provider="slack",
            connector_config=connector_config,
            transport=transport,
        )
        client_kwargs: dict[str, Any] = {"timeout": 10.0}
        if proxy_transport is not None:
            client_kwargs["transport"] = proxy_transport
        with httpx.Client(**client_kwargs) as client:
            response = client.post(
                "https://slack.com/api/chat.postMessage",
                json={"channel": channel_id, "text": message_text},
            )
        raise_for_http_status(response, "Slack chat.postMessage")
        data = response.json() or {}
        if not data.get("ok"):
            raise PermanentConnectorError(
                f"Slack could not post to the configured channel: "
                f"{data.get('error') or 'unknown_error'}"
            )
        return {
            "external_id": str(data.get("ts") or ""),
            "channel_id": str(data.get("channel") or channel_id),
        }

    return deliver_with_guardrails(
        db,
        connector_name=connector_name,
        record=record,
        request_payload=safe_log_payload,
        require_approved=require_approved,
        allow_duplicate=allow_duplicate,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=send,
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
            "*[Ledgewise]* Test connection succeeded — Slack alerts are active.",
            transport=transport,
        )
        return {"ok": True, "message": "Slack test alert sent successfully."}
    except Exception as exc:
        return {"ok": False, "message": f"Slack test failed: {exc}"}

def build_slack_authorize_url(
    client_id: str,
    redirect_uri: str,
    *,
    state: str,
) -> str:
    """Build Slack OAuth v2 consent URL with incoming-webhook + channel read scopes."""
    params = urlencode(
        {
            "client_id": client_id.strip(),
            "scope": SLACK_SCOPES,
            "redirect_uri": redirect_uri.strip(),
            "state": state,
        }
    )
    return f"{SLACK_AUTH_URL}?{params}"


def exchange_slack_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Exchange Slack OAuth v2 code for incoming webhook URL and bot token."""
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            SLACK_TOKEN_URL,
            data={
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "code": code,
                "redirect_uri": redirect_uri.strip(),
            },
        )
    raise_for_http_status(resp, "Slack OAuth")
    data = resp.json() or {}
    if not data.get("ok"):
        raise PermanentConnectorError(
            f"Slack OAuth failed: {data.get('error') or 'unknown_error'}"
        )

    webhook = data.get("incoming_webhook") or {}
    team = data.get("team") or {}
    return {
        "webhook_url": str(webhook.get("url") or "").strip(),
        "channel": str(webhook.get("channel") or "").strip(),
        "channel_id": str(webhook.get("channel_id") or "").strip(),
        "access_token": str(data.get("access_token") or "").strip(),
        "team_id": str(team.get("id") or "").strip(),
        "team_name": str(team.get("name") or "").strip(),
        "auth_mode": "oauth",
    }
