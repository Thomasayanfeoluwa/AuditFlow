"""API endpoint tests for Phase 10 connectors, Xero OAuth, logs, retries, and Word export."""

from __future__ import annotations

import io
import uuid
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.connectors.base import ConnectorResult
from app.db.models import CompanyConnector, ConnectorLog, Document, Record
from app.db.session import SessionLocal
from app.main import app


def _signup_staff(client: TestClient) -> tuple[dict, dict, dict, uuid.UUID]:
    tag = uuid.uuid4().hex[:6]
    adm = client.post(
        "/signup",
        json={
            "company_name": f"ConnApi-{tag}",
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


def _seed_record_for_company(
    company_id: uuid.UUID, *, status: str = "approved", inv_num: str = "INV-700"
) -> uuid.UUID:
    with SessionLocal() as db:
        doc = Document(
            company_id=company_id,
            sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            filename="api_conn.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=512,
            storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
            uploaded_by="adm@demo.test",
        )
        db.add(doc)
        db.flush()

        rec = Record(
            company_id=company_id,
            document_id=doc.id,
            vendor="Kora Digital",
            invoice_number=inv_num,
            invoice_date=date(2026, 12, 1),
            currency="USD",
            subtotal=Decimal("200.00"),
            tax=Decimal("20.00"),
            total=Decimal("220.00"),
            status=status,
        )
        db.add(rec)
        db.commit()
        return rec.id


def test_push_xero_endpoint_rbac_status_and_idempotency(monkeypatch):
    client = TestClient(app)
    a_hdr, r_hdr, _, comp_id = _signup_staff(client)
    unapproved_id = _seed_record_for_company(comp_id, status="needs_review", inv_num="INV-701")
    approved_id = _seed_record_for_company(comp_id, status="approved", inv_num="INV-702")

    # Reviewer cannot push to Xero
    assert client.post(f"/records/{approved_id}/push/xero", headers=r_hdr).status_code == 403
    # Unapproved record returns 409
    assert client.post(f"/records/{unapproved_id}/push/xero", headers=a_hdr).status_code == 409

    calls = 0

    def _mock_push(_db, _rec, actor="system"):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ConnectorResult(
                ok=True,
                status="success",
                connector_name="xero",
                external_id="xero-api-1",
                response_payload={"external_id": "xero-api-1", "total_matched": True},
            )
        return ConnectorResult(
            ok=True,
            status="skipped",
            connector_name="xero",
            response_payload={"reason": "already_delivered"},
        )

    monkeypatch.setattr("app.main.push_record_to_xero", _mock_push)

    first = client.post(f"/records/{approved_id}/push/xero", headers=a_hdr)
    assert first.status_code == 200
    assert first.json()["ok"] is True
    assert first.json()["external_id"] == "xero-api-1"

    second = client.post(f"/records/{approved_id}/push/xero", headers=a_hdr)
    assert second.status_code == 200
    assert second.json()["status"] == "skipped"


def test_connector_log_isolation_and_retry(monkeypatch):
    client = TestClient(app)
    a1_hdr, _, _, comp1_id = _signup_staff(client)
    a2_hdr, _, _, _ = _signup_staff(client)
    rec1_id = _seed_record_for_company(comp1_id, status="approved", inv_num="INV-801")

    with SessionLocal() as db:
        log_row = ConnectorLog(
            record_id=rec1_id,
            connector_name="sheets",
            status="failed",
            attempt=3,
            request_payload={"company_id": str(comp1_id), "vendor": "Kora Digital"},
            error_message="HTTP 503",
        )
        db.add(log_row)
        db.commit()
        log_id = str(log_row.id)

    # Company 1 sees it; Company 2 does not and cannot retry it
    logs1 = client.get("/connectors/log?status_filter=failed", headers=a1_hdr).json()
    assert any(item["id"] == log_id for item in logs1["items"])

    logs2 = client.get("/connectors/log", headers=a2_hdr).json()
    assert logs2["total"] == 0
    assert client.post(f"/connectors/log/{log_id}/retry", headers=a2_hdr).status_code == 403

    monkeypatch.setattr(
        "app.main.retry_connector_log",
        lambda _db, _row, actor="admin": ConnectorResult(
            ok=True,
            status="success",
            connector_name="sheets",
            external_id="row-99",
            response_payload={"row_number": 99},
        ),
    )
    retried = client.post(f"/connectors/log/{log_id}/retry", headers=a1_hdr)
    assert retried.status_code == 200
    assert retried.json()["ok"] is True
    assert retried.json()["status"] == "success"


def test_xero_oauth_flow_saves_and_masks_tokens(monkeypatch):
    client = TestClient(app)
    a_hdr, _, _, comp_id = _signup_staff(client)

    client.put(
        "/connectors/xero",
        headers=a_hdr,
        json={
            "enabled": False,
            "config": {"client_id": "cid-live", "client_secret": "csec-live"},
        },
    )

    auth_resp = client.get("/connect/xero", headers=a_hdr)
    assert auth_resp.status_code == 200
    auth_url = auth_resp.json()["authorize_url"]
    assert "accounting.invoices" in auth_url
    assert "accounting.contacts" in auth_url

    parsed = urlparse(auth_url)
    state_val = parse_qs(parsed.query)["state"][0]

    monkeypatch.setattr(
        "app.main.exchange_xero_code",
        lambda **_kw: {
            "access_token": "tok-access-abc",
            "refresh_token": "tok-refresh-xyz",
            "token_expires_at": 9999999999,
            "tenant_id": "tenant-uuid-demo",
            "tenant_name": "Demo Company (Global)",
        },
    )

    cb = client.get(f"/connect/xero/callback?code=authcode123&state={state_val}")
    assert cb.status_code == 200
    assert "tenant-uuid-demo" in cb.text

    with SessionLocal() as db:
        row = db.query(CompanyConnector).filter_by(
            company_id=comp_id, connector_type="xero"
        ).one()
        assert row.enabled is True
        assert row.config["tenant_id"] == "tenant-uuid-demo"

    # refresh_token and access_token must be masked in GET /connectors
    conns = client.get("/connectors", headers=a_hdr).json()
    xero_item = next(c for c in conns if c["connector_type"] == "xero")
    assert xero_item["config"]["refresh_token"].startswith("••••")
    assert "tok-refresh-xyz" not in xero_item["config"]["refresh_token"]


def test_export_docx_endpoint(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = TestClient(app)
    a_hdr, r_hdr, u_hdr, comp_id = _signup_staff(client)
    _seed_record_for_company(comp_id, status="approved", inv_num="INV-901")

    assert client.post("/export/docx", headers=u_hdr).status_code == 403

    resp = client.post("/export/docx", headers=r_hdr)
    assert resp.status_code == 200
    assert "wordprocessingml.document" in resp.headers["content-type"]

    doc = DocxDocument(io.BytesIO(resp.content))
    full_text = "\n".join(p.text for p in doc.paragraphs)
    assert "AuditFlow" in full_text
    assert len(doc.tables) == 3
