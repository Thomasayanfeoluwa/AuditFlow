"""Automated tests for Composio Managed Auth flows, cloud sync, QBO push, and legacy route removal."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from app.connectors.base import ConnectorResult
from app.connectors.oauth import sign_oauth_state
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

    monkeypatch.setattr("app.connectors.routes.is_composio_ready", lambda _p: True)
    monkeypatch.setattr(
        "app.connectors.routes.create_composio_connect_link",
        lambda _comp, prov, *, callback_url: (
            f"https://connect.composio.dev/{prov}",
            f"req-{prov}",
        ),
    )

    for provider in (
        "slack",
        "sheets",
        "quickbooks",
        "dropbox",
        "gmail",
        "outlook",
        "onedrive",
        "google_drive",
        "box",
        "zoho_mail",
        "zoho_books",
        "freshbooks",
        "teams",
        "notion",
        "airtable",
        "xero",
    ):
        # Uploader cannot start Composio authorization
        u_res = client.get(f"/connect/composio/{provider}", headers=u_hdr)
        assert u_res.status_code == 403

        # Reviewer cannot start Composio authorization
        r_res = client.get(f"/connect/composio/{provider}", headers=r_hdr)
        assert r_res.status_code == 403

        # Admin starts Composio authorization -> receives valid hosted link
        a_res = client.get(f"/connect/composio/{provider}", headers=a_hdr)
        assert a_res.status_code == 200
        data = a_res.json()
        assert data["authorize_url"] == f"https://connect.composio.dev/{provider}"
        assert f"/connect/composio/{provider}/callback" in data["redirect_uri"]

    # Legacy microsoft provider is rejected
    assert client.get("/connect/composio/microsoft", headers=a_hdr).status_code == 400
    assert client.get("/connect/microsoft", headers=a_hdr).status_code == 400


def test_oauth_callback_cancellation_returns_popup_html():
    client = TestClient(app)
    # When user cancels or denies consent inside the Composio popup
    for provider in ("slack", "sheets", "quickbooks", "dropbox", "gmail", "xero"):
        res = client.get(
            f"/connect/composio/{provider}/callback?error=access_denied&error_description=User+cancelled"
        )
        assert res.status_code == 200
        assert "text/html" in res.headers["content-type"]
        assert "Cancelled" in res.text
        assert "connector_error" in res.text
        assert "window.close()" in res.text

    # Tampered state renders failure popup HTML rather than saving
    bad_state_res = client.get(
        "/connect/composio/slack/callback?state=tampered.sig&connectedAccountId=ca_123&status=ACTIVE"
    )
    assert bad_state_res.status_code == 200
    assert "connector_error" in bad_state_res.text

    # Provider mismatch in state is rejected
    wrong_provider_state = sign_oauth_state(str(uuid.uuid4()), "adm@demo.test", "gmail")
    mismatch_res = client.get(
        f"/connect/composio/slack/callback?state={wrong_provider_state}&connectedAccountId=ca_123&status=ACTIVE"
    )
    assert mismatch_res.status_code == 200
    assert "connector_error" in mismatch_res.text


def test_disconnect_connector_endpoint():
    client = TestClient(app)
    a_hdr, _, u_hdr, comp_id = _signup_staff(client)

    with SessionLocal() as db:
        row = CompanyConnector(
            company_id=comp_id,
            connector_type="dropbox",
            enabled=True,
            config={"auth_method": "composio", "connected_account_id": "ca_test_dbx"},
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
    assert client.post("/connectors/gmail/sync", headers=u_hdr).status_code == 403
    assert client.post("/connectors/dropbox/sync", headers=u_hdr).status_code == 403

    monkeypatch.setattr(
        "app.connectors.routes.sync_gmail_invoices",
        lambda *a, **kw: {"ok": True, "queued_count": 2, "skipped_count": 0},
    )
    monkeypatch.setattr(
        "app.connectors.routes.sync_dropbox_invoices",
        lambda *a, **kw: {"ok": True, "queued_count": 1, "skipped_count": 1},
    )

    # Reviewer and Admin can sync Composio sources
    gm_res = client.post("/connectors/gmail/sync", headers=r_hdr)
    assert gm_res.status_code == 200
    assert gm_res.json()["queued_count"] == 2

    db_res = client.post("/connectors/dropbox/sync", headers=a_hdr)
    assert db_res.status_code == 200
    assert db_res.json()["queued_count"] == 1

    # Legacy microsoft sync is rejected
    assert client.post("/connectors/microsoft/sync", headers=a_hdr).status_code == 400


def test_legacy_native_oauth_and_inbound_email_routes_removed():
    client = TestClient(app)
    a_hdr, _, _, _ = _signup_staff(client)

    assert client.post("/connectors/inbound_email/activate", headers=a_hdr).status_code in (404, 405, 410)
    assert client.post("/webhooks/inbound-email", json={}).status_code in (404, 405, 410)
    for provider in ("slack", "sheets", "quickbooks", "dropbox", "xero"):
        assert client.get(f"/connect/{provider}/callback?code=x&state=y").status_code == 404
    assert client.get("/callback?code=x&state=y").status_code == 404
