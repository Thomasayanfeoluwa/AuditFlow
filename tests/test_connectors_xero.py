"""Tests for Xero connector in app/connectors/xero.py."""

from __future__ import annotations

import json
import time
import uuid
from datetime import date
from decimal import Decimal

import httpx
from sqlalchemy import select

from app.connectors.crypto import decrypt_secret, is_encrypted
from app.connectors.xero import (
    XERO_SCOPES,
    build_xero_authorize_url,
    find_xero_bill,
    push_record_to_xero,
    verify_xero_connection,
)
from app.db.models import Company, CompanyConnector, ConnectorLog, Document, Record
from app.db.session import SessionLocal


def _seed_xero_record(
    *,
    status: str = "approved",
    expired_token: bool = False,
) -> tuple[uuid.UUID, uuid.UUID]:
    with SessionLocal() as db:
        comp = Company(name=f"XeroTest-{uuid.uuid4().hex[:8]}")
        db.add(comp)
        db.flush()

        db.add(
            CompanyConnector(
                company_id=comp.id,
                connector_type="xero",
                enabled=True,
                config={
                    "client_id": "xero-cid",
                    "client_secret": "xero-csecret",
                    "tenant_id": "tenant-demo-123",
                    "access_token": "old-access" if expired_token else "valid-access",
                    "refresh_token": "refresh-1",
                    "token_expires_at": (
                        int(time.time()) - 10
                        if expired_token
                        else int(time.time()) + 1200
                    ),
                    "account_code": "400",
                    "tax_type": "INPUT2",
                },
            )
        )

        doc = Document(
            company_id=comp.id,
            sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            filename="kora_bill.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=900,
            storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
            uploaded_by="acct@example.com",
        )
        db.add(doc)
        db.flush()

        rec = Record(
            document_id=doc.id,
            company_id=comp.id,
            vendor="Kora Digital",
            invoice_number="INV-1003",
            invoice_date=date(2026, 11, 20),
            currency="NGN",
            subtotal=Decimal("1000.00"),
            tax=Decimal("75.00"),
            total=Decimal("1075.00"),
            status=status,
        )
        db.add(rec)
        db.commit()
        return comp.id, rec.id


def test_xero_authorize_url_uses_2026_granular_scopes():
    url = build_xero_authorize_url(
        "cid-123",
        "http://localhost:8000/connect/xero/callback",
        state="state-xyz",
    )
    assert "accounting.invoices" in url
    assert "accounting.contacts" in url
    assert "offline_access" in url
    assert "accounting.transactions" not in url
    assert "accounting.invoices" in XERO_SCOPES


def test_xero_creates_draft_bill_verifies_total_and_is_idempotent():
    _, rec_id = _seed_xero_record(status="approved")
    put_bodies: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/Contacts"):
            return httpx.Response(200, json={"Contacts": []})
        if request.method == "PUT" and path.endswith("/Contacts"):
            return httpx.Response(200, json={"Contacts": [{"ContactID": "contact-99"}]})
        if request.method == "GET" and path.endswith("/Invoices"):
            return httpx.Response(200, json={"Invoices": []})
        if request.method == "PUT" and path.endswith("/Invoices"):
            put_bodies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "Invoices": [
                        {"InvoiceID": "xero-bill-1", "Status": "DRAFT", "Total": 1075.00}
                    ]
                },
            )
        if request.method == "GET" and path.endswith("/Invoices/xero-bill-1"):
            return httpx.Response(
                200,
                json={
                    "Invoices": [
                        {"InvoiceID": "xero-bill-1", "Status": "DRAFT", "Total": 1075.00}
                    ]
                },
            )
        return httpx.Response(404, text="unexpected")

    transport = httpx.MockTransport(_handler)

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = push_record_to_xero(
            db, rec, fast_retry_for_tests=True, transport=transport
        )
        assert res.ok is True
        assert res.status == "success"
        assert res.external_id == "xero-bill-1"
        assert res.response_payload["total_matched"] is True
        assert res.response_payload["needs_attention"] is False

        bill = put_bodies[0]["Invoices"][0]
        assert bill["Type"] == "ACCPAY"
        assert bill["Status"] == "DRAFT"
        assert bill["CurrencyCode"] == "NGN"
        assert bill["InvoiceNumber"] == "INV-1003"

        # Second push is idempotent
        res_dup = push_record_to_xero(
            db, rec, fast_retry_for_tests=True, transport=transport
        )
        assert res_dup.status == "skipped"
        assert len(put_bodies) == 1

        # Secrets never written to ConnectorLog
        log_row = db.scalar(select(ConnectorLog).where(ConnectorLog.record_id == rec_id))
        dumped = json.dumps(log_row.request_payload or {})
        assert "xero-csecret" not in dumped
        assert "valid-access" not in dumped


