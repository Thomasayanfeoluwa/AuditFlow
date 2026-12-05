"""Hybrid search (pgvector + PostgreSQL keyword FTS) and optional NVIDIA reranker.

Combines:
1. Vector similarity search (`app.retrieval.store.search_vector`).
2. PostgreSQL full-text keyword search (`to_tsvector` / `to_tsquery` + `ts_rank_cd`),
   strictly scoped by `company_id`.
3. Reciprocal Rank Fusion (RRF) to merge both ranked lists.
4. Optional NVIDIA NIM reranker (`nvidia/nemotron-3.5-rerank-1b` or `8b`).

If the embedding provider fails (`EmbeddingError`), automatically falls back
to keyword-only search and sets `used_keyword_fallback=True`.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import date

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Chunk, Document, Record
from app.retrieval.embed import EmbeddingError
from app.retrieval.store import RetrievedChunk, search_vector

logger = logging.getLogger("app.retrieval.hybrid")

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "does",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "mention",
        "of",
        "on",
        "or",
        "say",
        "says",
        "that",
        "the",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
    }
)


@dataclass(frozen=True)
class HybridSearchResult:
    """Returned by `search_hybrid` with chunks and provenance flags."""

    chunks: list[RetrievedChunk]
    used_hybrid: bool
    used_reranker: bool
    used_keyword_fallback: bool
    latency_ms: float


def _build_or_tsquery(query: str) -> tuple[str, list[str]]:
    """Extract safe alphanumeric tokens and build an OR tsquery string."""
    all_tokens = re.findall(r"[A-Za-z0-9]+", (query or "").lower())
    filtered = [t for t in all_tokens if t not in _STOPWORDS]
    tokens = filtered or all_tokens
    seen: list[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.append(tok)
    return " | ".join(seen), seen


def search_keyword(
    db: Session,
    query: str,
    *,
    company_id: uuid.UUID | None,
    allow_all_companies: bool = False,
    record_id: uuid.UUID | None = None,
    vendor: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    top_k: int = 10,
    model: str | None = None,
) -> list[RetrievedChunk]:
    """PostgreSQL full-text keyword search scoped by company_id."""
    if company_id is None and not allow_all_companies:
        raise ValueError(
            "company_id is required unless allow_all_companies=True"
        )
    if top_k <= 0:
        return []

    tsquery_str, tokens = _build_or_tsquery(query)
    if not tsquery_str:
        return []

    target_model = model or settings.embedding_model
    ts_vector = func.to_tsvector("english", Chunk.chunk_text)
    ts_query = func.to_tsquery("english", tsquery_str)
    rank_expr = func.ts_rank_cd(ts_vector, ts_query)

    stmt = (
        select(
            Chunk,
            Record.vendor,
            Record.invoice_number,
            Document.filename,
            rank_expr.label("kw_rank"),
        )
        .join(Record, Chunk.record_id == Record.id)
        .join(Document, Chunk.document_id == Document.id)
        .where(ts_vector.op("@@")(ts_query))
        .where(Chunk.embedding_model == target_model)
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

    stmt = stmt.order_by(rank_expr.desc()).limit(top_k)
    rows = db.execute(stmt).all()

    results: list[RetrievedChunk] = []
    for chunk, rec_vendor, inv_num, filename, kw_rank in rows:
        # Token coverage ratio in [0, 1] gives a conservative fallback score.
        chunk_lower = chunk.chunk_text.lower()
        matched = sum(1 for tok in tokens if tok in chunk_lower)
        coverage = matched / max(1, len(tokens))
        blended = min(1.0, 0.5 * coverage + 0.5 * min(1.0, float(kw_rank or 0.0)))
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
                score=blended,
                embedding_model=chunk.embedding_model,
            )
        )
    return results


def reciprocal_rank_fusion(
    vector_hits: list[RetrievedChunk],
    keyword_hits: list[RetrievedChunk],
    *,
    k: int = 60,
    top_k: int = 5,
) -> list[RetrievedChunk]:
    """Merge vector and keyword rankings via Reciprocal Rank Fusion (RRF).

    Ordering follows RRF (`1 / (k + rank)`), while preserving each chunk's
    calibrated vector similarity score (when present) so refusal thresholds
    remain consistent.
    """
    rrf_scores: dict[uuid.UUID, float] = {}
    by_id: dict[uuid.UUID, RetrievedChunk] = {}

    for rank, item in enumerate(vector_hits, start=1):
        rrf_scores[item.chunk_id] = rrf_scores.get(item.chunk_id, 0.0) + 1.0 / (
            k + rank
        )
        by_id[item.chunk_id] = item

    for rank, item in enumerate(keyword_hits, start=1):
        rrf_scores[item.chunk_id] = rrf_scores.get(item.chunk_id, 0.0) + 1.0 / (
            k + rank
        )
        if item.chunk_id not in by_id:
            by_id[item.chunk_id] = item

    ordered_ids = sorted(
        rrf_scores.keys(),
        key=lambda cid: (rrf_scores[cid], by_id[cid].score),
        reverse=True,
    )
    return [by_id[cid] for cid in ordered_ids[:top_k]]


def rerank_chunks(
    query: str,
    chunks: list[RetrievedChunk],
    *,
    model: str | None = None,
    top_k: int | None = None,
) -> tuple[list[RetrievedChunk], bool]:
    """Optionally re-order chunks using NVIDIA NIM reranking API.

    Returns (reordered_chunks, used_reranker). Never raises on network error;
    falls back cleanly to original order if the reranker is unavailable.
    """
    chosen_model = (model if model is not None else settings.reranker_model).strip()
    if not chosen_model or not chunks:
        return chunks[:top_k] if top_k else chunks, False
    if not settings.nvidia_nim_api_key:
        logger.warning("RERANKER_MODEL set but NVIDIA_NIM_API_KEY missing; skipping")
        return chunks[:top_k] if top_k else chunks, False

    url = f"https://ai.api.nvidia.com/v1/retrieval/{chosen_model}/reranking"
    headers = {
        "Authorization": f"Bearer {settings.nvidia_nim_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": chosen_model,
        "query": {"text": query},
        "passages": [{"text": c.chunk_text} for c in chunks],
    }

    try:
        resp = httpx.post(url, headers=headers, json=payload, timeout=20.0)
        if resp.status_code != 200:
            logger.warning(
                "NVIDIA reranker returned HTTP %s; keeping original order",
                resp.status_code,
            )
            return chunks[:top_k] if top_k else chunks, False
        rankings = resp.json().get("rankings", [])
        if not rankings:
            return chunks[:top_k] if top_k else chunks, False
        sorted_rankings = sorted(
            rankings, key=lambda r: float(r.get("logit", 0.0)), reverse=True
        )
        seen_idx: set[int] = set()
        reordered: list[RetrievedChunk] = []
        for entry in sorted_rankings:
            idx = int(entry["index"])
            if 0 <= idx < len(chunks) and idx not in seen_idx:
                reordered.append(chunks[idx])
                seen_idx.add(idx)
        for idx, chunk in enumerate(chunks):
            if idx not in seen_idx:
                reordered.append(chunk)
        return (reordered[:top_k] if top_k else reordered), True
    except Exception as exc:
        logger.warning("NVIDIA reranker call failed (%s); keeping original order", exc)
        return chunks[:top_k] if top_k else chunks, False


def search_hybrid(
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
    use_hybrid: bool | None = None,
    provider: str | None = None,
    model: str | None = None,
    reranker_model: str | None = None,
) -> HybridSearchResult:
    """Run vector search + optional keyword RRF fusion + optional reranking."""
    start = time.perf_counter()
    hybrid_enabled = settings.hybrid_search if use_hybrid is None else use_hybrid
    candidate_k = max(top_k * 3, 15)

    vector_hits: list[RetrievedChunk] = []
    used_keyword_fallback = False
    try:
        vector_hits = search_vector(
            db,
            query,
            company_id=company_id,
            allow_all_companies=allow_all_companies,
            record_id=record_id,
            vendor=vendor,
            date_from=date_from,
            date_to=date_to,
            top_k=candidate_k if hybrid_enabled else top_k,
            provider=provider,
            model=model,
        )
    except EmbeddingError as exc:
        logger.warning("Vector search failed (%s); falling back to keyword search", exc)
        used_keyword_fallback = True

    keyword_hits: list[RetrievedChunk] = []
    if hybrid_enabled or used_keyword_fallback:
        keyword_hits = search_keyword(
            db,
            query,
            company_id=company_id,
            allow_all_companies=allow_all_companies,
            record_id=record_id,
            vendor=vendor,
            date_from=date_from,
            date_to=date_to,
            top_k=candidate_k,
            model=model,
        )

    if used_keyword_fallback:
        merged = keyword_hits[:candidate_k]
    elif hybrid_enabled:
        merged = reciprocal_rank_fusion(
            vector_hits, keyword_hits, top_k=candidate_k
        )
    else:
        merged = vector_hits[:candidate_k]

    reranked, used_reranker = rerank_chunks(
        query, merged, model=reranker_model, top_k=top_k
    )
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return HybridSearchResult(
        chunks=reranked[:top_k],
        used_hybrid=hybrid_enabled and not used_keyword_fallback,
        used_reranker=used_reranker,
        used_keyword_fallback=used_keyword_fallback,
        latency_ms=elapsed_ms,
    )
