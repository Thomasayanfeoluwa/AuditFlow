"""Tests for multi-company isolation, usage caps, plugins, records, and audit."""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.agent.investigator as inv_mod
import app.intake.router as intake_router_mod
from app.config import settings
from app.db.models import AuditEvent, Document, Record, RunEvent
from app.db.session import SessionLocal
from app.graph.build import build_graph_persistent
from app.main import app


@pytest.fixture(scope="module", autouse=True)
def db_reachable():
    try:
        db = SessionLocal()
        db.execute(select(1))
        db.close()
    except Exception as e:
        pytest.skip(f"DB not reachable: {e}")


@pytest.fixture
def client():
    return TestClient(app)


def _create_company_and_staff(client: TestClient) -> tuple[dict, dict, dict]:
    tag = uuid.uuid4().hex[:6]
    admin_email = f"admin-{tag}@corp.demo"
    rev_email = f"rev-{tag}@corp.demo"
    up_email = f"up-{tag}@corp.demo"

    r_adm = client.post(
        "/signup",
        json={
            "company_name": f"Corp {tag}",
            "name": "Admin",
            "email": admin_email,
            "password": "Password123!",
        },
    )
    assert r_adm.status_code == 200
    a_hdr = {"Authorization": f"Bearer {r_adm.json()['access_token']}"}

    client.post(
        "/users",
        headers=a_hdr,
        json={
            "name": "Reviewer",
            "email": rev_email,
            "password": "Password123!",
            "role": "reviewer",
        },
    )
    client.post(
        "/users",
        headers=a_hdr,
        json={
            "name": "Uploader",
            "email": up_email,
            "password": "Password123!",
            "role": "uploader",
        },
    )

    rev_tok = client.post(
        "/signin", json={"email": rev_email, "password": "Password123!"}
    ).json()["access_token"]
    up_tok = client.post(
        "/signin", json={"email": up_email, "password": "Password123!"}
    ).json()["access_token"]

    return (
        a_hdr,
        {"Authorization": f"Bearer {rev_tok}"},
        {"Authorization": f"Bearer {up_tok}"},
    )


def test_company_and_uploader_isolation(client, monkeypatch):
    monkeypatch.setattr(intake_router_mod, "run_pipeline", lambda _rid: None)

    a1_hdr, r1_hdr, u1_hdr = _create_company_and_staff(client)
    a2_hdr, _, _ = _create_company_and_staff(client)

    up_content = f"Uploader Invoice #{uuid.uuid4().hex}".encode()
    adm_content = f"Admin Invoice #{uuid.uuid4().hex}".encode()

    up_resp = client.post(
        "/ingest",
        headers=u1_hdr,
        files={"file": ("up_inv.txt", up_content, "text/plain")},
    )
    assert up_resp.status_code == 200, up_resp.text
    up_rid = up_resp.json()["record_id"]

    adm_resp = client.post(
        "/ingest",
        headers=a1_hdr,
        files={"file": ("adm_inv.txt", adm_content, "text/plain")},
    )
    assert adm_resp.status_code == 200, adm_resp.text
    adm_rid = adm_resp.json()["record_id"]

    # Uploader only sees own file, blocked from Admin's file
    u_list = client.get("/records", headers=u1_hdr).json()["items"]
    u_ids = {x["id"] for x in u_list}
    assert up_rid in u_ids
    assert adm_rid not in u_ids
    assert client.get(f"/records/{adm_rid}", headers=u1_hdr).status_code == 403

    # Reviewer in same company sees both Uploader's and Admin's files
    r_list = client.get("/records", headers=r1_hdr).json()["items"]
    r_ids = {x["id"] for x in r_list}
    assert up_rid in r_ids
    assert adm_rid in r_ids

    # Admin in Company 2 CANNOT see Company 1's records at all
    a2_list = client.get("/records", headers=a2_hdr).json()["items"]
    assert a2_list == []
    assert client.get(f"/records/{up_rid}", headers=a2_hdr).status_code == 403
    assert client.get(f"/records/{up_rid}/document", headers=a2_hdr).status_code == 403

    # Company 1 Admin can download original document bytes
    doc_resp = client.get(f"/records/{up_rid}/document", headers=a1_hdr)
    assert doc_resp.status_code == 200
    assert doc_resp.content == up_content