def test_xero_readback_mismatch_flags_needs_attention():
    _, rec_id = _seed_xero_record(status="approved")

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/Contacts"):
            return httpx.Response(200, json={"Contacts": [{"ContactID": "c-1"}]})
        if request.method == "GET" and path.endswith("/Invoices"):
            return httpx.Response(200, json={"Invoices": []})
        if request.method == "PUT" and path.endswith("/Invoices"):
            return httpx.Response(
                200,
                json={
                    "Invoices": [
                        {"InvoiceID": "xero-bill-2", "Status": "DRAFT", "Total": 1090.00}
                    ]
                },
            )
        if request.method == "GET" and path.endswith("/Invoices/xero-bill-2"):
            return httpx.Response(
                200,
                json={
                    "Invoices": [
                        {"InvoiceID": "xero-bill-2", "Status": "DRAFT", "Total": 1090.00}
                    ]
                },
            )
        return httpx.Response(404)

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = push_record_to_xero(
            db,
            rec,
            fast_retry_for_tests=True,
            transport=httpx.MockTransport(_handler),
        )
        assert res.ok is True
        assert res.response_payload["total_matched"] is False
        assert res.response_payload["needs_attention"] is True


def test_xero_refreshes_expired_token_and_readonly_lookup():
    comp_id, _ = _seed_xero_record(status="approved", expired_token=True)

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/connect/token"):
            return httpx.Response(
                200,
                json={
                    "access_token": "fresh-access",
                    "refresh_token": "rotated-refresh-2",
                    "expires_in": 1800,
                },
            )
        if request.url.path.endswith("/Invoices"):
            assert request.headers["Authorization"] == "Bearer fresh-access"
            return httpx.Response(
                200,
                json={
                    "Invoices": [
                        {
                            "InvoiceID": "existing-1",
                            "InvoiceNumber": "INV-1003",
                            "Status": "AUTHORISED",
                            "Contact": {"Name": "Kora Digital"},
                            "Total": 1075.00,
                            "CurrencyCode": "NGN",
                        }
                    ]
                },
            )
        if request.url.path.endswith("/CreditNotes"):
            assert request.headers["Authorization"] == "Bearer fresh-access"
            return httpx.Response(200, json={"CreditNotes": []})
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    with SessionLocal() as db:
        lookup = find_xero_bill(
            db,
            comp_id,
            invoice_number="INV-1003",
            vendor="Kora Digital",
            transport=transport,
        )
        assert lookup["status"] == "ok"
        assert lookup["found"] is True
        assert lookup["matches"][0]["invoice_id"] == "existing-1"

        conn_row = db.scalar(
            select(CompanyConnector).where(
                CompanyConnector.company_id == comp_id,
                CompanyConnector.connector_type == "xero",
            )
        )
        assert is_encrypted(conn_row.config["refresh_token"])
        assert decrypt_secret(conn_row.config["refresh_token"]) == "rotated-refresh-2"

        verify = verify_xero_connection(db, comp_id, transport=transport)
        assert verify["ok"] is True
        assert "tenant-demo-123" in verify["message"]

def test_agent_check_xero_for_bill_tool(monkeypatch):
    from app.agent.tools import check_xero_for_bill

    comp_id, rec_id = _seed_xero_record(status="needs_review")

    def _mock_find(db, cid, *, invoice_number, vendor=None, transport=None):
        assert cid == comp_id
        assert invoice_number == "INV-1003"
        assert vendor == "Kora Digital"
        return {"status": "ok", "found": True, "match_count": 1, "matches": []}

    monkeypatch.setattr("app.connectors.xero.find_xero_bill", _mock_find)

    with SessionLocal() as db:
        res = check_xero_for_bill(db, rec_id)
        assert res["status"] == "ok"
        assert res["found"] is True

def test_chat_push_to_xero_propose_and_confirm(monkeypatch):
    from app.auth import Role, User
    from app.chat.pending_actions import confirm_pending_action
    from app.chat.tools import execute_chat_tool
    from app.connectors.base import ConnectorResult

    comp_id, rec_id = _seed_xero_record(status="approved")

    reviewer = User(
        id="u-rev",
        email="rev@example.com",
        name="Rev",
        role=Role.reviewer,
        company_id=str(comp_id),
    )
    admin = User(
        id="u-adm",
        email="adm@example.com",
        name="Adm",
        role=Role.admin,
        company_id=str(comp_id),
    )

    monkeypatch.setattr(
        "app.chat.pending_actions.push_record_to_xero",
        lambda _db, _rec, actor="system": ConnectorResult(
            ok=True,
            status="success",
            connector_name="xero",
            external_id="xero-chat-99",
            response_payload={"external_id": "xero-chat-99", "total_matched": True},
        ),
    )

    with SessionLocal() as db:
        # Reviewer cannot propose push_to_xero
        denied = execute_chat_tool(
            db,
            user=reviewer,
            thread_id=None,
            tool_name="push_to_xero",
            arguments={"record_id": str(rec_id)},
        )
        assert denied["status"] == "forbidden"

        # Admin proposes, then confirms
        proposed = execute_chat_tool(
            db,
            user=admin,
            thread_id=None,
            tool_name="push_to_xero",
            arguments={"record_id": str(rec_id)},
        )
        assert proposed["status"] == "pending_confirmation"
        action_id = proposed["pending_action"]["id"]

        confirmed = confirm_pending_action(db, action_id=action_id, user=admin)
        assert confirmed["status"] == "confirmed"
        assert confirmed["xero"]["external_id"] == "xero-chat-99"


