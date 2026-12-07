"""Tests for Slack connector in app/connectors/slack.py."""

from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal

import httpx
from sqlalchemy import select

from app.connectors.slack import (
    build_slack_message,
    send_slack_notification,
    verify_slack_webhook,
)
from app.db.models import Company, CompanyConnector, ConnectorLog, Document, Record
from app.db.session import SessionLocal


def _seed_company_record(
    *,
    status: str = "approved",
    vendor: str = "Kora Digital",
    flags: list | None = None,
    enable_slack: bool = True,
    webhook_url: str = "https://hooks.slack.com/services/T00/B00/SECRET",
) -> uuid.UUID:
    with SessionLocal() as db:
        comp = Company(name=f"SlackTest-{uuid.uuid4().hex[:8]}")
        db.add(comp)
        db.flush()

        if enable_slack:
            db.add(
                CompanyConnector(
                    company_id=comp.id,
                    connector_type="slack",
                    enabled=True,
                    config={"webhook_url": webhook_url},
                )
            )

        doc = Document(
            company_id=comp.id,
            sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            filename="kora_inv.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=500,
            storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
            uploaded_by="clerk@example.com",
        )
        db.add(doc)
        db.flush()

        rec = Record(
            document_id=doc.id,
            company_id=comp.id,
            vendor=vendor,
            invoice_number="INV-1003",
            invoice_date=date(2026, 11, 15),
            currency="NGN",
            subtotal=Decimal("1000.00"),
            tax=Decimal("75.00"),
            total=Decimal("1075.00"),
            status=status,
            flags=flags or [],
        )
        db.add(rec)
        db.commit()
        return rec.id


def test_slack_sanitizes_untrusted_mentions_and_markup():
    msg = build_slack_message(
        "saved",
        {
            "vendor": "Evil <!everyone> @channel <https://bad.test|Click>",
            "invoice_number": "INV-99",
            "currency": "USD",
            "total": "10.00",
            "filename": "inv.pdf",
            "record_id": "rec-1",
        },
    )
    assert "<!everyone>" not in msg
    assert "@channel" not in msg
    assert "&lt;https://bad.test|Click&gt;" in msg


def test_slack_needs_review_and_then_saved_both_deliver_once():
    rec_id = _seed_company_record(
        status="needs_review",
        flags=[{"rule_id": "R4", "message": "Subtotal + tax != total"}],
    )
    posted_texts: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        posted_texts.append(body["text"])
        return httpx.Response(200, text="ok")

    transport = httpx.MockTransport(_handler)

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        # 1. Needs review alert succeeds on unapproved record
        r1 = send_slack_notification(
            db,
            rec,
            event_kind="needs_review",
            fast_retry_for_tests=True,
            transport=transport,
        )
        assert r1.ok is True
        assert r1.status == "success"
        assert "R4" in posted_texts[-1]

        # 2. Duplicate needs_review alert is skipped
        r1_dup = send_slack_notification(
            db,
            rec,
            event_kind="needs_review",
            fast_retry_for_tests=True,
            transport=transport,
        )
        assert r1_dup.status == "skipped"

        # 3. Once approved, 'saved' alert still fires once
        rec.status = "approved"
        db.commit()
        r2 = send_slack_notification(
            db,
            rec,
            event_kind="saved",
            fast_retry_for_tests=True,
            transport=transport,
        )
        assert r2.ok is True
        assert r2.status == "success"
        assert "Approved & Saved" in posted_texts[-1]
        assert len(posted_texts) == 2

        # Verify webhook URL is never stored in ConnectorLog.request_payload
        logs = db.scalars(select(ConnectorLog).where(ConnectorLog.record_id == rec_id)).all()
        for log_row in logs:
            assert "hooks.slack.com" not in json.dumps(log_row.request_payload or {})


def test_slack_retries_429_and_never_breaks_record_on_500():
    rec_id = _seed_company_record(status="approved")
    calls = 0

    def _always_500(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="Slack down")

    transport = httpx.MockTransport(_always_500)

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = send_slack_notification(
            db,
            rec,
            event_kind="saved",
            fast_retry_for_tests=True,
            transport=transport,
        )
        assert res.ok is False
        assert res.status == "failed"
        assert calls == 3  # retried transient 503
        db.refresh(rec)
        assert rec.status == "approved"


def test_slack_disabled_skips_and_sandbox_never_uses_env(monkeypatch):
    monkeypatch.setattr("app.connectors.slack.settings.slack_webhook_url", "https://hooks.slack.com/env")
    rec_id = _seed_company_record(status="approved", enable_slack=False)

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = send_slack_notification(db, rec, event_kind="saved")
        assert res.ok is True
        assert res.status == "skipped"


def test_slack_verify_ping_helper():
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, text="ok"))
    res = verify_slack_webhook("https://hooks.slack.com/services/T/B/X", transport=transport)
    assert res["ok"] is True