def test_free_tier_three_upload_limit_option_b_and_creator_unrestricted(
    client, monkeypatch
):
    monkeypatch.setattr(intake_router_mod, "run_pipeline", lambda _rid: None)

    a_hdr, _, u_hdr = _create_company_and_staff(client)

# Action 1: single upload
    r1 = client.post(
        "/ingest",
        headers=u_hdr,
        files={
            "file": (
                "u1.txt",
                f"Invoice 1 from Demo Vendor\nRef: {uuid.uuid4().hex}\nTotal: 100.00 USD\n".encode(),
                "text/plain",
            )
        },
    )
    assert r1.status_code == 200, r1.text

    # Action 2: batch upload with 4 files (allowed under Option B!)
    r2 = client.post(
        "/batches",
        headers=a_hdr,
        files=[
            (
                "files",
                (
                    f"b{i}.txt",
                    f"Invoice B{i} from Demo Vendor\nRef: {uuid.uuid4().hex}\nTotal: 50.00 USD\n".encode(),
                    "text/plain",
                ),
            )
            for i in range(4)
        ],
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["accepted_count"] == 4

    # Action 3: third upload succeeds
    r3 = client.post(
        "/ingest",
        headers=u_hdr,
        files={
            "file": (
                "u3.txt",
                f"Invoice 3 from Demo Vendor\nRef: {uuid.uuid4().hex}\nTotal: 75.00 USD\n".encode(),
                "text/plain",
            )
        },
    )
    assert r3.status_code == 200, r3.text

    # Action 4: blocked by 3-use cap
    r4 = client.post(
        "/ingest",
        headers=a_hdr,
        files={
            "file": (
                "u4.txt",
                f"Invoice 4 from Demo Vendor\nRef: {uuid.uuid4().hex}\nTotal: 90.00 USD\n".encode(),
                "text/plain",
            )
        },
    )
    assert r4.status_code == 403, r4.text
    assert "limit reached" in r4.json()["detail"].lower()

    # Creator account can upload 5+ times unrestricted
    c_tok = client.post(
        "/signin",
        json={
            "email": settings.creator_email,
            "password": settings.creator_password,
        },
    ).json()["access_token"]
    c_hdr = {"Authorization": f"Bearer {c_tok}"}
    for i in range(5):
        rc = client.post(
            "/ingest",
            headers=c_hdr,
            files={
                "file": (
                    f"c{i}.txt",
                    f"Creator Invoice {i}\nRef: {uuid.uuid4().hex}\nTotal: 200.00 USD\n".encode(),
                    "text/plain",
                )
            },
        )
        assert rc.status_code == 200, rc.text

def test_self_service_connectors_per_company(client, monkeypatch):
    a_hdr, _, _ = _create_company_and_staff(client)

    # Cloud connectors reject raw webhook/credential keys
    bad_put = client.put(
        "/connectors/slack",
        headers=a_hdr,
        json={
            "enabled": True,
            "config": {"webhook_url": "https://hooks.slack.com/services/T00/B00/SECRET99"},
        },
    )
    assert bad_put.status_code == 400

    # Safe workspace selection settings save per company
    put_resp = client.put(
        "/connectors/slack",
        headers=a_hdr,
        json={
            "enabled": True,
            "config": {"channel_id": "C123", "channel": "#finance"},
        },
    )
    assert put_resp.status_code == 200, put_resp.text
    assert put_resp.json()["config"]["channel"] == "#finance"

    monkeypatch.setattr(
        "app.main.verify_composio_connection",
        lambda **_kw: {"ok": True, "message": "Slack is connected through Composio."},
    )
    test_resp = client.post("/connectors/slack/test", headers=a_hdr)
    assert test_resp.status_code == 200
    assert test_resp.json()["ok"] is True

    # Local Excel connector remains self-service without Composio
    excel_put = client.put(
        "/connectors/excel",
        headers=a_hdr,
        json={"enabled": True, "config": {}},
    )
    assert excel_put.status_code == 200
    excel_test = client.post("/connectors/excel/test", headers=a_hdr)
    assert excel_test.status_code == 200
    assert excel_test.json()["ok"] is True


def test_pending_events_overview_and_audit(client, monkeypatch):
    a_hdr, r_hdr, _ = _create_company_and_staff(client)
    me_a = client.get("/me", headers=a_hdr).json()
    company_id = uuid.UUID(me_a["company_id"])

    db = SessionLocal()
    try:
        doc = Document(
            company_id=company_id,
            sha256_hash=uuid.uuid4().hex,
            filename="pending_test.txt",
            file_type="text",
            mime_type="text/plain",
            size_bytes=50,
            storage_path="pending_test.txt",
            uploaded_by=me_a["email"],
        )
        db.add(doc)
        db.flush()
        rec = Record(
            company_id=company_id,
            document_id=doc.id,
            status="needs_review",
            vendor="Beta Ltd",
            invoice_number="INV-999",
            flags=[],
        )
        db.add(rec)
        db.flush()
        db.add(RunEvent(record_id=rec.id, step="extract", status="finished"))
        db.add(
            AuditEvent(
                company_id=company_id,
                record_id=rec.id,
                event_type="document.uploaded",
                actor=me_a["email"],
                payload={"filename": "pending_test.txt"},
            )
        )
        db.commit()
        rid = str(rec.id)
    finally:
        db.close()

    monkeypatch.setattr(
        inv_mod,
        "_default_gemini_call",
        lambda _m: json.dumps({"action": "done", "summary": "All clear"}),
    )
    graph = build_graph_persistent(
        node_registry={
            "extract": lambda s: {"inv": None, "inv_source": "mock"},
            "second_read": lambda s: {"inv2": None, "quotes2": {}, "r2_model": "mock"},
            "compare": lambda s: {"r14_flags": []},
            "validate": lambda s: {"validation_flags": []},
            "route": lambda s: {"route": "needs_review"},
        }
    )
    graph.invoke(
        {
            "record_id": rid,
            "text": "Beta Ltd Invoice INV-999 Total 250.00 USD",
            "img_bytes": None,
            "mime": "text/plain",
            "ocr_text": "Beta Ltd Invoice INV-999 Total 250.00 USD",
        },
        config={"configurable": {"thread_id": rid}},
    )

    pend = client.get(f"/records/{rid}/pending", headers=r_hdr)
    assert pend.status_code == 200
    assert pend.json()["is_pending"] is True
    assert pend.json()["packet"]["record_version"] == 1

    evs = client.get(f"/records/{rid}/events", headers=r_hdr)
    assert evs.status_code == 200
    assert any(e["step"] == "extract" for e in evs.json())

    ov = client.get("/pipeline/overview", headers=r_hdr)
    assert ov.status_code == 200
    assert ov.json()["total_records"] >= 1

    aud = client.get(
        f"/audit?record_id={rid}&event_type=document.uploaded",
        headers=a_hdr,
    )
    assert aud.status_code == 200
    assert aud.json()["total"] >= 1

def test_chat_feedback_audit_creator_only(client):
    a_hdr, _, _ = _create_company_and_staff(client)
    me_a = client.get("/me", headers=a_hdr).json()
    comp_uuid = uuid.UUID(me_a["company_id"])

    # Seed a chat.feedback audit event for this company
    with SessionLocal() as db:
        db.add(
            AuditEvent(
                company_id=comp_uuid,
                event_type="chat.feedback",
                actor="staff@corp.demo",
                payload={"vote": "up", "thread_id": "t-1", "message_id": "m-1"},
            )
        )
        db.commit()

    # Normal Company Admin is strictly blocked from seeing chat.feedback
    res_adm = client.get("/audit?event_type=chat.feedback", headers=a_hdr)
    assert res_adm.status_code == 200
    assert res_adm.json()["total"] == 0

    # Creator account CAN see chat.feedback
    c_tok = client.post(
        "/signin",
        json={
            "email": settings.creator_email,
            "password": settings.creator_password,
        },
    ).json()["access_token"]
    c_hdr = {"Authorization": f"Bearer {c_tok}"}
    res_creator = client.get("/audit?event_type=chat.feedback", headers=c_hdr)
    assert res_creator.status_code == 200
    assert res_creator.json()["total"] >= 1
