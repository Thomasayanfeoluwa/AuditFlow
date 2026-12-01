"""Tests for records, documents, batches, pipeline overview, and audit routes."""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.agent.investigator as inv_mod
import app.intake.router as intake_router_mod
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


def _headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/signin", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_records_list_isolation_and_detail(client, monkeypatch):
    # Prevent background AI execution during upload test
    monkeypatch.setattr(intake_router_mod, "run_pipeline", lambda _rid: None)

    grace_hdr = _headers(client, "grace@auditflow.demo", "uploader123")
    amara_hdr = _headers(client, "amara@auditflow.demo", "admin123")

    grace_content = f"Invoice from Grace Corp #{uuid.uuid4().hex}".encode()
    amara_content = f"Invoice from Amara Corp #{uuid.uuid4().hex}".encode()

    r1 = client.post(
        "/ingest",
        headers=grace_hdr,
        files={"file": ("grace_inv.txt", grace_content, "text/plain")},
    )
    assert r1.status_code == 200, r1.text
    grace_rid = r1.json()["record_id"]

    r2 = client.post(
        "/ingest",
        headers=amara_hdr,
        files={"file": ("amara_inv.txt", amara_content, "text/plain")},
    )
    assert r2.status_code == 200, r2.text
    amara_rid = r2.json()["record_id"]

    # Grace (uploader) sees her own file, not Amara's
    list_grace = client.get("/records", headers=grace_hdr)
    assert list_grace.status_code == 200
    grace_ids = {item["id"] for item in list_grace.json()["items"]}
    assert grace_rid in grace_ids
    assert amara_rid not in grace_ids

    # Grace gets 403 trying to view Amara's record or document
    assert client.get(f"/records/{amara_rid}", headers=grace_hdr).status_code == 403
    assert (
        client.get(f"/records/{amara_rid}/document", headers=grace_hdr).status_code
        == 403
    )

    # Amara (admin) sees both and can download the file bytes
    list_amara = client.get("/records", headers=amara_hdr)
    assert list_amara.status_code == 200
    amara_ids = {item["id"] for item in list_amara.json()["items"]}
    assert grace_rid in amara_ids
    assert amara_rid in amara_ids

    detail = client.get(f"/records/{grace_rid}", headers=amara_hdr)
    assert detail.status_code == 200
    assert detail.json()["filename"] == "grace_inv.txt"
    assert len(detail.json()["audit_events"]) >= 1

    doc_resp = client.get(f"/records/{grace_rid}/document", headers=amara_hdr)
    assert doc_resp.status_code == 200
    assert doc_resp.content == grace_content


def test_record_pending_and_events_and_overview(client, monkeypatch):
    reviewer_hdr = _headers(client, "daniel@auditflow.demo", "reviewer123")
    admin_hdr = _headers(client, "amara@auditflow.demo", "admin123")

    # Seed a document + record
    db = SessionLocal()
    try:
        doc = Document(
            sha256_hash=uuid.uuid4().hex,
            filename="pending_test.txt",
            file_type="text",
            mime_type="text/plain",
            size_bytes=50,
            storage_path="pending_test.txt",
            uploaded_by="daniel@auditflow.demo",
        )
        db.add(doc)
        db.flush()
        rec = Record(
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
                record_id=rec.id,
                event_type="document.uploaded",
                actor="daniel@auditflow.demo",
                payload={"filename": "pending_test.txt"},
            )
        )
        db.commit()
        rid = str(rec.id)
    finally:
        db.close()

    # Pause graph at approve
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

    # 1. Pending check returns packet + record_version
    pend = client.get(f"/records/{rid}/pending", headers=reviewer_hdr)
    assert pend.status_code == 200
    pend_json = pend.json()
    assert pend_json["is_pending"] is True
    assert pend_json["pending_type"] == "review"
    assert pend_json["packet"]["record_version"] == 1

    # 2. Events list returns RunEvent history
    evs = client.get(f"/records/{rid}/events", headers=reviewer_hdr)
    assert evs.status_code == 200
    assert any(e["step"] == "extract" for e in evs.json())

    # 3. Pipeline overview returns status counts
    ov = client.get("/pipeline/overview", headers=reviewer_hdr)
    assert ov.status_code == 200
    assert ov.json()["total_records"] >= 1
    assert "by_status" in ov.json()

    # 4. Audit trail returns filtered results for Admin
    aud = client.get(
        f"/audit?record_id={rid}&event_type=document.uploaded",
        headers=admin_hdr,
    )
    assert aud.status_code == 200
    assert aud.json()["total"] >= 1
    assert aud.json()["items"][0]["actor"] == "daniel@auditflow.demo"


def test_batch_upload_and_status(client, monkeypatch):
    monkeypatch.setattr(intake_router_mod, "run_pipeline", lambda _rid: None)

    grace_hdr = _headers(client, "grace@auditflow.demo", "uploader123")
    f1 = f"Invoice A {uuid.uuid4().hex}".encode()
    f2 = f"Invoice B {uuid.uuid4().hex}".encode()

    resp = client.post(
        "/batches",
        headers=grace_hdr,
        files=[
            ("files", ("batch_a.txt", f1, "text/plain")),
            ("files", ("batch_b.txt", f2, "text/plain")),
            # Duplicate inside same batch should be recorded as rejected without crashing
            ("files", ("batch_a_dup.txt", f1, "text/plain")),
        ],
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["accepted_count"] == 2
    assert body["rejected_count"] == 1
    batch_id = body["batch_id"]

    # Retrieve batch progress
    detail = client.get(f"/batches/{batch_id}", headers=grace_hdr)
    assert detail.status_code == 200
    assert len(detail.json()["items"]) == 2

    # List batches
    listed = client.get("/batches", headers=grace_hdr)
    assert listed.status_code == 200
    assert any(b["id"] == batch_id for b in listed.json())
