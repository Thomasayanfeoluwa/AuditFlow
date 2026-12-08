"""Read-only tools for the investigator agent.

Every tool returns a plain dict. None writes to the database, approves,
sends, or mutates state.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, Record
from app.storage import get_storage

logger = logging.getLogger("app.agent.tools")


def get_vendor_history(
    db: Session, record_id: uuid.UUID, vendor: str | None = None
) -> dict[str, Any]:
    if not vendor:
        return {"status": "error", "error": "vendor is required"}
    rows = db.scalars(
        select(Record)
        .where(Record.vendor == vendor)
        .where(Record.id != record_id)
        .order_by(Record.created_at.desc())
        .limit(10)
    ).all()
    return {
        "status": "ok",
        "vendor": vendor,
        "invoice_count": len(rows),
        "recent_totals": [str(r.total) for r in rows if r.total is not None],
    }


def find_possible_duplicates(
    db: Session,
    record_id: uuid.UUID,
    vendor: str | None = None,
    invoice_number: str | None = None,
) -> dict[str, Any]:
    if not (vendor or invoice_number):
        return {"status": "error", "error": "vendor or invoice_number required"}
    stmt = select(Record).where(Record.id != record_id)
    if vendor:
        stmt = stmt.where(Record.vendor == vendor)
    if invoice_number:
        stmt = stmt.where(Record.invoice_number == invoice_number)
    rows = db.scalars(stmt.limit(5)).all()
    return {
        "status": "ok",
        "match_count": len(rows),
        "matches": [
            {
                "record_id": str(r.id),
                "vendor": r.vendor,
                "invoice_number": r.invoice_number,
                "total": str(r.total) if r.total is not None else None,
            }
            for r in rows
        ],
    }


def re_read_region(
    db: Session,
    record_id: uuid.UUID,
    page_number: int = 1,
    question: str = "What is printed on this page?",
) -> dict[str, Any]:
    rec = db.get(Record, record_id)
    if rec is None:
        return {"status": "error", "error": "record not found"}
    doc = db.get(Document, rec.document_id)
    if doc is None:
        return {"status": "error", "error": "document not found"}

    storage = get_storage()
    path: Path = storage.path_for(doc.storage_path)
    if not path.exists():
        return {"status": "error", "error": "file missing on disk"}

    try:
        from app.graph.nodes.extract import extract_with_source
    except Exception as exc:
        return {"status": "error", "error": f"extract module unavailable: {exc}"}

    text = ""
    img_bytes: bytes | None = None
    mime = doc.mime_type or "image/jpeg"
    if doc.file_type == "text":
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            text = ""
    elif doc.file_type == "image":
        img_bytes = path.read_bytes()

    inv, source = extract_with_source(text, img_bytes, mime)
    if inv is None:
        return {"status": "error", "error": "vision model returned nothing"}
    return {
        "status": "ok",
        "page_number": page_number,
        "question": question,
        "extracted": inv.model_dump(mode="json"),
        "source": source,
    }


def ask_reviewer(
    db: Session, record_id: uuid.UUID, question: str
) -> dict[str, Any]:
    """Signal the investigator to pause the graph and wait for a human.

    The actual interrupt() happens in a dedicated graph node, not here —
    nodes that call interrupt() must have no side effects before the pause.
    """
    return {
        "status": "pause_needed",
        "question": question,
    }


def search_document(
    db: Session, record_id: uuid.UUID, query: str
) -> dict[str, Any]:
    from sqlalchemy import func

    from app.db.models import Chunk
    from app.retrieval.hybrid import search_hybrid

    chunk_count = (
        db.scalar(
            select(func.count(Chunk.id)).where(Chunk.record_id == record_id)
        )
        or 0
    )
    if chunk_count == 0:
        return {
            "status": "not_available",
            "reason": "no_chunks_indexed",
            "note": "No embedded chunks found for this document yet.",
            "query": query,
        }

    rec = db.get(Record, record_id)
    if rec is None:
        return {"status": "error", "error": "record not found"}

    res = search_hybrid(
        db,
        query,
        company_id=rec.company_id,
        allow_all_companies=(rec.company_id is None),
        record_id=record_id,
        top_k=5,
    )
    return {
        "status": "ok",
        "query": query,
        "match_count": len(res.chunks),
        "used_keyword_fallback": res.used_keyword_fallback,
        "matches": [
            {
                "page_number": c.page_number,
                "score": round(c.score, 4),
                "text": c.chunk_text[:400],
            }
            for c in res.chunks
        ],
    }


def check_xero_for_bill(
    db: Session, record_id: uuid.UUID, invoice_number: str | None = None
) -> dict[str, Any]:
    from app.connectors.xero import find_xero_bill

    rec = db.get(Record, record_id)
    if rec is None:
        return {"status": "error", "error": "record not found"}

    inv_num = (invoice_number or rec.invoice_number or "").strip()
    if not inv_num:
        return {
            "status": "not_available",
            "reason": "missing_invoice_number",
            "note": "No invoice number available to check in Xero.",
        }

    try:
        return find_xero_bill(
            db,
            rec.company_id,
            invoice_number=inv_num,
            vendor=rec.vendor,
        )
    except Exception as exc:
        logger.warning("check_xero_for_bill failed for %s: %s", record_id, exc)
        return {
            "status": "not_available",
            "reason": "xero_error",
            "note": str(exc),
            "invoice_number": inv_num,
        }


def check_quickbooks_for_bill(
    db: Session, record_id: uuid.UUID, invoice_number: str | None = None
) -> dict[str, Any]:
    from app.connectors.quickbooks import find_quickbooks_bill

    rec = db.get(Record, record_id)
    if rec is None:
        return {"status": "error", "error": "record not found"}

    inv_num = (invoice_number or rec.invoice_number or "").strip()
    if not inv_num:
        return {
            "status": "not_available",
            "reason": "missing_invoice_number",
            "note": "No invoice number available to check in QuickBooks.",
        }

    try:
        return find_quickbooks_bill(
            db,
            rec.company_id,
            invoice_number=inv_num,
            vendor=rec.vendor,
        )
    except Exception as exc:
        logger.warning("check_quickbooks_for_bill failed for %s: %s", record_id, exc)
        return {
            "status": "not_available",
            "reason": "quickbooks_error",
            "note": str(exc),
            "invoice_number": inv_num,
        }


TOOL_REGISTRY: dict[str, Callable[..., dict[str, Any]]] = {
    "get_vendor_history": get_vendor_history,
    "find_possible_duplicates": find_possible_duplicates,
    "re_read_region": re_read_region,
    "ask_reviewer": ask_reviewer,
    "search_document": search_document,
    "check_xero_for_bill": check_xero_for_bill,
    "check_quickbooks_for_bill": check_quickbooks_for_bill,
}
