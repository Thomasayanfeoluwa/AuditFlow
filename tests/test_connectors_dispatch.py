"""Tests for central connector dispatcher in app/connectors/__init__.py."""

from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
from sqlalchemy import select

from app.connectors import deliver_approved_record, retry_connector_log
from app.db.models import Company, CompanyConnector, ConnectorLog, Document, Record
from app.db.session import SessionLocal


def _seed_dispatch_company(tmp_path: Path, *, auto_push_xero: bool = False) -> uuid.UUID:
    with SessionLocal() as db:
        comp = Company(name=f"DispatchTest-{uuid.uuid4().hex[:8]}")
        db.add(comp)
        db.flush()

        db.add_all(
            [
                CompanyConnector(
                    company_id=comp.id,
                    connector_type="slack",
                    enabled=True,
                    config={"webhook_url": "https://hooks.slack.com/services/T/B/X"},
                ),
                CompanyConnector(
                    company_id=comp.id,
                    connector_type="sheets",
                    enabled=True,
                    config={
                        "webhook_url": "https://script.google.com/macros/s/DEMO/exec",
                        "shared_token": "tok-1",
                    },
                ),
                CompanyConnector(
                    company_id=comp.id,
                    connector_type="excel",
                    enabled=True,
                    config={"workbook_path": str(tmp_path / "dispatch.xlsx")},
                ),
                CompanyConnector(
                    company_id=comp.id,
                    connector_type="xero",
                    enabled=True,
                    config={
                        "client_id": "cid",
                        "client_secret": "csec",
                        "tenant_id": "ten-1",
                        "access_token": "tok",
                        "auto_push": auto_push_xero,
                    },
                ),
            ]
        )

        doc = Document(
            company_id=comp.id,
            sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            filename="dispatch.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=500,
            storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
            uploaded_by="ops@example.com",
        )
        db.add(doc)
        db.flush()

        rec = Record(
            document_id=doc.id,
            company_id=comp.id,
            vendor="Acme Co",
            invoice_number="INV-888",
            invoice_date=date(2026, 12, 1),
            currency="USD",
            subtotal=Decimal("100.00"),
            tax=Decimal("10.00"),
            total=Decimal("110.00"),
            status="approved",
        )
        db.add(rec)
        db.commit()
        return rec.id


def test_dispatch_runs_enabled_connectors_skips_xero_by_default_and_alerts_on_failure(
    tmp_path: Path,
):
    rec_id = _seed_dispatch_company(tmp_path, auto_push_xero=False)
    slack_messages: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        if "hooks.slack.com" in str(request.url):
            body = json.loads(request.content.decode("utf-8"))
            slack_messages.append(body["text"])
            return httpx.Response(200, text="ok")
        if "script.google.com" in str(request.url):
            # Simulate permanent error from Google Sheets to trigger Slack failure alert
            return httpx.Response(400, text="Bad Sheet")
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        results = deliver_approved_record(
            db, rec, fast_retry_for_tests=True, transport=transport
        )
        assert results["sheets"].status == "failed"
        assert results["excel"].status == "success"
        assert results["slack"].status == "success"
        assert "xero" not in results  # auto_push is OFF by default

        # Slack received both Saved and Delivery Alert
        assert any("Approved & Saved" in m for m in slack_messages)
        assert any("Delivery Alert" in m for m in slack_messages)

        # Retry failed Sheets log after fixing response
        failed_log = db.scalar(
            select(ConnectorLog).where(
                ConnectorLog.record_id == rec_id,
                ConnectorLog.connector_name == "sheets",
                ConnectorLog.status == "failed",
            )
        )
        assert failed_log is not None

        ok_transport = httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"ok": True})
        )
        retry_res = retry_connector_log(
            db, failed_log, fast_retry_for_tests=True, transport=ok_transport
        )
        assert retry_res.ok is True
        assert retry_res.status == "success"
