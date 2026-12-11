"""Microsoft Teams notifications through Composio Managed Auth."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from app.connectors.base import (
    ConnectorResult,
    PermanentConnectorError,
    deliver_with_guardrails,
    get_company_connector,
    raise_for_http_status,
    record_to_payload,
)
from app.connectors.provider_common import create_provider_client
from app.db.models import Record

GRAPH_API = "https://graph.microsoft.com/v1.0"


def _message(event_kind: str, payload: dict[str, Any], detail: str | None) -> str:
    vendor = str(payload.get("vendor") or "Unknown vendor")[:120]
    invoice = str(payload.get("invoice_number") or "No number")[:64]
    amount = f"{payload.get('currency') or ''} {payload.get('total') or '?'}".strip()
    if event_kind == "delivery_failed":
        return (
            f"Ledgewise delivery alert: {vendor}, invoice {invoice}, {amount}. "
            f"{str(detail or 'A connector delivery failed.')[:240]}"
        )
    if event_kind == "needs_review":
        return (
            f"Ledgewise review required: {vendor}, invoice {invoice}, {amount}. "
            f"Record {payload.get('record_id')}."
        )
    if event_kind == "rejected":
        return (
            f"Ledgewise invoice rejected: {vendor}, invoice {invoice}, {amount}. "
            f"{str(detail or 'No reason provided')[:240]}"
        )
    if event_kind == "saved":
        return (
            f"Ledgewise approved and saved: {vendor}, invoice {invoice}, {amount}. "
            f"Record {payload.get('record_id')}."
        )
    raise PermanentConnectorError(f"Unsupported Teams event_kind: {event_kind}")


def send_teams_notification(
    db: Session,
    record: Record,
    *,
    event_kind: str,
    detail: str | None = None,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    enabled, config = get_company_connector(db, record.company_id, "teams")
    if not enabled:
        return ConnectorResult(
            ok=True,
            status="skipped",
            connector_name="teams",
            response_payload={"reason": "connector_disabled"},
        )

    payload = record_to_payload(record)
    text = _message(event_kind, payload, detail)
    connector_name = "teams" if event_kind == "saved" else f"teams:{event_kind}"

    def send(_request_payload: dict[str, Any]) -> dict[str, Any]:
        if str(config.get("auth_method") or "").lower() != "composio":
            raise PermanentConnectorError(
                "Teams notifications require a Composio-connected account."
            )
        team_id = str(config.get("team_id") or "").strip()
        channel_id = str(config.get("channel_id") or "").strip()
        if not team_id or not channel_id:
            raise PermanentConnectorError(
                "Configure a Teams team ID and channel ID before sending notifications."
            )
        _, client = create_provider_client(
            db, record.company_id, "teams", transport=transport
        )
        with client:
            response = client.post(
                f"{GRAPH_API}/teams/{quote(team_id, safe='')}/channels/"
                f"{quote(channel_id, safe='')}/messages",
                json={"body": {"contentType": "text", "content": text}},
            )
            raise_for_http_status(response, "Microsoft Teams message")
            data = response.json() or {}
            return {
                "external_id": str(data.get("id") or ""),
                "team_id": team_id,
                "channel_id": channel_id,
            }

    return deliver_with_guardrails(
        db,
        connector_name=connector_name,
        record=record,
        request_payload={
            "event_kind": event_kind,
            "record_id": payload["record_id"],
            "vendor": payload["vendor"],
            "invoice_number": payload["invoice_number"],
            "total": payload["total"],
            "currency": payload["currency"],
        },
        require_approved=event_kind == "saved",
        allow_duplicate=event_kind == "delivery_failed",
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=send,
    )
