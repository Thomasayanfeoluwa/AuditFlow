"""P7.3 — POST /ingest must be fast, must persist, must trigger the pipeline."""

from __future__ import annotations

import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.db.models import Document, Record
from app.db.session import SessionLocal
from app.intake.checks import MAX_SIZE_BYTES
from app.main import app


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture
def stub_graph(monkeypatch):
    """Replace the graph with a fixed-output stub. No AI, no cost, <10ms."""
    class _Stub:
        def invoke(self, state, config=None):
            return {**state, "route": "auto_approve", "validation_flags": [], "r2_model": "stub"}
    monkeypatch.setattr("app.graph.runner._get_graph", lambda: _Stub())


def _tiny_txt(_tag: str = "") -> bytes:
    """Unique content per call so repeated runs never collide on SHA-256."""
    return f"Vendor: Acme\nTotal: 100.00\nref: {uuid.uuid4().hex}".encode()


def test_ingest_returns_immediately(client, monkeypatch):
    """Endpoint work (excluding the pipeline) finishes in under 2s."""
    monkeypatch.setattr("app.intake.router.run_pipeline", lambda rid: None)
    start = time.perf_counter()
    r = client.post("/ingest", files={"file": ("tiny.txt", _tiny_txt("t1"), "text/plain")})
    elapsed = time.perf_counter() - start
    assert r.status_code == 200, r.text
    assert "record_id" in r.json()
    assert elapsed < 2.0, f"endpoint took {elapsed:.2f}s"


def test_ingest_creates_document_and_record(client, monkeypatch):
    monkeypatch.setattr("app.intake.router.run_pipeline", lambda rid: None)
    r = client.post("/ingest", files={"file": ("tiny2.txt", _tiny_txt("t2"), "text/plain")})
    assert r.status_code == 200
    record_id = r.json()["record_id"]

    db = SessionLocal()
    try:
        rec = db.get(Record, uuid.UUID(record_id))
        assert rec is not None
        assert rec.status == "pending"
        doc = db.get(Document, rec.document_id)
        assert doc is not None
        assert doc.filename == "tiny2.txt"
        assert doc.file_type == "text"
        assert doc.mime_type is not None
    finally:
        db.close()


def test_ingest_rejects_oversize(client):
    huge = b"x" * (MAX_SIZE_BYTES + 1)
    r = client.post("/ingest", files={"file": ("huge.txt", huge, "text/plain")})
    assert r.status_code == 413


def test_ingest_pipeline_updates_status(client, stub_graph):
    """End-to-end: POST → background task runs → record.status is updated."""
    r = client.post("/ingest", files={"file": ("e2e.txt", _tiny_txt("e2e"), "text/plain")})
    assert r.status_code == 200
    record_id = r.json()["record_id"]

    db = SessionLocal()
    try:
        rec = None
        for _ in range(30):
            db.expire_all()
            rec = db.get(Record, uuid.UUID(record_id))
            if rec and rec.status != "pending":
                break
            time.sleep(0.1)
        assert rec is not None
        assert rec.status == "auto_approved", f"got {rec.status}"
    finally:
        db.close()
