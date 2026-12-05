"""Tests for hybrid search (vector + keyword RRF + optional reranker)."""

from __future__ import annotations

import uuid
from datetime import date

from app.db.models import Chunk, Company, Document, Record
from app.db.session import SessionLocal
from app.retrieval.embed import EmbeddingBatch, EmbeddingError
from app.retrieval.hybrid import (
    reciprocal_rank_fusion,
    rerank_chunks,
    search_hybrid,
    search_keyword,
)
from app.retrieval.store import RetrievedChunk, index_record_chunks


def _make_chunk(cid: uuid.UUID, text: str, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=cid,
        record_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        filename="inv.pdf",
        vendor="Acme",
        invoice_number="INV-1",
        page_number=1,
        position=0,
        chunk_text=text,
        score=score,
        embedding_model="gemini-embedding-2",
    )


def test_reciprocal_rank_fusion_promotes_overlap():
    c1 = _make_chunk(uuid.uuid4(), "only vector top", 0.90)
    c2 = _make_chunk(uuid.uuid4(), "in both lists", 0.78)
    c3 = _make_chunk(uuid.uuid4(), "only keyword top", 0.65)

    merged = reciprocal_rank_fusion([c1, c2], [c3, c2], top_k=3)
    assert merged[0].chunk_id == c2.chunk_id
    assert merged[0].score == 0.78


def test_rerank_chunks_reorders_on_200_and_falls_back_on_error(monkeypatch):
    c1 = _make_chunk(uuid.uuid4(), "Shipping is free", 0.80)
    c2 = _make_chunk(uuid.uuid4(), "Late fee is 2% monthly", 0.75)

    class OkResp:
        status_code = 200

        def json(self):
            return {
                "rankings": [
                    {"index": 1, "logit": -1.5},
                    {"index": 0, "logit": -4.2},
                ]
            }

    monkeypatch.setattr("app.retrieval.hybrid.settings.nvidia_nim_api_key", "nv-key")
    monkeypatch.setattr("app.retrieval.hybrid.httpx.post", lambda *a, **kw: OkResp())

    ranked, used = rerank_chunks(
        "late fee", [c1, c2], model="nvidia/nemotron-3.5-rerank-1b"
    )
    assert used is True
    assert ranked[0].chunk_id == c2.chunk_id

    # Now simulate HTTP 500 -> safe fallback to original order
    class ErrResp:
        status_code = 500

    monkeypatch.setattr("app.retrieval.hybrid.httpx.post", lambda *a, **kw: ErrResp())
    fallback_ranked, used_err = rerank_chunks(
        "late fee", [c1, c2], model="nvidia/nemotron-3.5-rerank-1b"
    )
    assert used_err is False
    assert fallback_ranked[0].chunk_id == c1.chunk_id


def test_postgres_keyword_search_and_embedding_fallback(monkeypatch):
    def fake_embed_docs(texts, **kwargs):
        vecs = []
        for i, _ in enumerate(texts):
            v = [0.0] * 1536
            v[i % 10] = 1.0
            vecs.append(v)
        return EmbeddingBatch(
            vectors=vecs,
            model="gemini-embedding-2",
            provider="gemini",
            dimensions=1536,
            latency_ms=1.0,
        )

    monkeypatch.setattr("app.retrieval.store.embed_documents", fake_embed_docs)

    db = SessionLocal()
    c1_id = uuid.uuid4()
    c2_id = uuid.uuid4()
    d1_id = uuid.uuid4()
    d2_id = uuid.uuid4()
    r1_id = uuid.uuid4()
    r2_id = uuid.uuid4()
    try:
        db.add_all(
            [
                Company(id=c1_id, name=f"HybridCo1-{c1_id.hex[:6]}"),
                Company(id=c2_id, name=f"HybridCo2-{c2_id.hex[:6]}"),
                Document(
                    id=d1_id,
                    company_id=c1_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="inv_5001.pdf",
                    file_type="pdf",
                    size_bytes=100,
                    storage_path=f"test/{d1_id}.pdf",
                ),
                Document(
                    id=d2_id,
                    company_id=c2_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="secret.pdf",
                    file_type="pdf",
                    size_bytes=100,
                    storage_path=f"test/{d2_id}.pdf",
                ),
                Record(
                    id=r1_id,
                    document_id=d1_id,
                    company_id=c1_id,
                    vendor="Kora Digital",
                    invoice_number="INV-5001",
                    invoice_date=date(2026, 6, 1),
                    status="approved",
                ),
                Record(
                    id=r2_id,
                    document_id=d2_id,
                    company_id=c2_id,
                    vendor="Other Vendor",
                    invoice_number="INV-5001",
                    invoice_date=date(2026, 6, 1),
                    status="approved",
                ),
            ]
        )
        db.commit()

        index_record_chunks(
            db,
            record_id=r1_id,
            document_id=d1_id,
            pages=[
                (1, "Consulting services for June"),
                (2, "Invoice INV-5001: overdue penalty fee is 2% monthly."),
            ],
        )
        index_record_chunks(
            db,
            record_id=r2_id,
            document_id=d2_id,
            pages=[(1, "Confidential INV-5001 overdue penalty fee 99%")],
        )

        # Keyword search finds page 2 for Company 1 only
        kw_hits = search_keyword(
            db, "What is the penalty fee on INV-5001?", company_id=c1_id
        )
        assert len(kw_hits) == 1
        assert kw_hits[0].record_id == r1_id
        assert kw_hits[0].page_number == 2

        # Force vector embedding failure -> search_hybrid falls back to keyword cleanly
        monkeypatch.setattr(
            "app.retrieval.store.embed_query",
            lambda *a, **kw: (_ for _ in ()).throw(EmbeddingError("Gemini down")),
        )
        res = search_hybrid(
            db,
            "overdue penalty fee",
            company_id=c1_id,
            reranker_model="",
        )
        assert res.used_keyword_fallback is True
        assert res.used_hybrid is False
        assert len(res.chunks) == 1
        assert res.chunks[0].record_id == r1_id
        assert res.chunks[0].page_number == 2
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
        db.query(Company).filter(Company.id.in_([c1_id, c2_id])).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()
