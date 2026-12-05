"""Tests for Q&A routing, versioned qa.md prompt, citations, and refusals."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.db.models import Company, Document, Record
from app.db.session import SessionLocal
from app.retrieval.hybrid import HybridSearchResult
from app.retrieval.qa import _PROMPT_PATH, PROMPT_VERSION, answer_question
from app.retrieval.store import RetrievedChunk


def test_qa_prompt_loaded_from_versioned_markdown():
    assert PROMPT_VERSION == "v1"
    assert _PROMPT_PATH.exists()
    assert "NOT_FOUND" in _PROMPT_PATH.read_text(encoding="utf-8")


def test_exact_invoice_and_aggregate_questions_route_to_db(monkeypatch):
    monkeypatch.setattr(
        "app.retrieval.qa.search_hybrid",
        lambda *a, **kw: (_ for _ in ()).throw(
            AssertionError("Should use DB, not search!")
        ),
    )

    db = SessionLocal()
    c_id = uuid.uuid4()
    d1_id = uuid.uuid4()
    d2_id = uuid.uuid4()
    r1_id = uuid.uuid4()
    r2_id = uuid.uuid4()
    try:
        db.add_all(
            [
                Company(id=c_id, name=f"QACo-{c_id.hex[:6]}"),
                Document(
                    id=d1_id,
                    company_id=c_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="acme_usd.pdf",
                    file_type="pdf",
                    size_bytes=100,
                    storage_path=f"test/{d1_id}.pdf",
                ),
                Document(
                    id=d2_id,
                    company_id=c_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="acme_ngn.pdf",
                    file_type="pdf",
                    size_bytes=100,
                    storage_path=f"test/{d2_id}.pdf",
                ),
                Record(
                    id=r1_id,
                    document_id=d1_id,
                    company_id=c_id,
                    vendor="Acme Corp",
                    invoice_number="INV-7001",
                    invoice_date=date(2026, 7, 10),
                    currency="USD",
                    subtotal=Decimal("100.00"),
                    tax=Decimal("10.00"),
                    total=Decimal("110.00"),
                    status="approved",
                ),
                Record(
                    id=r2_id,
                    document_id=d2_id,
                    company_id=c_id,
                    vendor="Acme Corp",
                    invoice_number="INV-7002",
                    invoice_date=date(2026, 7, 12),
                    currency="NGN",
                    subtotal=Decimal("50000.00"),
                    tax=Decimal("3750.00"),
                    total=Decimal("53750.00"),
                    status="approved",
                ),
            ]
        )
        db.commit()

        res = answer_question(
            db, "What is the total of INV-7001?", company_id=c_id
        )
        assert res.mode == "db"
        assert res.refused is False
        assert "110.00" in res.answer
        assert "USD" in res.answer

        agg = answer_question(
            db, "What is our total spend for Acme Corp?", company_id=c_id
        )
        assert agg.mode == "db"
        assert "USD totaling 110.00" in agg.answer
        assert "NGN totaling 53,750.00" in agg.answer

        missing = answer_question(
            db, "What is the total of INV-99999?", company_id=c_id
        )
        assert missing.mode == "refusal"
        assert missing.refused is True
    finally:
        db.query(Record).filter(Record.id.in_([r1_id, r2_id])).delete(
            synchronize_session=False
        )
        db.query(Document).filter(Document.id.in_([d1_id, d2_id])).delete(
            synchronize_session=False
        )
        db.query(Company).filter(Company.id == c_id).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()


def test_retrieval_qa_cites_page_and_refuses_below_threshold(monkeypatch):
    c_id = uuid.uuid4()
    chunk = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        record_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        filename="service_contract.pdf",
        vendor="Kora Digital",
        invoice_number="INV-5001",
        page_number=2,
        position=0,
        chunk_text="Late payments accrue a 1.5% monthly interest penalty.",
        score=0.82,
        embedding_model="gemini-embedding-2",
    )

    monkeypatch.setattr(
        "app.retrieval.qa.search_hybrid",
        lambda *a, **kw: HybridSearchResult(
            chunks=[chunk],
            used_hybrid=True,
            used_reranker=False,
            used_keyword_fallback=False,
            latency_ms=5.0,
        ),
    )

    class FakeModels:
        def generate_content(self, *, model, contents, config):
            return SimpleNamespace(
                text="Late payments accrue 1.5% monthly interest [service_contract.pdf p.2]."
            )

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr("app.retrieval.qa.settings.gemini_api_key", "fake-key")
    monkeypatch.setattr("app.retrieval.qa.genai.Client", FakeClient)

    db = SessionLocal()
    try:
        res = answer_question(
            db, "What does the contract say about late fees?", company_id=c_id
        )
        assert res.mode == "retrieval"
        assert res.refused is False
        assert "[service_contract.pdf p.2]" in res.answer
        assert len(res.citations) == 1
        assert res.citations[0].page_number == 2

        low_chunk = RetrievedChunk(**{**chunk.__dict__, "score": 0.18})
        monkeypatch.setattr(
            "app.retrieval.qa.search_hybrid",
            lambda *a, **kw: HybridSearchResult(
                chunks=[low_chunk],
                used_hybrid=True,
                used_reranker=False,
                used_keyword_fallback=False,
                latency_ms=3.0,
            ),
        )
        refused = answer_question(
            db, "What is Kora's bank balance?", company_id=c_id, min_score=0.35
        )
        assert refused.mode == "refusal"
        assert refused.refused is True
    finally:
        db.close()


def test_retrieval_qa_refuses_when_llm_returns_not_found(monkeypatch):
    chunk = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        record_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        filename="notes.pdf",
        vendor="Acme",
        invoice_number="INV-1",
        page_number=1,
        position=0,
        chunk_text="Consulting hours billed at standard rate.",
        score=0.70,
        embedding_model="gemini-embedding-2",
    )
    monkeypatch.setattr(
        "app.retrieval.qa.search_hybrid",
        lambda *a, **kw: HybridSearchResult(
            chunks=[chunk],
            used_hybrid=True,
            used_reranker=False,
            used_keyword_fallback=False,
            latency_ms=4.0,
        ),
    )

    class FakeModels:
        def generate_content(self, *, model, contents, config):
            return SimpleNamespace(text="NOT_FOUND")

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr("app.retrieval.qa.settings.gemini_api_key", "fake-key")
    monkeypatch.setattr("app.retrieval.qa.genai.Client", FakeClient)

    db = SessionLocal()
    try:
        res = answer_question(
            db, "What is the CEO's private email?", company_id=uuid.uuid4()
        )
        assert res.mode == "refusal"
        assert res.refused is True
    finally:
        db.close()
