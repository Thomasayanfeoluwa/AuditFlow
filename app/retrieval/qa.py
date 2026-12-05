"""Question-Answering router: exact DB queries vs. cited document retrieval.

Rules enforced:
1. Exact factual questions (totals, dates, tax, subtotal, counts, spend) go
   to PostgreSQL database queries scoped by company_id — NEVER embeddings.
2. Never add different currencies together in aggregate answers.
3. Text/clause questions use `search_hybrid` and gate on `retrieval_min_score`.
4. If no retrieved passage clears the score threshold (or the LLM sees no
   answer), return a clean refusal (`refused=True`).
5. Every document-backed answer cites `[filename p.N]` from retrieved chunks,
   and loads its prompt from `app/prompts/v1/qa.md`.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from google import genai
from google.genai import types
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Record
from app.retrieval.hybrid import search_hybrid
from app.retrieval.store import RetrievedChunk

logger = logging.getLogger("app.retrieval.qa")

_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "v1" / "qa.md"
_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")
PROMPT_VERSION = "v1"

REFUSAL_MESSAGE = (
    "I could not find relevant information in your documents to answer that."
)

_EXACT_INVOICE_PATTERN = re.compile(r"\b(INV[-_A-Z0-9]+)\b", re.IGNORECASE)
_EXACT_FIELD_KEYWORDS = (
    "total",
    "subtotal",
    "sub-total",
    "tax",
    "vat",
    "date",
    "issued",
    "currency",
    "vendor",
    "supplier",
    "status",
    "amount",
)
_AGGREGATE_KEYWORDS = (
    "how many invoices",
    "count of invoices",
    "number of invoices",
    "total spend",
    "total paid",
    "sum of invoices",
    "overall spend",
)


@dataclass(frozen=True)
class Citation:
    """Verified source pointer for a document-backed answer."""

    record_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    page_number: int
    snippet: str
    score: float


@dataclass(frozen=True)
class QAResult:
    """Structured answer returned by `answer_question`."""

    answer: str
    mode: str  # "db" | "retrieval" | "refusal"
    refused: bool
    citations: list[Citation] = field(default_factory=list)
    used_hybrid: bool = False
    used_reranker: bool = False
    used_keyword_fallback: bool = False
    prompt_version: str = PROMPT_VERSION


def _is_aggregate_question(q_lower: str) -> bool:
    return any(kw in q_lower for kw in _AGGREGATE_KEYWORDS)


def _extract_invoice_number(question: str) -> str | None:
    match = _EXACT_INVOICE_PATTERN.search(question or "")
    return match.group(1) if match else None


def _is_exact_field_question(question: str) -> tuple[bool, str | None]:
    """Return (is_exact, invoice_number) when asking for structured DB fields."""
    q_lower = (question or "").lower()
    inv_num = _extract_invoice_number(question)
    if _is_aggregate_question(q_lower):
        return True, inv_num
    if inv_num and any(kw in q_lower for kw in _EXACT_FIELD_KEYWORDS):
        return True, inv_num
    return False, inv_num


def _answer_from_database(
    db: Session,
    question: str,
    *,
    company_id: uuid.UUID | None,
    allow_all_companies: bool,
    record_id: uuid.UUID | None,
    vendor: str | None,
    inv_num: str | None,
) -> QAResult:
    q_lower = question.lower()

    if _is_aggregate_question(q_lower):
        stmt = select(
            Record.currency,
            func.count(Record.id),
            func.coalesce(func.sum(Record.total), Decimal("0.00")),
        )
        if company_id is not None:
            stmt = stmt.where(Record.company_id == company_id)
        elif not allow_all_companies:
            raise ValueError(
                "company_id is required unless allow_all_companies=True"
            )

        target_vendor = vendor
        if not target_vendor:
            v_stmt = select(Record.vendor).where(Record.vendor.is_not(None))
            if company_id is not None:
                v_stmt = v_stmt.where(Record.company_id == company_id)
            known_vendors = sorted(
                {v for v in db.scalars(v_stmt).all() if v},
                key=len,
                reverse=True,
            )
            for kv in known_vendors:
                if kv.lower() in q_lower:
                    target_vendor = kv
                    break

        if target_vendor:
            stmt = stmt.where(Record.vendor.ilike(f"%{target_vendor}%"))
        if record_id is not None:
            stmt = stmt.where(Record.id == record_id)

        stmt = stmt.group_by(Record.currency).order_by(Record.currency)
        groups = db.execute(stmt).all()
        if not groups:
            return QAResult(
                answer="No matching invoice records were found in the database.",
                mode="refusal",
                refused=True,
            )

        total_count = sum(int(cnt) for _, cnt, _ in groups)
        parts = [
            f"{cnt} invoice(s) in {curr or 'UNKNOWN'} totaling {float(amt):,.2f}"
            for curr, cnt, amt in groups
        ]
        scope_label = f" for {target_vendor}" if target_vendor else ""
        return QAResult(
            answer=(
                f"Database total{scope_label}: {total_count} record(s) — "
                + "; ".join(parts)
                + "."
            ),
            mode="db",
            refused=False,
        )

    # Single-invoice structured lookup
    stmt = select(Record)
    if company_id is not None:
        stmt = stmt.where(Record.company_id == company_id)
    elif not allow_all_companies:
        raise ValueError(
            "company_id is required unless allow_all_companies=True"
        )

    if record_id is not None:
        stmt = stmt.where(Record.id == record_id)
    elif inv_num:
        stmt = stmt.where(Record.invoice_number.ilike(inv_num))

    records = db.scalars(stmt.limit(5)).all()
    if not records:
        label = inv_num or (str(record_id) if record_id else "that query")
        return QAResult(
            answer=f"No invoice record found for {label}.",
            mode="refusal",
            refused=True,
        )

    lines: list[str] = []
    for rec in records:
        curr = rec.currency or ""
        date_str = rec.invoice_date.isoformat() if rec.invoice_date else "unknown"
        lines.append(
            f"Invoice {rec.invoice_number or rec.id} ({rec.vendor or 'Unknown vendor'}): "
            f"date={date_str}, subtotal={curr} {rec.subtotal}, "
            f"tax={curr} {rec.tax}, total={curr} {rec.total}, status={rec.status}."
        )
    return QAResult(
        answer=" ".join(lines),
        mode="db",
        refused=False,
    )


def _format_citations(chunks: list[RetrievedChunk]) -> list[Citation]:
    seen: set[tuple[uuid.UUID, int]] = set()
    citations: list[Citation] = []
    for ch in chunks:
        page = ch.page_number or 1
        key = (ch.document_id, page)
        if key in seen:
            continue
        seen.add(key)
        snippet = ch.chunk_text[:240].strip()
        citations.append(
            Citation(
                record_id=ch.record_id,
                document_id=ch.document_id,
                filename=ch.filename,
                page_number=page,
                snippet=snippet,
                score=ch.score,
            )
        )
    return citations


def _synthesize_from_chunks(question: str, chunks: list[RetrievedChunk]) -> str:
    """Use Gemini with app/prompts/v1/qa.md to answer strictly from chunks."""
    context_blocks = [
        f"Source [{ch.filename} p.{ch.page_number or 1}]:\n{ch.chunk_text}"
        for ch in chunks
    ]
    prompt = (
        f"{_PROMPT}\n\n"
        f"PASSAGES:\n" + "\n\n---\n\n".join(context_blocks) + "\n\n"
        f"QUESTION: {question}\n"
        f"ANSWER:"
    )

    if not settings.gemini_api_key:
        top = chunks[0]
        tag = f"[{top.filename} p.{top.page_number or 1}]"
        return f"From document {tag}: {top.chunk_text[:300]}"

    try:
        client = genai.Client(api_key=settings.gemini_api_key)
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=[prompt],
            config=types.GenerateContentConfig(temperature=0.0),
        )
        text = (resp.text or "").strip()
        if not text:
            return "NOT_FOUND"
        return text
    except Exception as exc:
        logger.warning("QA synthesis LLM failed (%s); returning quoted passage", exc)
        top = chunks[0]
        tag = f"[{top.filename} p.{top.page_number or 1}]"
        return f"From document {tag}: {top.chunk_text[:300]}"


def _ensure_valid_citation(answer: str, citations: list[Citation]) -> str:
    """Guarantee at least one valid [filename p.N] tag appears in the answer."""
    if not citations:
        return answer
    for cit in citations:
        expected_tag = f"[{cit.filename} p.{cit.page_number}]"
        if expected_tag in answer:
            return answer
    tags = " ".join(f"[{c.filename} p.{c.page_number}]" for c in citations[:2])
    return f"{answer} {tags}"


def answer_question(
    db: Session,
    question: str,
    *,
    company_id: uuid.UUID | None,
    allow_all_companies: bool = False,
    record_id: uuid.UUID | None = None,
    vendor: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    top_k: int = 5,
    min_score: float | None = None,
    use_hybrid: bool | None = None,
    provider: str | None = None,
    model: str | None = None,
    reranker_model: str | None = None,
) -> QAResult:
    """Answer a user question via database tools or cited document retrieval."""
    cleaned = (question or "").strip()
    if not cleaned:
        return QAResult(answer=REFUSAL_MESSAGE, mode="refusal", refused=True)

    is_exact, inv_num = _is_exact_field_question(cleaned)
    if is_exact:
        return _answer_from_database(
            db,
            cleaned,
            company_id=company_id,
            allow_all_companies=allow_all_companies,
            record_id=record_id,
            vendor=vendor,
            inv_num=inv_num,
        )

    search_res = search_hybrid(
        db,
        cleaned,
        company_id=company_id,
        allow_all_companies=allow_all_companies,
        record_id=record_id,
        vendor=vendor,
        date_from=date_from,
        date_to=date_to,
        top_k=top_k,
        use_hybrid=use_hybrid,
        provider=provider,
        model=model,
        reranker_model=reranker_model,
    )

    threshold = (
        settings.retrieval_min_score if min_score is None else min_score
    )
    passing_chunks = [c for c in search_res.chunks if c.score >= threshold]
    if not passing_chunks:
        return QAResult(
            answer=REFUSAL_MESSAGE,
            mode="refusal",
            refused=True,
            used_hybrid=search_res.used_hybrid,
            used_reranker=search_res.used_reranker,
            used_keyword_fallback=search_res.used_keyword_fallback,
        )

    raw_answer = _synthesize_from_chunks(cleaned, passing_chunks)
    if "NOT_FOUND" in raw_answer.upper():
        return QAResult(
            answer=REFUSAL_MESSAGE,
            mode="refusal",
            refused=True,
            used_hybrid=search_res.used_hybrid,
            used_reranker=search_res.used_reranker,
            used_keyword_fallback=search_res.used_keyword_fallback,
        )

    citations = _format_citations(passing_chunks)
    final_answer = _ensure_valid_citation(raw_answer, citations)
    return QAResult(
        answer=final_answer,
        mode="retrieval",
        refused=False,
        citations=citations,
        used_hybrid=search_res.used_hybrid,
        used_reranker=search_res.used_reranker,
        used_keyword_fallback=search_res.used_keyword_fallback,
    )
