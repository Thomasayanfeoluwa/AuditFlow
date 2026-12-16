"""Tests for shared connector guardrails in app/connectors/base.py."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.connectors.base import (
    PermanentConnectorError,
    TransientConnectorError,
    already_delivered,
    deliver_with_guardrails,
    get_company_connector,
    raise_for_http_status,
    record_to_payload,
)
from app.db.models import AuditEvent, Company, CompanyConnector, ConnectorLog, Document, Record
from app.db.session import SessionLocal


def _seed_record(status: str = "approved") -> tuple[uuid.UUID, uuid.UUID]:
    """Create an isolated Company + Document + Record in Postgres for testing."""
    with SessionLocal() as db:
        comp = Company(name=f"ConnTest-{uuid.uuid4().hex[:8]}")
        db.add(comp)
        db.flush()

        doc = Document(
            company_id=comp.id,
            sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            filename="test_invoice.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=1234,
            storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
            uploaded_by="tester@example.com",
        )
        db.add(doc)
        db.flush()

        rec = Record(
            document_id=doc.id,
            company_id=comp.id,
            vendor="Acme Supplies",
            invoice_number="INV-9001",
            invoice_date=date(2026, 11, 1),
            currency="USD",
            subtotal=Decimal("100.00"),
            tax=Decimal("10.00"),
            total=Decimal("110.00"),
            status=status,
        )
        db.add(rec)
        db.commit()
        return comp.id, rec.id


def test_unapproved_record_blocked_from_delivery():
    _, rec_id = _seed_record(status="needs_review")
    called = False

    def _send(_payload):
        nonlocal called
        called = True
        return {"ok": True}

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = deliver_with_guardrails(
            db,
            connector_name="xero",
            record=rec,
            send_fn=_send,
            require_approved=True,
        )
        assert res.ok is False
        assert res.status == "failed"
        assert "approved" in (res.error_message or "").lower()
        assert called is False


def test_idempotency_never_delivers_twice():
    _, rec_id = _seed_record(status="auto_approved")
    calls = 0

    def _send(payload):
        nonlocal calls
        calls += 1
        assert payload["vendor"] == "Acme Supplies"
        return {"external_id": "bill-123"}

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        first = deliver_with_guardrails(
            db,
            connector_name="sheets",
            record=rec,
            send_fn=_send,
            fast_retry_for_tests=True,
        )
        assert first.ok is True
        assert first.status == "success"
        assert first.external_id == "bill-123"
        assert already_delivered(db, rec_id, "sheets") is True

        second = deliver_with_guardrails(
            db,
            connector_name="sheets",
            record=rec,
            send_fn=_send,
            fast_retry_for_tests=True,
        )
        assert second.ok is True
        assert second.status == "skipped"
        assert calls == 1


def test_transient_error_retries_then_succeeds():
    _, rec_id = _seed_record(status="approved")
    attempts = 0

    def _flaky_send(_payload):
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise TransientConnectorError("HTTP 429 rate limited")
        return {"external_id": "ok-after-retry"}

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = deliver_with_guardrails(
            db,
            connector_name="slack",
            record=rec,
            send_fn=_flaky_send,
            max_attempts=3,
            fast_retry_for_tests=True,
        )
        assert res.ok is True
        assert res.status == "success"
        assert res.attempts == 2

        logs = db.scalars(
            select(ConnectorLog)
            .where(ConnectorLog.record_id == rec_id, ConnectorLog.connector_name == "slack")
            .order_by(ConnectorLog.created_at.asc())
        ).all()
        assert [log_row.status for log_row in logs] == ["retrying", "success"]


def test_permanent_error_does_not_retry_and_preserves_record():
    _, rec_id = _seed_record(status="approved")
    attempts = 0

    def _bad_auth(_payload):
        nonlocal attempts
        attempts += 1
        raise PermanentConnectorError("HTTP 401 unauthorized")

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = deliver_with_guardrails(
            db,
            connector_name="xero",
            record=rec,
            send_fn=_bad_auth,
            max_attempts=3,
            fast_retry_for_tests=True,
        )
        assert res.ok is False
        assert res.status == "failed"
        assert attempts == 1  # never retried permanent failure

        db.refresh(rec)
        assert rec.status == "approved"  # saved record untouched

        audit = db.scalar(
            select(AuditEvent).where(
                AuditEvent.record_id == rec_id,
                AuditEvent.event_type == "connector.failed",
            )
        )
        assert audit is not None


def test_http_status_classification():
    ok_resp = httpx.Response(200, text="ok")
    raise_for_http_status(ok_resp, "Test")

    with pytest.raises(TransientConnectorError):
        raise_for_http_status(httpx.Response(429, text="slow down"), "Test")

    with pytest.raises(TransientConnectorError):
        raise_for_http_status(httpx.Response(503, text="unavailable"), "Test")

    with pytest.raises(PermanentConnectorError):
        raise_for_http_status(httpx.Response(400, text="bad payload"), "Test")


def test_company_connector_lookup_and_payload():
    comp_id, rec_id = _seed_record(status="approved")
    with SessionLocal() as db:
        db.add(
            CompanyConnector(
                company_id=comp_id,
                connector_type="slack",
                enabled=True,
                config={"webhook_url": "https://hooks.slack.com/services/T/B/X"},
            )
        )
        db.commit()

        enabled, cfg = get_company_connector(db, comp_id, "slack")
        assert enabled is True
        assert cfg["webhook_url"].startswith("https://hooks.slack.com/")

        rec = db.get(Record, rec_id)
        payload = record_to_payload(rec)
        assert payload["total"] == "110.00"
        assert payload["currency"] == "USD"
        assert payload["filename"] == "test_invoice.pdf"


def test_xero_validation_errors_are_extracted_past_300_chars():
    padding = "x" * 400
    payload = {
        "ErrorNumber": 10,
        "Type": "ValidationException",
        "Message": "A validation exception occurred",
        "Elements": [
            {
                "Padding": padding,
                "ValidationErrors": [{"Message": "Organisation is not subscribed to currency NAD"}],
            }
        ],
    }
    resp = httpx.Response(400, json=payload)
    with pytest.raises(PermanentConnectorError) as exc_info:
        raise_for_http_status(resp, "Xero Create Draft Bill")
    assert "Organisation is not subscribed to currency NAD" in str(exc_info.value)
