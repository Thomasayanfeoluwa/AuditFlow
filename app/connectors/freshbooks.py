"""FreshBooks expense and unpaid-bill delivery through Composio Managed Auth."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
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

FRESHBOOKS_API = "https://api.freshbooks.com/accounting/account"


def _result(response: httpx.Response, operation: str) -> dict[str, Any]:
    raise_for_http_status(response, operation)
    body = response.json() or {}
    result = ((body.get("response") or {}).get("result") or {})
    if not isinstance(result, dict):
        raise PermanentConnectorError(
            f"{operation}: FreshBooks returned an unexpected response."
        )
    return result


def _amount(value: object, field: str) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise PermanentConnectorError(
            f"AuditFlow {field} is not a valid amount."
        ) from exc
    if not amount.is_finite() or amount < 0:
        raise PermanentConnectorError(f"AuditFlow {field} is not a valid amount.")
    return amount


def _category_id(value: str) -> int:
    try:
        category_id = int(value)
    except ValueError as exc:
        raise PermanentConnectorError(
            "FreshBooks category_id must be a positive integer."
        ) from exc
    if category_id < 1:
        raise PermanentConnectorError(
            "FreshBooks category_id must be a positive integer."
        )
    return category_id


def _resolve_vendor(
    client: httpx.Client, account_id: str, vendor_name: str
) -> str:
    endpoint = (
        f"{FRESHBOOKS_API}/{quote(account_id, safe='')}/bill_vendors/bill_vendors"
    )
    matches: list[dict[str, Any]] = []
    page = 1
    while page <= 100:
        result = _result(
            client.get(endpoint, params={"page": page, "per_page": 100}),
            "FreshBooks vendor lookup",
        )
        matches.extend(
            vendor
            for vendor in result.get("bill_vendors") or []
            if str(vendor.get("vendor_name") or "").strip().casefold()
            == vendor_name.strip().casefold()
            and str(vendor.get("vis_state", "0")) == "0"
        )
        pages = int(result.get("pages") or page)
        if page >= pages or not result.get("bill_vendors"):
            break
        page += 1
    else:
        raise PermanentConnectorError(
            "FreshBooks has more than 10,000 vendors; an exact match cannot be established."
        )
    if len(matches) != 1:
        raise PermanentConnectorError(
            "FreshBooks requires one exact vendor match. Create or resolve the "
            "vendor in FreshBooks before pushing this invoice."
        )
    vendor_id = str(matches[0].get("vendorid") or "")
    if not vendor_id:
        raise PermanentConnectorError("FreshBooks vendor did not return a vendor ID.")
    return vendor_id


def _existing_bill(
    client: httpx.Client,
    account_id: str,
    vendor_id: str,
    bill_number: str,
    expected_total: Decimal,
) -> dict[str, Any] | None:
    endpoint = f"{FRESHBOOKS_API}/{quote(account_id, safe='')}/bills/bills"
    page = 1
    while page <= 100:
        result = _result(
            client.get(
                endpoint,
                params={
                    "vendorid": vendor_id,
                    "page": page,
                    "per_page": 100,
                },
            ),
            "FreshBooks bill duplicate lookup",
        )
        bills = result.get("bills") or []
        for bill in bills:
            if (
                str(bill.get("vendorid") or "") == vendor_id
                and str(bill.get("bill_number") or "") == bill_number
            ):
                total = _amount(
                    (bill.get("total_amount") or {}).get("amount"),
                    "FreshBooks bill total",
                )
                if total != expected_total:
                    raise PermanentConnectorError(
                        "A FreshBooks bill already exists for this vendor and invoice "
                        "number, but its total differs from the approved invoice."
                    )
                return bill
        pages = int(result.get("pages") or page)
        if page >= pages or not bills:
            return None
        page += 1
    raise PermanentConnectorError(
        "FreshBooks has more than 10,000 bills for this vendor; duplicate safety "
        "cannot be established."
    )


def _push_bill(
    client: httpx.Client,
    *,
    account_id: str,
    vendor_id: str,
    category_id: str,
    payload: dict[str, Any],
    total: Decimal,
) -> dict[str, Any]:
    bill_number = str(payload.get("invoice_number") or "").strip()
    if not bill_number:
        bill_number = f"AF-{str(payload['record_id']).replace('-', '')[:24]}"
    existing = _existing_bill(
        client, account_id, vendor_id, bill_number, total
    )
    if existing is not None:
        return {
            "external_id": str(existing.get("id") or ""),
            "freshbooks_bill_id": str(existing.get("id") or ""),
            "freshbooks_status": str(existing.get("status") or ""),
            "our_total": str(total),
            "freshbooks_total": str(
                (existing.get("total_amount") or {}).get("amount") or ""
            ),
            "deduplicated": True,
        }

    currency = str(payload.get("currency") or "").upper()
    if len(currency) != 3:
        raise PermanentConnectorError(
            "A three-letter currency code is required for a FreshBooks bill."
        )
    line_descriptions = [
        str(item.get("description") or "").strip()[:120]
        for item in payload.get("line_items") or []
        if str(item.get("description") or "").strip()
    ]
    description = "AuditFlow verified invoice"
    if line_descriptions:
        description += ": " + "; ".join(line_descriptions[:10])
    bill: dict[str, Any] = {
        "vendorid": vendor_id,
        "bill_number": bill_number,
        "issue_date": str(payload.get("invoice_date") or ""),
        "currency_code": currency,
        "lines": [
            {
                "categoryid": _category_id(category_id),
                "description": description[:500],
                "quantity": 1,
                "unit_cost": {"amount": str(total), "code": currency},
            }
        ],
    }
    if not bill["issue_date"]:
        bill.pop("issue_date")
    response = client.post(
        f"{FRESHBOOKS_API}/{quote(account_id, safe='')}/bills/bills",
        json={"bill": bill},
    )
    result = _result(response, "FreshBooks bill create")
    created = result.get("bill") or {}
    bill_id = str(created.get("id") or "")
    if not bill_id:
        raise PermanentConnectorError("FreshBooks did not return a created bill ID.")
    created_total = _amount(
        (created.get("total_amount") or {}).get("amount"),
        "FreshBooks bill total",
    )
    if created_total != total:
        raise PermanentConnectorError(
            "FreshBooks created a bill with a different total. Review the bill before retrying."
        )
    return {
        "external_id": bill_id,
        "freshbooks_bill_id": bill_id,
        "freshbooks_status": str(created.get("status") or "unpaid"),
        "our_total": str(total),
        "freshbooks_total": str(created_total),
    }


def _push_expense(
    client: httpx.Client,
    *,
    account_id: str,
    category_id: str,
    payload: dict[str, Any],
    total: Decimal,
) -> dict[str, Any]:
    currency = str(payload.get("currency") or "").upper()
    if len(currency) != 3:
        raise PermanentConnectorError(
            "A three-letter currency code is required for a FreshBooks expense."
        )
    record_id = str(payload["record_id"])
    endpoint = (
        f"{FRESHBOOKS_API}/{quote(account_id, safe='')}/expenses/expenses"
    )
    existing_result = _result(
        client.get(
            endpoint,
            params={
                "notes": f"AuditFlow record {record_id}",
                "per_page": 100,
            },
        ),
        "FreshBooks expense duplicate lookup",
    )
    existing_expenses = existing_result.get("expenses") or []
    for expense in existing_expenses:
        if f"AuditFlow record {record_id}" not in str(expense.get("notes") or ""):
            continue
        existing_total = _amount(
            (expense.get("amount") or {}).get("amount"),
            "FreshBooks expense total",
        )
        if existing_total != total:
            raise PermanentConnectorError(
                "A FreshBooks expense already exists for this AuditFlow record, "
                "but its total differs from the approved invoice."
            )
        expense_id = str(expense.get("expenseid") or expense.get("id") or "")
        return {
            "external_id": expense_id,
            "freshbooks_expense_id": expense_id,
            "our_total": str(total),
            "freshbooks_total": str(existing_total),
            "deduplicated": True,
        }

    notes = f"AuditFlow record {record_id}"
    if payload.get("invoice_number"):
        notes += f"; invoice {str(payload['invoice_number'])[:100]}"
    expense: dict[str, Any] = {
        "amount": {"amount": str(total), "code": currency},
        "categoryid": _category_id(category_id),
        "date": str(payload.get("invoice_date") or ""),
        "vendor": str(payload.get("vendor") or "")[:200],
        "notes": notes[:500],
    }
    if not expense["date"]:
        expense.pop("date")
    response = client.post(endpoint, json={"expense": expense})
    result = _result(response, "FreshBooks expense create")
    created = result.get("expense") or {}
    expense_id = str(created.get("expenseid") or created.get("id") or "")
    if not expense_id:
        raise PermanentConnectorError(
            "FreshBooks did not return a created expense ID."
        )
    created_total = _amount(
        (created.get("amount") or {}).get("amount"),
        "FreshBooks expense total",
    )
    if created_total != total:
        raise PermanentConnectorError(
            "FreshBooks created an expense with a different total. "
            "Review it before retrying."
        )
    return {
        "external_id": expense_id,
        "freshbooks_expense_id": expense_id,
        "our_total": str(total),
        "freshbooks_total": str(created_total),
    }


def push_record_to_freshbooks(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    enabled, config = get_company_connector(db, record.company_id, "freshbooks")
    if not enabled:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="freshbooks",
            error_message="FreshBooks is not enabled for this workspace.",
        )

    payload = record_to_payload(record)

    def send(_request_payload: dict[str, Any]) -> dict[str, Any]:
        if str(config.get("auth_method") or "").lower() != "composio":
            raise PermanentConnectorError(
                "FreshBooks delivery requires a Composio-connected account."
            )
        account_id = str(config.get("account_id") or "").strip()
        category_id = str(config.get("category_id") or "").strip()
        document_type = str(config.get("document_type") or "bill").strip().lower()
        if not account_id or not category_id:
            raise PermanentConnectorError(
                "Configure a FreshBooks account ID and expense category ID before "
                "sending approved invoices."
            )
        if document_type not in {"bill", "expense"}:
            raise PermanentConnectorError(
                "FreshBooks document_type must be either 'bill' or 'expense'."
            )
        total = _amount(payload.get("total"), "total")
        _, client = create_provider_client(
            db, record.company_id, "freshbooks", transport=transport
        )
        with client:
            if document_type == "expense":
                return _push_expense(
                    client,
                    account_id=account_id,
                    category_id=category_id,
                    payload=payload,
                    total=total,
                )
            vendor_name = str(payload.get("vendor") or "").strip()
            if not vendor_name:
                raise PermanentConnectorError(
                    "The approved invoice has no vendor name for FreshBooks."
                )
            vendor_id = _resolve_vendor(client, account_id, vendor_name)
            return _push_bill(
                client,
                account_id=account_id,
                vendor_id=vendor_id,
                category_id=category_id,
                payload=payload,
                total=total,
            )

    return deliver_with_guardrails(
        db,
        connector_name="freshbooks",
        record=record,
        request_payload=payload,
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=send,
    )
