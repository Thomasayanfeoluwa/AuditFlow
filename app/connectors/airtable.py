"""Approved invoice rows in Airtable through Composio Managed Auth."""

from __future__ import annotations

import json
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

AIRTABLE_API = "https://api.airtable.com/v0"
IDEMPOTENCY_FIELD = "Ledgewise Record ID"


def _record_fields(payload: dict[str, Any]) -> dict[str, Any]:
    fields = {
        IDEMPOTENCY_FIELD: str(payload["record_id"]),
        "Vendor": str(payload.get("vendor") or ""),
        "Invoice Number": str(payload.get("invoice_number") or ""),
        "Invoice Date": str(payload.get("invoice_date") or ""),
        "Currency": str(payload.get("currency") or ""),
        "Subtotal": payload.get("subtotal"),
        "Tax": payload.get("tax"),
        "Total": payload.get("total"),
        "Approval Status": str(payload.get("status") or ""),
        "Line Items": json.dumps(payload.get("line_items") or [], ensure_ascii=True),
        "Flags": json.dumps(payload.get("flags") or [], ensure_ascii=True),
    }
    return {
        key: value
        for key, value in fields.items()
        if value is not None and value != ""
    }


def push_record_to_airtable(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    enabled, config = get_company_connector(db, record.company_id, "airtable")
    if not enabled:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="airtable",
            error_message="Airtable is not enabled for this workspace.",
        )

    payload = record_to_payload(record)

    def send(_request_payload: dict[str, Any]) -> dict[str, Any]:
        if str(config.get("auth_method") or "").lower() != "composio":
            raise PermanentConnectorError(
                "Airtable delivery requires a Composio-connected account."
            )
        base_id = str(config.get("base_id") or "").strip()
        table_id = str(config.get("table_id") or "").strip()
        if not base_id or not table_id:
            raise PermanentConnectorError(
                "Configure an Airtable base ID and table ID before sending approved invoices."
            )
        endpoint = (
            f"{AIRTABLE_API}/{quote(base_id, safe='')}/"
            f"{quote(table_id, safe='')}"
        )
        _, client = create_provider_client(
            db, record.company_id, "airtable", transport=transport
        )
        with client:
            existing_response = client.get(
                endpoint,
                params={
                    "maxRecords": 1,
                    "filterByFormula": (
                        f"{{{IDEMPOTENCY_FIELD}}}='{payload['record_id']}'"
                    ),
                },
            )
            raise_for_http_status(existing_response, "Airtable idempotency lookup")
            existing = (existing_response.json() or {}).get("records") or []
            if existing:
                external_id = str(existing[0].get("id") or "")
                if external_id:
                    return {"external_id": external_id, "deduplicated": True}

            response = client.post(
                endpoint,
                json={"fields": _record_fields(payload)},
                params={"typecast": "true"},
            )
            raise_for_http_status(response, "Airtable record create")
            data = response.json() or {}
            external_id = str(data.get("id") or "")
            if not external_id:
                raise PermanentConnectorError(
                    "Airtable did not return a created record ID."
                )
            return {"external_id": external_id, "airtable_record_id": external_id}

    return deliver_with_guardrails(
        db,
        connector_name="airtable",
        record=record,
        request_payload=payload,
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=send,
    )
