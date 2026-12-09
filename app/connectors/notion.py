"""Approved invoice audit notes in Notion through Composio Managed Auth."""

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

NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"


def _text(value: object, limit: int = 1800) -> str:
    return str(value or "")[:limit]


def push_record_to_notion(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    enabled, config = get_company_connector(db, record.company_id, "notion")
    if not enabled:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="notion",
            error_message="Notion is not enabled for this workspace.",
        )

    payload = record_to_payload(record)

    def send(_request_payload: dict[str, Any]) -> dict[str, Any]:
        if str(config.get("auth_method") or "").lower() != "composio":
            raise PermanentConnectorError(
                "Notion delivery requires a Composio-connected account."
            )
        parent_page_id = str(config.get("parent_page_id") or "").strip()
        if not parent_page_id:
            raise PermanentConnectorError(
                "Configure a Notion parent page ID before sending approved invoices."
            )
        title = (
            f"{payload.get('vendor') or 'Unknown vendor'} — "
            f"{payload.get('invoice_number') or payload['record_id']}"
        )
        details = [
            f"Vendor: {_text(payload.get('vendor'), 120)}",
            f"Invoice number: {_text(payload.get('invoice_number'), 120)}",
            f"Invoice date: {_text(payload.get('invoice_date'), 32)}",
            f"Total: {_text(payload.get('currency'), 8)} {_text(payload.get('total'), 32)}",
            f"Approval status: {_text(payload.get('status'), 40)}",
            f"AuditFlow record ID: {payload['record_id']}",
        ]
        children = [
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [
                        {"type": "text", "text": {"content": line[:1800]}}
                    ]
                },
            }
            for line in details
        ]
        _, client = create_provider_client(
            db, record.company_id, "notion", transport=transport
        )
        with client:
            response = client.post(
                f"{NOTION_API}/pages",
                headers={"Notion-Version": NOTION_VERSION},
                json={
                    "parent": {"page_id": quote(parent_page_id, safe="")},
                    "properties": {
                        "title": {
                            "title": [
                                {"type": "text", "text": {"content": title[:1800]}}
                            ]
                        }
                    },
                    "children": children,
                },
            )
            raise_for_http_status(response, "Notion page create")
            data = response.json() or {}
            page_id = str(data.get("id") or "")
            if not page_id:
                raise PermanentConnectorError("Notion did not return a created page ID.")
            return {"external_id": page_id, "notion_page_id": page_id}

    return deliver_with_guardrails(
        db,
        connector_name="notion",
        record=record,
        request_payload=payload,
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=send,
    )
