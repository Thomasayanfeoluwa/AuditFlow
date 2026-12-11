from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest

from app.connectors import freshbooks, zoho_books
from app.connectors.base import ConnectorResult, PermanentConnectorError


def _record_payload() -> dict[str, Any]:
    return {
        "record_id": "record-123",
        "vendor": "Acme Supplies",
        "invoice_number": "INV-9001",
        "invoice_date": "2026-11-01",
        "currency": "USD",
        "subtotal": "100.00",
        "tax": "10.00",
        "total": "110.00",
        "status": "approved",
        "filename": "invoice.pdf",
        "line_items": [{"description": "Office supplies"}],
    }


def _mock_delivery(monkeypatch, module, config, handler):
    record = SimpleNamespace(company_id=uuid4(), status="approved")
    client_transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        module,
        "get_company_connector",
        lambda *_args: (True, config),
    )
    monkeypatch.setattr(module, "record_to_payload", lambda _record: _record_payload())
    monkeypatch.setattr(
        module,
        "create_provider_client",
        lambda *_args, **_kwargs: (config, httpx.Client(transport=client_transport)),
    )

    def deliver(_db, *, connector_name, record, send_fn, request_payload, **kwargs):
        assert kwargs["require_approved"] is True
        try:
            response = send_fn(request_payload)
        except PermanentConnectorError as exc:
            return ConnectorResult(
                ok=False,
                status="failed",
                connector_name=connector_name,
                error_message=str(exc),
            )
        return ConnectorResult(
            ok=True,
            status="success",
            connector_name=connector_name,
            external_id=response["external_id"],
            response_payload=response,
        )

    monkeypatch.setattr(module, "deliver_with_guardrails", deliver)
    return record


def _freshbooks_response(key: str, resource: dict[str, Any]) -> dict[str, Any]:
    return {"response": {"result": {key: resource}}}


def test_freshbooks_bill_uses_exact_vendor_and_creates_unpaid_bill(monkeypatch):
    requests: list[httpx.Request] = []
    config = {
        "auth_method": "composio",
        "account_id": "account-1",
        "category_id": "9",
        "document_type": "bill",
    }

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/bill_vendors/bill_vendors"):
            return httpx.Response(
                200,
                json={
                    "response": {
                        "result": {
                            "pages": 1,
                            "bill_vendors": [
                                {
                                    "vendorid": 41,
                                    "vendor_name": "Acme Supplies",
                                    "vis_state": 0,
                                }
                            ],
                        }
                    }
                },
            )
        if request.url.path.endswith("/bills/bills") and request.method == "GET":
            return httpx.Response(
                200,
                json={"response": {"result": {"pages": 1, "bills": []}}},
            )
        if request.method == "POST":
            return httpx.Response(
                200,
                json=_freshbooks_response(
                    "bill",
                    {
                        "id": 52,
                        "bill_number": "INV-9001",
                        "status": "unpaid",
                        "total_amount": {"amount": "110.00", "code": "USD"},
                    },
                ),
            )
        pytest.fail(f"Unexpected FreshBooks request: {request.method} {request.url}")

    record = _mock_delivery(monkeypatch, freshbooks, config, handler)
    result = freshbooks.push_record_to_freshbooks(object(), record)

    assert result.ok is True
    assert result.external_id == "52"
    create_request = next(request for request in requests if request.method == "POST")
    create_body = json.loads(create_request.content)
    assert create_body["bill"]["vendorid"] == "41"
    assert create_body["bill"]["bill_number"] == "INV-9001"
    assert create_body["bill"]["lines"][0]["categoryid"] == 9
    assert create_body["bill"]["lines"][0]["unit_cost"] == {
        "amount": "110.00",
        "code": "USD",
    }


def test_freshbooks_expense_uses_record_marker_for_remote_deduplication(monkeypatch):
    requests: list[httpx.Request] = []
    config = {
        "auth_method": "composio",
        "account_id": "account-1",
        "category_id": "9",
        "document_type": "expense",
    }

    def handler(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={"response": {"result": {"pages": 1, "expenses": []}}},
            )
        return httpx.Response(
            200,
            json=_freshbooks_response(
                "expense",
                {
                    "expenseid": 67,
                    "amount": {"amount": "110.00", "code": "USD"},
                },
            ),
        )

    record = _mock_delivery(monkeypatch, freshbooks, config, handler)
    result = freshbooks.push_record_to_freshbooks(object(), record)

    assert result.ok is True
    assert result.external_id == "67"
    create_request = next(request for request in requests if request.method == "POST")
    body = json.loads(create_request.content)["expense"]
    assert body["categoryid"] == 9
    assert "Ledgewise record record-123" in body["notes"]


def test_zoho_books_creates_a_bill_via_composio_transport(monkeypatch):
    requests: list[httpx.Request] = []
    config = {
        "auth_method": "composio",
        "organization_id": "org-1",
        "account_id": "account-1",
    }

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/contacts"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "contacts": [
                        {
                            "contact_id": "vendor-1",
                            "contact_name": "Acme Supplies",
                            "contact_type": "vendor",
                        }
                    ],
                },
            )
        if request.url.path.endswith("/bills") and request.method == "GET":
            return httpx.Response(200, json={"code": 0, "bills": []})
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "bill": {
                        "bill_id": "bill-1",
                        "status": "draft",
                        "total": 110.0,
                    },
                },
            )
        pytest.fail(f"Unexpected Zoho Books request: {request.method} {request.url}")

    record = _mock_delivery(monkeypatch, zoho_books, config, handler)
    result = zoho_books.push_record_to_zoho_books(object(), record)

    assert result.ok is True
    assert result.external_id == "bill-1"
    create_request = next(request for request in requests if request.method == "POST")
    body = json.loads(create_request.content)
    assert body["vendor_id"] == "vendor-1"
    assert body["reference_number"] == "Ledgewise:record-123"
    assert body["line_items"][0]["account_id"] == "account-1"
    assert body["line_items"][0]["rate"] == 110.0
