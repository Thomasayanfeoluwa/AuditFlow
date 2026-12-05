"""Tests for page-aware chunking and pgvector chunk store (app/retrieval/store.py)."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.db.models import Chunk, Company, Document, Record
from app.db.session import SessionLocal
from app.parsers.router import ParsedDocument
from app.retrieval.embed import EmbeddingBatch
from app.retrieval.store import (
    chunk_pages,
    chunk_parsed_document,
    index_record_chunks,
    search_vector,
)


def _basis_vec(index: int, dims: int = 1536) -> list[float]:
    vec = [0.0] * dims
    vec[index] = 1.0
    return vec


def test_chunk_pages_preserves_page_numbers_and_overlap():
    p1 = " ".join(f"alpha{i}" for i in range(60))
    p2 = "beta clause on page two"
    chunks = chunk_pages([(1, p1), (2, p2), (3, "   ")], chunk_size=120, overlap=30)

    p1_chunks = [c for c in chunks if c.page_number == 1]
    p2_chunks = [c for c in chunks if c.page_number == 2]
    p3_chunks = [c for c in chunks if c.page_number == 3]

    assert len(p1_chunks) > 1
    assert [c.position for c in p1_chunks] == list(range(len(p1_chunks)))
    assert len(p2_chunks) == 1
    assert p2_chunks[0].position == 0
    assert p3_chunks == []


def test_chunk_parsed_document_uses_pages_metadata_or_fallback():
    multi = ParsedDocument(
        text="p1\n\np2",
        page_count=2,
        file_type="pdf",
        metadata={
            "pages": [
                {"page_number": 1, "text": "Invoice summary"},
                {"page_number": 2, "text": "Late fee is 2 percent per month"},
            ]
        },
    )
    chunks = chunk_parsed_document(multi)
    assert [(c.page_number, c.text) for c in chunks] == [
        (1, "Invoice summary"),
        (2, "Late fee is 2 percent per month"),
    ]

    single = ParsedDocument(text="Plain text receipt", page_count=1, file_type="text")
    single_chunks = chunk_parsed_document(single)
    assert len(single_chunks) == 1
    assert single_chunks[0].page_number == 1


def test_store_pgvector_indexing_isolation_and_filters(monkeypatch):
    def fake_embed_docs(texts, **kwargs):
        model = kwargs.get("model") or "gemini-embedding-2"
        vecs = []
        for t in texts:
            if "late fee" in t.lower():
                vecs.append(_basis_vec(0))
            elif "warranty" in t.lower():
                vecs.append(_basis_vec(1))
            else:
                vecs.append(_basis_vec(2))
        return EmbeddingBatch(
            vectors=vecs,
            model=model,
            provider="gemini",
            dimensions=1536,
            latency_ms=1.0,
        )

    def fake_embed_query(query, **kwargs):
        model = kwargs.get("model") or "gemini-embedding-2"
        vec = _basis_vec(0) if "late" in query.lower() else _basis_vec(1)
        return EmbeddingBatch(
            vectors=[vec],
            model=model,
            provider="gemini",
            dimensions=1536,
            latency_ms=1.0,
        )

    monkeypatch.setattr("app.retrieval.store.embed_documents", fake_embed_docs)
    monkeypatch.setattr("app.retrieval.store.embed_query", fake_embed_query)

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
                Company(id=c1_id, name=f"CoOne-{c1_id.hex[:6]}"),
                Company(id=c2_id, name=f"CoTwo-{c2_id.hex[:6]}"),
                Document(
                    id=d1_id,
                    company_id=c1_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="acme_contract.pdf",
                    file_type="pdf",
                    size_bytes=120,
                    storage_path=f"test/{d1_id}.pdf",
                ),
                Document(
                    id=d2_id,
                    company_id=c2_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename="other_company.pdf",
                    file_type="pdf",
                    size_bytes=120,
                    storage_path=f"test/{d2_id}.pdf",
                ),
                Record(
                    id=r1_id,
                    document_id=d1_id,
                    company_id=c1_id,
                    vendor="Acme Corp",
                    invoice_number="INV-101",
                    invoice_date=date(2026, 5, 10),
                    status="approved",
                ),
                Record(
                    id=r2_id,
                    document_id=d2_id,
                    company_id=c2_id,
                    vendor="Secret Competitor",
                    invoice_number="INV-999",
                    invoice_date=date(2026, 5, 10),
                    status="approved",
                ),
            ]
        )
        db.commit()

        # Index r1 twice to verify idempotency (old chunks replaced cleanly)
        count1 = index_record_chunks(
            db,
            record_id=r1_id,
            document_id=d1_id,
            pages=[(1, "Standard terms"), (2, "Late fee is 1.5% monthly")],
        )
        assert count1 == 2
        count2 = index_record_chunks(
            db,
            record_id=r1_id,
            document_id=d1_id,
            pages=[(1, "Standard terms"), (2, "Late fee is 1.5% monthly")],
        )
        assert count2 == 2

        # Index r2 for Company 2 with the exact same "late fee" vector
        index_record_chunks(
            db,
            record_id=r2_id,
            document_id=d2_id,
            pages=[(1, "Company 2 late fee secret clause")],
        )

        # 1. Company 1 search finds ONLY Company 1's page 2 chunk
        hits = search_vector(db, "What is the late fee?", company_id=c1_id, top_k=5)
        assert len(hits) == 2
        assert hits[0].record_id == r1_id
        assert hits[0].page_number == 2
        assert hits[0].score > 0.99
        assert all(h.record_id != r2_id for h in hits)

        # 2. Missing company_id without explicit flag is blocked
        with pytest.raises(ValueError, match="company_id is required"):
            search_vector(db, "late fee", company_id=None)

        # 3. Different embedding model does NOT match chunks indexed under gemini-embedding-2
        other_model_hits = search_vector(
            db,
            "late fee",
            company_id=c1_id,
            model="gemini-embedding-001",
        )
        assert other_model_hits == []

        # 4. Vendor and date metadata filters work
        assert (
            len(
                search_vector(
                    db,
                    "late fee",
                    company_id=c1_id,
                    vendor="Acme",
                    date_from=date(2026, 5, 1),
                    date_to=date(2026, 5, 31),
                )
            )
            == 2
        )
        assert (
            search_vector(
                db,
                "late fee",
                company_id=c1_id,
                vendor="NonExistentVendor",
            )
            == []
        )
    finally:
        # Clean up test rows in reverse FK order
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
