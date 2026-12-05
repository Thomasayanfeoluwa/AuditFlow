"""Tests for Phase 9 wiring: search_document tool, runner indexing, POST /ask."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agent.tools import search_document
from app.auth import Role, User, create_access_token, hash_password
from app.db.models import Chunk, Company, Document, Record, UserAccount
from app.db.session import SessionLocal
from app.graph.runner import run_pipeline
from app.main import app
from app.retrieval.embed import EmbeddingBatch
from app.retrieval.store import index_record_chunks


def _basis_vec(idx: int = 0) -> list[float]:
    v = [0.0] * 1536
    v[idx] = 1.0
    return v


def test_search_document_tool_live_and_empty(monkeypatch):
    monkeypatch.setattr(
        "app.retrieval.store.embed_documents",
        lambda texts, **kw: EmbeddingBatch(
            vectors=[
                _basis_vec(0 if "late fee" in t.lower() else 1)
                for t in texts
            ],
            model="gemini-embedding-2",
            provider="gemini",
            dimensions=1536,
            latency_ms=1.0,
        ),
    )
    monkeypatch.setattr(
        "app.retrieval.store.embed_query",
        lambda q, **kw: EmbeddingBatch(
            vectors=[_basis_vec(0)],
            model="gemini-embedding-2",
            provider="gemini",
            dimensions=1536,
            latency_ms=1.0,
        ),
    )

    db = SessionLocal()
    c_id = uuid.uuid4()
    d_id = uuid.uuid4()
    r_id = uuid.uuid4()
    try:
        db.add_all(
            [
                Company(id=c_id, name=f"ToolCo-{c_id.hex[:6]}"),
                Document(
                    id=d_id,
                    company_id=c_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="tool_doc.pdf",
                    file_type="pdf",
                    size_bytes=100,
                    storage_path=f"test/{d_id}.pdf",
                ),
                Record(
                    id=r_id,
                    document_id=d_id,
                    company_id=c_id,
                    vendor="ToolVendor",
                    invoice_number="INV-88",
                    status="needs_review",
                ),
            ]
        )
        db.commit()

        # Before indexing -> not_available
        empty_res = search_document(db, r_id, "late fee")
        assert empty_res["status"] == "not_available"

        # After indexing -> ok with page number
        index_record_chunks(
            db,
            record_id=r_id,
            document_id=d_id,
            pages=[(1, "Summary"), (3, "Late fee is 3% per month")],
        )
        ok_res = search_document(db, r_id, "late fee")
        assert ok_res["status"] == "ok"
        assert ok_res["match_count"] >= 1
        assert ok_res["matches"][0]["page_number"] == 3
    finally:
        db.query(Chunk).filter(Chunk.record_id == r_id).delete(
            synchronize_session=False
        )
        db.query(Record).filter(Record.id == r_id).delete(
            synchronize_session=False
        )
        db.query(Document).filter(Document.id == d_id).delete(
            synchronize_session=False
        )
        db.query(Company).filter(Company.id == c_id).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()


def test_post_ask_auth_roles_isolation_and_answers(monkeypatch):
    monkeypatch.setattr(
        "app.retrieval.store.embed_documents",
        lambda texts, **kw: EmbeddingBatch(
            vectors=[_basis_vec(0) for _ in texts],
            model="gemini-embedding-2",
            provider="gemini",
            dimensions=1536,
            latency_ms=1.0,
        ),
    )
    monkeypatch.setattr(
        "app.retrieval.store.embed_query",
        lambda q, **kw: EmbeddingBatch(
            vectors=[_basis_vec(0)],
            model="gemini-embedding-2",
            provider="gemini",
            dimensions=1536,
            latency_ms=1.0,
        ),
    )

    class FakeModels:
        def generate_content(self, *, model, contents, config):
            return SimpleNamespace(
                text="Warranty lasts 12 months [warranty.pdf p.2]."
            )

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr("app.retrieval.qa.settings.gemini_api_key", "fake-key")
    monkeypatch.setattr("app.retrieval.qa.genai.Client", FakeClient)

    db = SessionLocal()
    c1_id = uuid.uuid4()
    c2_id = uuid.uuid4()
    u_rev_id = uuid.uuid4()
    u_up_id = uuid.uuid4()
    d1_id = uuid.uuid4()
    d2_id = uuid.uuid4()
    r1_id = uuid.uuid4()
    r2_id = uuid.uuid4()
    try:
        db.add_all(
            [
                Company(id=c1_id, name=f"AskCo1-{c1_id.hex[:6]}"),
                Company(id=c2_id, name=f"AskCo2-{c2_id.hex[:6]}"),
                UserAccount(
                    id=u_rev_id,
                    company_id=c1_id,
                    name="Reviewer",
                    email=f"rev-{u_rev_id.hex[:6]}@test.local",
                    password_hash=hash_password("Pass123!"),
                    role="reviewer",
                    is_active=True,
                ),
                UserAccount(
                    id=u_up_id,
                    company_id=c1_id,
                    name="Uploader",
                    email=f"up-{u_up_id.hex[:6]}@test.local",
                    password_hash=hash_password("Pass123!"),
                    role="uploader",
                    is_active=True,
                ),
                Document(
                    id=d1_id,
                    company_id=c1_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="warranty.pdf",
                    file_type="pdf",
                    size_bytes=100,
                    storage_path=f"test/{d1_id}.pdf",
                ),
                Document(
                    id=d2_id,
                    company_id=c2_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="other.pdf",
                    file_type="pdf",
                    size_bytes=100,
                    storage_path=f"test/{d2_id}.pdf",
                ),
                Record(
                    id=r1_id,
                    document_id=d1_id,
                    company_id=c1_id,
                    vendor="Kora",
                    invoice_number="INV-9001",
                    invoice_date=date(2026, 8, 1),
                    currency="USD",
                    total=Decimal("450.00"),
                    status="approved",
                ),
                Record(
                    id=r2_id,
                    document_id=d2_id,
                    company_id=c2_id,
                    vendor="SecretCo",
                    invoice_number="INV-9002",
                    status="approved",
                ),
            ]
        )
        db.commit()

        index_record_chunks(
            db,
            record_id=r1_id,
            document_id=d1_id,
            pages=[(2, "Hardware warranty lasts 12 months from delivery.")],
        )

        rev_token = create_access_token(
            User(
                id=str(u_rev_id),
                email=f"rev-{u_rev_id.hex[:6]}@test.local",
                name="Reviewer",
                role=Role.reviewer,
                company_id=str(c1_id),
            )
        )
        up_token = create_access_token(
            User(
                id=str(u_up_id),
                email=f"up-{u_up_id.hex[:6]}@test.local",
                name="Uploader",
                role=Role.uploader,
                company_id=str(c1_id),
            )
        )

        client = TestClient(app)

        # Unauthenticated rejected
        assert client.post("/ask", json={"question": "warranty"}).status_code == 401

        # Uploader rejected (Reviewer+ required)
        assert (
            client.post(
                "/ask",
                headers={"Authorization": f"Bearer {up_token}"},
                json={"question": "warranty"},
            ).status_code
            == 403
        )

        # Cross-company record_id blocked
        assert (
            client.post(
                "/ask",
                headers={"Authorization": f"Bearer {rev_token}"},
                json={"question": "warranty", "record_id": str(r2_id)},
            ).status_code
            == 403
        )

        # Exact DB lookup works
        db_resp = client.post(
            "/ask",
            headers={"Authorization": f"Bearer {rev_token}"},
            json={"question": "What is the total of INV-9001?"},
        )
        assert db_resp.status_code == 200
        assert db_resp.json()["mode"] == "db"
        assert "450.00" in db_resp.json()["answer"]

        # Semantic retrieval with citation works
        rag_resp = client.post(
            "/ask",
            headers={"Authorization": f"Bearer {rev_token}"},
            json={"question": "How long is the warranty?", "record_id": str(r1_id)},
        )
        assert rag_resp.status_code == 200
        body = rag_resp.json()
        assert body["mode"] == "retrieval"
        assert body["refused"] is False
        assert body["citations"][0]["filename"] == "warranty.pdf"
        assert body["citations"][0]["page_number"] == 2
    finally:
        db.query(Chunk).filter(Chunk.record_id.in_([r1_id, r2_id])).delete(
            synchronize_session=False
        )
        db.query(Record).filter(Record.id.in_([r1_id, r2_id])).delete(
            synchronize_session=False
        )
        db.query(Document).filter(Document.id.in_([d1_id, d2_id])).delete(
            synchronize_session=False
        )
        db.query(UserAccount).filter(
            UserAccount.id.in_([u_rev_id, u_up_id])
        ).delete(synchronize_session=False)
        db.query(Company).filter(Company.id.in_([c1_id, c2_id])).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()


def test_run_pipeline_continues_if_chunk_indexing_fails(monkeypatch, tmp_path):
    sample = tmp_path / "sample.txt"
    sample.write_text("Vendor: Acme\nTotal: 100.00", encoding="utf-8")

    db = SessionLocal()
    c_id = uuid.uuid4()
    d_id = uuid.uuid4()
    r_id = uuid.uuid4()
    try:
        db.add_all(
            [
                Company(id=c_id, name=f"PipeCo-{c_id.hex[:6]}"),
                Document(
                    id=d_id,
                    company_id=c_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="sample.txt",
                    file_type="text",
                    size_bytes=25,
                    storage_path="sample.txt",
                ),
                Record(
                    id=r_id,
                    document_id=d_id,
                    company_id=c_id,
                    status="pending",
                ),
            ]
        )
        db.commit()

        class FakeStorage:
            def path_for(self, _p):
                return sample

        class FakeGraph:
            def invoke(self, state, config):
                return {"route": "auto_approve", "validation_flags": []}

        monkeypatch.setattr("app.graph.runner.get_storage", lambda: FakeStorage())
        monkeypatch.setattr("app.graph.runner._get_graph", lambda: FakeGraph())
        monkeypatch.setattr(
            "app.graph.runner.index_parsed_document",
            lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("embed outage")),
        )

        run_pipeline(str(r_id))
        db.expire_all()
        rec = db.get(Record, r_id)
        assert rec is not None
        assert rec.status == "auto_approved"
    finally:
        db.query(Record).filter(Record.id == r_id).delete(
            synchronize_session=False
        )
        db.query(Document).filter(Document.id == d_id).delete(
            synchronize_session=False
        )
        db.query(Company).filter(Company.id == c_id).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()
