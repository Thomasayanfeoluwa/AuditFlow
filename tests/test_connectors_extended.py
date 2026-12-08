"""Automated tests for 1-Click OAuth flows, cloud sync, QBO push, and email webhooks."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from app.config import settings
from app.connectors.base import ConnectorResult
from app.db.models import CompanyConnector, Document, Record
from app.db.session import SessionLocal
from app.main import app


def _signup_staff(client: TestClient) -> tuple[dict, dict, dict, uuid.UUID]:
    tag = uuid.uuid4().hex[:6]
    adm = client.post(
        "/signup",
        json={
            "company_name": f"ExtConn-{tag}",
            "name": "Admin",
            "email": f"adm-{tag}@demo.test",
            "password": "Password123!",
        },
    ).json()
    a_hdr = {"Authorization": f"Bearer {adm['access_token']}"}
    comp_id = uuid.UUID(adm["user"]["company_id"])

    for role in ("reviewer", "uploader"):
        client.post(
            "/users",
            headers=a_hdr,
            json={
                "name": role.title(),
                "email": f"{role}-{tag}@demo.test",
                "password": "Password123!",
                "role": role,
            },
        )
    rev_tok = client.post(
        "/signin", json={"email": f"reviewer-{tag}@demo.test", "password": "Password123!"}
    ).json()["access_token"]
    up_tok = client.post(
        "/signin", json={"email": f"uploader-{tag}@demo.test", "password": "Password123!"}
    ).json()["access_token"]
    return (
        a_hdr,
        {"Authorization": f"Bearer {rev_tok}"},
        {"Authorization": f"Bearer {up_tok}"},
        comp_id,
    )


def _seed_approved_record(company_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        doc = Document(
            company_id=company_id,
            sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            filename="invoice_ext.pdf",
            file_type="pdf",
            size_bytes=1024,
            storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
            uploaded_by="adm@demo.test",
        )
        db.add(doc)
        db.flush()

        rec = Record(
            company_id=company_id,
            document_id=doc.id,
            vendor="Acme Supplies",
            invoice_number=f"INV-{uuid.uuid4().hex[:6].upper()}",
            invoice_date=date(2026, 12, 1),
            currency="USD",
            subtotal=Decimal("400.00"),
            tax=Decimal("40.00"),
            total=Decimal("440.00"),
            status="approved",
        )
        db.add(rec)
        db.commit()
        return rec.id


def test_oauth_start_endpoints_and_rbac(monkeypatch):
    client = TestClient(app)
    a_hdr, r_hdr, u_hdr, comp_id = _signup_staff(client)

    monkeypatch.setattr(settings, "slack_client_id", "mock-slack-client")
    monkeypatch.setattr(settings, "google_client_id", "mock-google-client")
    monkeypatch.setattr(settings, "quickbooks_client_id", "mock-qbo-client")
    monkeypatch.setattr(settings, "microsoft_client_id", "mock-ms-client")
    monkeypatch.setattr(settings, "dropbox_app_key", "mock-dropbox-key")

    for provider in ("slack", "sheets", "quickbooks", "microsoft", "dropbox"):
        # Uploader cannot start OAuth
        u_res = client.get(f"/connect/{provider}", headers=u_hdr)
        assert u_res.status_code == 403

        # Admin starts OAuth -> receives valid authorization URL
        a_res = client.get(f"/connect/{provider}", headers=a_hdr)
        assert a_res.status_code == 200
        data = a_res.json()
        assert "authorize_url" in data
        assert f"/connect/{provider}/callback" in data["redirect_uri"]


def test_oauth_callback_cancellation_returns_popup_html():
    client = TestClient(app)
    # When user cancels or denies consent inside the popup
    for provider in ("slack", "sheets", "quickbooks", "microsoft", "dropbox"):
        res = client.get(
            f"/connect/{provider}/callback?error=access_denied&error_description=User+cancelled"
        )
        assert res.status_code == 200
        assert "text/html" in res.headers["content-type"]
        assert "Cancelled" in res.text
        assert "window.close()" in res.text


def test_disconnect_connector_endpoint():
    client = TestClient(app)
    a_hdr, _, u_hdr, comp_id = _signup_staff(client)

    # Seed an enabled connector
    with SessionLocal() as db:
        row = CompanyConnector(
            company_id=comp_id,
            connector_type="dropbox",
            enabled=True,
            config={"access_token": "enc:v1:test"},
        )
        db.add(row)
        db.commit()

    # Uploader forbidden
    u_res = client.delete("/connectors/dropbox", headers=u_hdr)
    assert u_res.status_code == 403

    # Admin disconnects
    del_res = client.delete("/connectors/dropbox", headers=a_hdr)
    assert del_res.status_code == 200
    assert del_res.json()["enabled"] is False

    with SessionLocal() as db:
        check_row = db.get(CompanyConnector, row.id)
        assert check_row.enabled is False
        assert check_row.config == {}


def test_push_quickbooks_endpoint_rbac_and_status(monkeypatch):
    client = TestClient(app)
    a_hdr, r_hdr, u_hdr, comp_id = _signup_staff(client)
    rec_id = _seed_approved_record(comp_id)

    # Reviewer & Uploader cannot push directly
    assert client.post(f"/records/{rec_id}/push/quickbooks", headers=r_hdr).status_code == 403
    assert client.post(f"/records/{rec_id}/push/quickbooks", headers=u_hdr).status_code == 403

    def _mock_push(db, record, **kw):
        return ConnectorResult(
            ok=True,
            status="success",
            connector_name="quickbooks",
            external_id="QBO-BILL-99",
            response_payload={"already_in_quickbooks": False, "total_matched": True},
        )

    monkeypatch.setattr(
        "app.connectors.routes.push_record_to_quickbooks", _mock_push
    )

    push_res = client.post(f"/records/{rec_id}/push/quickbooks", headers=a_hdr)
    assert push_res.status_code == 200
    assert push_res.json()["ok"] is True
    assert push_res.json()["external_id"] == "QBO-BILL-99"


def test_cloud_sync_endpoints_rbac(monkeypatch):
    client = TestClient(app)
    a_hdr, r_hdr, u_hdr, comp_id = _signup_staff(client)

    # Uploader cannot trigger sync
    assert client.post("/connectors/microsoft/sync", headers=u_hdr).status_code == 403
    assert client.post("/connectors/dropbox/sync", headers=u_hdr).status_code == 403

    monkeypatch.setattr(
        "app.connectors.routes.sync_microsoft_invoices",
        lambda *a, **kw: {"ok": True, "queued_count": 2, "skipped_count": 0},
    )
    monkeypatch.setattr(
        "app.connectors.routes.sync_dropbox_invoices",
        lambda *a, **kw: {"ok": True, "queued_count": 1, "skipped_count": 1},
    )

    # Reviewer and Admin can sync
    ms_res = client.post("/connectors/microsoft/sync?source=outlook", headers=r_hdr)
    assert ms_res.status_code == 200
    assert ms_res.json()["queued_count"] == 2

    db_res = client.post("/connectors/dropbox/sync", headers=a_hdr)
    assert db_res.status_code == 200
    assert db_res.json()["queued_count"] == 1


def test_inbound_email_activation_and_webhook(monkeypatch):
    client = TestClient(app)
    a_hdr, _, u_hdr, comp_id = _signup_staff(client)

    # Activation requires Admin
    assert client.post("/connectors/inbound_email/activate", headers=u_hdr).status_code == 403
    act_res = client.post("/connectors/inbound_email/activate", headers=a_hdr)
    assert act_res.status_code == 200
    inbound_addr = act_res.json()["config"]["inbound_address"]
    assert "@" in inbound_addr

    # Svix signature verification test
    webhook_secret = "whsec_dGVzdHNlY3JldDEyMzQ1Njc4OWFiY2RlZg=="
    monkeypatch.setattr(settings, "resend_webhook_secret", webhook_secret)

    raw_body = b'{"type":"email.received","data":{"to":["' + inbound_addr.encode() + b'"],"attachments":[]}}'
    now_ts = str(int(time.time()))
    msg_id = "msg_test_01"
    secret_bytes = base64.b64decode("dGVzdHNlY3JldDEyMzQ1Njc4OWFiY2RlZg==")
    sig = base64.b64encode(
        hmac.new(
            secret_bytes,
            f"{msg_id}.{now_ts}.{raw_body.decode()}".encode(),
            hashlib.sha256,
        ).digest()
    ).decode()

    # Tampered signature rejected
    bad_res = client.post(
        "/webhooks/inbound-email",
        content=raw_body,
        headers={
            "svix-id": msg_id,
            "svix-timestamp": now_ts,
            "svix-signature": "v1,badsignature",
            "Content-Type": "application/json",
        },
    )
    assert bad_res.status_code == 401

    # Valid signature accepted
    good_res = client.post(
        "/webhooks/inbound-email",
        content=raw_body,
        headers={
            "svix-id": msg_id,
            "svix-timestamp": now_ts,
            "svix-signature": f"v1,{sig}",
            "Content-Type": "application/json",
        },
    )
    assert good_res.status_code == 200
    assert good_res.json()["status"] == "ignored"  # no attachments in sample payload