def test_xero_creates_draft_credit_note_for_negative_total():
    _, rec_id = _seed_xero_record(status="approved")
    put_bodies: list[dict] = []

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        rec.vendor = "Namib Sands Workshop Supplies (Pty) Ltd"
        rec.invoice_number = "NdC22806"
        rec.currency = "NAD"
        rec.subtotal = Decimal("-6372.69")
        rec.tax = Decimal("-955.90")
        rec.total = Decimal("-7328.59")
        db.commit()

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/Contacts"):
            return httpx.Response(200, json={"Contacts": [{"ContactID": "c-cn-1"}]})
        if request.method == "GET" and path.endswith("/CreditNotes"):
            return httpx.Response(200, json={"CreditNotes": []})
        if request.method == "PUT" and path.endswith("/CreditNotes"):
            put_bodies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "CreditNotes": [
                        {"CreditNoteID": "xero-cn-1", "Status": "DRAFT", "Total": 7328.59}
                    ]
                },
            )
        if request.method == "GET" and path.endswith("/CreditNotes/xero-cn-1"):
            return httpx.Response(
                200,
                json={
                    "CreditNotes": [
                        {"CreditNoteID": "xero-cn-1", "Status": "DRAFT", "Total": 7328.59}
                    ]
                },
            )
        return httpx.Response(404, text=f"unexpected {request.method} {path}")

    transport = httpx.MockTransport(_handler)
    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = push_record_to_xero(
            db, rec, fast_retry_for_tests=True, transport=transport
        )
        assert res.ok is True
        assert res.status == "success"
        assert res.external_id == "xero-cn-1"
        assert res.response_payload["total_matched"] is True
        assert res.response_payload["needs_attention"] is False

        cn = put_bodies[0]["CreditNotes"][0]
        assert cn["Type"] == "ACCPAYCREDIT"
        assert cn["Status"] == "DRAFT"
        assert cn["CreditNoteNumber"] == "NdC22806"
        assert cn["CurrencyCode"] == "NAD"
        assert cn["LineItems"][0]["UnitAmount"] == 6372.69
        assert cn["LineItems"][0]["TaxAmount"] == 955.9

        # Second push is idempotent
        res_dup = push_record_to_xero(
            db, rec, fast_retry_for_tests=True, transport=transport
        )
        assert res_dup.status == "skipped"
        assert len(put_bodies) == 1


def test_xero_credit_note_missing_subtotal_uses_total_minus_tax():
    _, rec_id = _seed_xero_record(status="approved")
    put_bodies: list[dict] = []

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        rec.invoice_number = "CN-NOSUB-1"
        rec.subtotal = None
        rec.tax = Decimal("-50.00")
        rec.total = Decimal("-550.00")
        db.commit()

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/Contacts"):
            return httpx.Response(200, json={"Contacts": [{"ContactID": "c-cn-2"}]})
        if request.method == "GET" and path.endswith("/CreditNotes"):
            return httpx.Response(200, json={"CreditNotes": []})
        if request.method == "PUT" and path.endswith("/CreditNotes"):
            put_bodies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "CreditNotes": [
                        {"CreditNoteID": "xero-cn-2", "Status": "DRAFT", "Total": 550.00}
                    ]
                },
            )
        if request.method == "GET" and path.endswith("/CreditNotes/xero-cn-2"):
            return httpx.Response(
                200,
                json={
                    "CreditNotes": [
                        {"CreditNoteID": "xero-cn-2", "Status": "DRAFT", "Total": 550.00}
                    ]
                },
            )
        return httpx.Response(404)

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = push_record_to_xero(
            db, rec, fast_retry_for_tests=True, transport=httpx.MockTransport(_handler)
        )
        assert res.ok is True
        cn = put_bodies[0]["CreditNotes"][0]
        assert cn["LineItems"][0]["UnitAmount"] == 500.0
        assert cn["LineItems"][0]["TaxAmount"] == 50.0


def test_xero_readonly_lookup_finds_credit_notes():
    comp_id, _ = _seed_xero_record(status="approved")

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Invoices"):
            return httpx.Response(200, json={"Invoices": []})
        if request.url.path.endswith("/CreditNotes"):
            return httpx.Response(
                200,
                json={
                    "CreditNotes": [
                        {
                            "CreditNoteID": "cn-existing-1",
                            "CreditNoteNumber": "NdC22806",
                            "Status": "AUTHORISED",
                            "Contact": {"Name": "Kora Digital"},
                            "Total": 7328.59,
                            "CurrencyCode": "NAD",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    with SessionLocal() as db:
        lookup = find_xero_bill(
            db,
            comp_id,
            invoice_number="NdC22806",
            vendor="Kora Digital",
            transport=httpx.MockTransport(_handler),
        )
        assert lookup["status"] == "ok"
        assert lookup["found"] is True
        assert lookup["matches"][0]["invoice_id"] == "cn-existing-1"
        assert lookup["matches"][0]["document_type"] == "ACCPAYCREDIT"
