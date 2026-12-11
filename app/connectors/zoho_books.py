"""Zoho Books bill delivery through Composio Managed Auth."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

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
from app.connectors.composio_client import COMPOSIO_PROVIDER_HOSTS
from app.connectors.provider_common import create_provider_client
from app.db.models import Record


def _api_base(config: dict[str, Any]) -> str:
    domain = str(config.get("api_domain") or "www.zohoapis.com").strip().lower()
    if domain not in COMPOSIO_PROVIDER_HOSTS["zoho_books"]:
        raise PermanentConnectorError(
            "Zoho Books API domain is not supported. Use your Zoho data-center host."
        )
    return f"https://{domain}/books/v3"


def _response_data(response: httpx.Response, operation: str) -> dict[str, Any]:
    raise_for_http_status(response, operation)
    body = response.json() or {}
    if int(body.get("code") or 0) != 0:
        raise PermanentConnectorError(
            f"{operation}: {body.get('message') or 'Zoho Books API error'}"
        )
    return body


def _find_vendor(
    client: httpx.Client,
    base: str,
    organization_id: str,
    vendor_name: str,
    configured_vendor_id: str,
) -> str:
    if configured_vendor_id:
        return configured_vendor_id
    response = client.get(
        f"{base}/contacts",
        params={
            "organization_id": organization_id,
            "contact_type": "vendor",
            "search_text": vendor_name,
            "per_page": 200,
        },
    )
    data = _response_data(response, "Zoho Books vendor lookup")
    matches = [
        item
        for item in data.get("contacts") or []
        if str(item.get("contact_name") or "").strip().casefold()
        == vendor_name.strip().casefold()
        and str(item.get("contact_type") or "").lower() in {"vendor", "both"}
    ]
    if len(matches) != 1:
        raise PermanentConnectorError(
            "Zoho Books requires one exact vendor match. Configure vendor_id or "
            "resolve duplicate/missing vendor records."
        )
    return str(matches[0].get("contact_id") or "")


def _decimal(value: object, field: str) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise PermanentConnectorError(
            f"Ledgewise {field} is not a valid amount."
        ) from exc
    if not amount.is_finite() or amount < 0:
        raise PermanentConnectorError(f"Ledgewise {field} is not a valid amount.")
    return amount


def _find_existing_bill(
    client: httpx.Client,
    base: str,
    organization_id: str,
    vendor_id: str,
    bill_number: str,
) -> dict[str, Any] | None:
    page = 1
    while page <= 100:
        response = client.get(
            f"{base}/bills",
            params={
                "organization_id": organization_id,
                "vendor_id": vendor_id,
                "page": page,
                "per_page": 200,
            },
        )
        data = _response_data(response, "Zoho Books duplicate bill lookup")
        matches = [
            bill
            for bill in data.get("bills") or []
            if str(bill.get("bill_number") or "") == bill_number
            and str(bill.get("vendor_id") or "") == vendor_id
        ]
        if len(matches) > 1:
            raise PermanentConnectorError(
                "Multiple Zoho Books bills already match this vendor and invoice "
                "number. Resolve the duplicates before retrying."
            )
        if matches:
            return matches[0]

        bills = data.get("bills") or []
        page_context = data.get("page_context") or {}
        has_more = str(page_context.get("has_more_page") or "").lower() == "true"
        if has_more:
            page += 1
            continue
        if len(bills) >= 200 and not page_context:
            raise PermanentConnectorError(
                "Zoho Books omitted pagination metadata for a full bill page; "
                "duplicate safety cannot be established."
            )
        return None
    raise PermanentConnectorError(
        "Zoho Books has more than 20,000 bills for this vendor; duplicate safety "
        "cannot be established."
    )


def push_record_to_zoho_books(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    enabled, config = get_company_connector(db, record.company_id, "zoho_books")
    if not enabled:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="zoho_books",
            error_message="Zoho Books is not enabled for this workspace.",
        )

    payload = record_to_payload(record)

    def send(_request_payload: dict[str, Any]) -> dict[str, Any]:
        if str(config.get("auth_method") or "").lower() != "composio":
            raise PermanentConnectorError(
                "Zoho Books delivery requires a Composio-connected account."
            )
        organization_id = str(config.get("organization_id") or "").strip()
        account_id = str(config.get("account_id") or "").strip()
        vendor_name = str(payload.get("vendor") or "").strip()
        if not organization_id or not account_id:
            raise PermanentConnectorError(
                "Configure Zoho Books organization_id and expense account_id before "
                "sending approved invoices."
            )
        if not vendor_name:
            raise PermanentConnectorError(
                "The approved invoice has no vendor name for Zoho Books."
            )
        total = _decimal(payload.get("total"), "total")
        invoice_number = str(payload.get("invoice_number") or "").strip()
        bill_number = invoice_number or str(payload["record_id"])
        base = _api_base(config)
        _, client = create_provider_client(
            db, record.company_id, "zoho_books", transport=transport
        )
        with client:
            vendor_id = _find_vendor(
                client,
                base,
                organization_id,
                vendor_name,
                str(config.get("vendor_id") or "").strip(),
            )
            existing = _find_existing_bill(
                client, base, organization_id, vendor_id, bill_number
            )
            if existing is not None:
                bill_id = str(existing.get("bill_id") or "")
                existing_total = _decimal(existing.get("total"), "Zoho Books bill total")
                if existing_total != total:
                    raise PermanentConnectorError(
                        "A Zoho Books bill with this vendor and invoice number already "
                        "exists, but its total differs from the approved invoice."
                    )
                return {
                    "external_id": bill_id,
                    "zoho_bill_id": bill_id,
                    "zoho_status": str(existing.get("status") or ""),
                    "our_total": str(total),
                    "zoho_total": str(existing_total),
                    "deduplicated": True,
                }

            description = str(payload.get("filename") or "Ledgewise verified invoice")
            line_items = payload.get("line_items") or []
            if line_items:
                description += ": " + "; ".join(
                    str(item.get("description") or "")[:120]
                    for item in line_items[:10]
                    if item.get("description")
                )
            bill_body: dict[str, Any] = {
                "vendor_id": vendor_id,
                "bill_number": bill_number,
                "reference_number": f"Ledgewise:{payload['record_id']}",
                "line_items": [
                    {
                        "account_id": account_id,
                        "description": description[:500],
                        "quantity": 1,
                        "rate": float(total),
                    }
                ],
            }
            if payload.get("invoice_date"):
                bill_body["date"] = str(payload["invoice_date"])
            if payload.get("currency"):
                bill_body["currency_code"] = str(payload["currency"])

            create_response = client.post(
                f"{base}/bills",
                params={"organization_id": organization_id},
                json=bill_body,
            )
            created = _response_data(create_response, "Zoho Books bill create")
            bill = created.get("bill") or {}
            bill_id = str(bill.get("bill_id") or "")
            if not bill_id:
                raise PermanentConnectorError(
                    "Zoho Books did not return a created bill ID."
                )
            bill_total = _decimal(bill.get("total"), "Zoho Books bill total")
            if bill_total != total:
                raise PermanentConnectorError(
                    "Zoho Books created a bill with a different total. "
                    "Review the bill before retrying."
                )
            return {
                "external_id": bill_id,
                "zoho_bill_id": bill_id,
                "zoho_status": str(bill.get("status") or "draft"),
                "our_total": str(total),
                "zoho_total": str(bill_total),
            }

    return deliver_with_guardrails(
        db,
        connector_name="zoho_books",
        record=record,
        request_payload=payload,
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=send,
    )
