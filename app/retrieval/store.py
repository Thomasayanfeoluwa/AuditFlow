"""Page-aware document chunking and pgvector storage/search.

Enforces three strict invariants:
1. Every chunk keeps its exact page_number and per-page position so citations
   ([document p.N]) are always traceable.
2. Vector queries never mix embedding models (filtered by embedding_model).
3. Multi-tenancy: searches require a company_id (unless explicitly overridden)
   and join through Record so one company can never read another's chunks.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import Chunk, Document, Record
from app.parsers.router import ParsedDocument
from app.retrieval.embed import embed_documents, embed_query

VECTOR_COLUMN_DIMENSIONS = 1536


@dataclass(frozen=True)
class TextChunk:
    """A single chunk sliced from a specific document page."""

    page_number: int
    position: int
    text: str


@dataclass(frozen=True)
class RetrievedChunk:
    """A chunk returned from vector or hybrid search, with similarity score."""

    chunk_id: uuid.UUID
    record_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    vendor: str | None
    invoice_number: str | None
    page_number: int | None
    position: int
    chunk_text: str
    score: float
    embedding_model: str


def _split_page_text(
    text: str,
    chunk_size: int = 800,
    overlap: int = 150,
) -> list[str]:
    """Split a single page's text into overlapping pieces on clean boundaries."""
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be >= 0 and < chunk_size")
    if len(cleaned) <= chunk_size:
        return [cleaned]

    pieces: list[str] = []
    start = 0
    length = len(cleaned)
    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            # Prefer breaking on a newline or space near the end of the window.
            split_at = cleaned.rfind("\n", start + chunk_size // 2, end)
            if split_at == -1:
                split_at = cleaned.rfind(" ", start + chunk_size // 2, end)
            if split_at > start:
                end = split_at
        piece = cleaned[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= length:
            break
        start = max(end - overlap, start + 1)
    return pieces


def chunk_pages(
    pages: Sequence[tuple[int, str]],
    *,
    chunk_size: int = 800,
    overlap: int = 150,
) -> list[TextChunk]:
    """Convert (page_number, text) pairs into indexed TextChunks."""
    result: list[TextChunk] = []
    for page_number, page_text in pages:
        pieces = _split_page_text(
            page_text, chunk_size=chunk_size, overlap=overlap
        )
        for pos, piece in enumerate(pieces):
            result.append(
                TextChunk(
                    page_number=page_number,
                    position=pos,
                    text=piece,
                )
            )
    return result


def chunk_parsed_document(
    parsed: ParsedDocument,
    *,
    chunk_size: int = 800,
    overlap: int = 150,
) -> list[TextChunk]:
    """Slice a ParsedDocument into page-tagged chunks."""
    raw_pages = (parsed.metadata or {}).get("pages")
    if isinstance(raw_pages, list) and raw_pages:
        pages: list[tuple[int, str]] = [
            (int(p.get("page_number", idx)), str(p.get("text", "")))
            for idx, p in enumerate(raw_pages, start=1)
        ]
    else:
        pages = [(1, parsed.text or "")]
    return chunk_pages(pages, chunk_size=chunk_size, overlap=overlap)


def index_record_chunks(
    db: Session,
    *,
    record_id: uuid.UUID,
    document_id: uuid.UUID,
    pages: Sequence[tuple[int, str]],
    provider: str | None = None,
    model: str | None = None,
    chunk_size: int = 800,
    overlap: int = 150,
    commit: bool = True,
) -> int:
    """Chunk pages, embed them, and replace existing chunks for this record."""
    chunks = chunk_pages(pages, chunk_size=chunk_size, overlap=overlap)
    # Remove previous chunks for this record so re-indexing is idempotent.
    db.execute(delete(Chunk).where(Chunk.record_id == record_id))
    if not chunks:
        if commit:
            db.commit()
        else:
            db.flush()
        return 0

    batch = embed_documents(
        [c.text for c in chunks],
        provider=provider,
        model=model,
        dimensions=VECTOR_COLUMN_DIMENSIONS,
    )
    if batch.dimensions != VECTOR_COLUMN_DIMENSIONS:
        raise ValueError(
            f"chunks.embedding requires {VECTOR_COLUMN_DIMENSIONS} dimensions, "
            f"got {batch.dimensions} from {batch.model}"
        )

    rows = [
        Chunk(
            record_id=record_id,
            document_id=document_id,
            chunk_text=chunk.text,
            page_number=chunk.page_number,
            position=chunk.position,
            embedding=vec,
            embedding_model=batch.model,
        )
        for chunk, vec in zip(chunks, batch.vectors, strict=True)
    ]
    db.add_all(rows)
    if commit:
        db.commit()
    else:
        db.flush()
    return len(rows)


def index_parsed_document(
    db: Session,
    *,
    record_id: uuid.UUID,
    document_id: uuid.UUID,
    parsed: ParsedDocument,
    provider: str | None = None,
    model: str | None = None,
    chunk_size: int = 800,
    overlap: int = 150,
    commit: bool = True,
) -> int:
    """Convenience wrapper that extracts pages from ParsedDocument and indexes."""
    raw_pages = (parsed.metadata or {}).get("pages")
    if isinstance(raw_pages, list) and raw_pages:
        pages: list[tuple[int, str]] = [
            (int(p.get("page_number", idx)), str(p.get("text", "")))
            for idx, p in enumerate(raw_pages, start=1)
        ]
    else:
        pages = [(1, parsed.text or "")]
    return index_record_chunks(
        db,
        record_id=record_id,
        document_id=document_id,
        pages=pages,
        provider=provider,
        model=model,
        chunk_size=chunk_size,
        overlap=overlap,
        commit=commit,
    )


def search_vector(
    db: Session,
    query: str,
    *,
    company_id: uuid.UUID | None,
    allow_all_companies: bool = False,
    record_id: uuid.UUID | None = None,
    vendor: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    top_k: int = 5,
    provider: str | None = None,
    model: str | None = None,
) -> list[RetrievedChunk]:
    """Search pgvector chunks scoped strictly by company_id and embedding_model."""
    cleaned_query = (query or "").strip()
    if not cleaned_query or top_k <= 0:
        return []
    if company_id is None and not allow_all_companies:
        raise ValueError(
            "company_id is required unless allow_all_companies=True"
        )

    q_batch = embed_query(
        cleaned_query,
        provider=provider,
        model=model,
        dimensions=VECTOR_COLUMN_DIMENSIONS,
    )
    query_vec = q_batch.vectors[0]
    distance_expr = Chunk.embedding.cosine_distance(query_vec)

    stmt = (
        select(
            Chunk,
            Record.vendor,
            Record.invoice_number,
            Document.filename,
            distance_expr.label("distance"),
        )
        .join(Record, Chunk.record_id == Record.id)
        .join(Document, Chunk.document_id == Document.id)
        .where(Chunk.embedding_model == q_batch.model)
    )

    if company_id is not None:
        stmt = stmt.where(Record.company_id == company_id)
    if record_id is not None:
        stmt = stmt.where(Chunk.record_id == record_id)
    if vendor:
        stmt = stmt.where(Record.vendor.ilike(f"%{vendor.strip()}%"))
    if date_from is not None:
        stmt = stmt.where(Record.invoice_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(Record.invoice_date <= date_to)

    stmt = stmt.order_by(distance_expr.asc()).limit(top_k)
    rows = db.execute(stmt).all()

    results: list[RetrievedChunk] = []
    for chunk, rec_vendor, inv_num, filename, distance in rows:
        similarity = max(0.0, min(1.0, 1.0 - float(distance)))
        results.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                record_id=chunk.record_id,
                document_id=chunk.document_id,
                filename=filename,
                vendor=rec_vendor,
                invoice_number=inv_num,
                page_number=chunk.page_number,
                position=chunk.position,
                chunk_text=chunk.chunk_text,
                score=similarity,
                embedding_model=chunk.embedding_model,
            )
        )
    return results
