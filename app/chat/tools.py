"""Chat assistant tools: workspace-scoped reads + propose-only actions."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Role, User
from app.chat.pending_actions import create_pending_action, format_action_card
from app.config import settings
from app.db.models import (
    AgentStep,
    Chunk,
    CompanyConnector,
    Document,
    LineItem,
    Record,
    Review,
)
from app.retrieval.hybrid import search_hybrid

logger = logging.getLogger("app.chat.tools")

READ_TOOL_NAMES = {
    "search_documents",
    "get_record",
    "list_records",
    "vendor_summary",
    "explain_flags",
    "get_metrics",
    "connector_status",
    "generate_chart",
    "export_pdf",
    "export_excel",
}

ACTION_TOOL_NAMES = {
    "approve_record",
    "reject_record",
    "modify_record",
    "start_processing",
    "push_to_xero",
}

# Provider-agnostic tool schemas (converted to Gemini / OpenAI tool specs in agent.py)
CHAT_TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "search_documents",
        "description": (
            "Search text passages inside uploaded invoices and contracts by meaning "
            "and keywords. Use for clauses, terms, notes, or late-fee questions. "
            "Always cite [filename p.N] from the returned matches."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query text."},
                "record_id": {
                    "type": "string",
                    "description": "Optional record UUID to restrict search.",
                },
                "vendor": {
                    "type": "string",
                    "description": "Optional vendor name filter.",
                },
                "top_k": {
                    "type": "integer",
                    "description": "Maximum chunks to return (1-10).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_record",
        "description": (
            "Fetch exact extracted fields, status, flags, and line items for one "
            "invoice record by record_id or invoice_number."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Record UUID."},
                "invoice_number": {
                    "type": "string",
                    "description": "Invoice number, e.g. INV-1003.",
                },
            },
        },
    },
    {
        "name": "list_records",
        "description": "List recent invoice records in this workspace, optionally filtered.",
        "parameters": {
            "type": "object",
            "properties": {
                "status_filter": {
                    "type": "string",
                    "description": (
                        "Optional status: pending, processing, needs_review, "
                        "needs_review_note, blocked, auto_approved, approved, rejected, failed."
                    ),
                },
                "vendor": {"type": "string", "description": "Optional vendor filter."},
                "limit": {"type": "integer", "description": "Max rows (default 15, max 50)."},
            },
        },
    },
    {
        "name": "vendor_summary",
        "description": (
            "Get exact invoice counts and total spend per vendor and currency from "
            "PostgreSQL. Never mixes different currencies."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "vendor": {
                    "type": "string",
                    "description": "Optional vendor name (partial match supported).",
                },
            },
        },
    },
    {
        "name": "explain_flags",
        "description": (
            "Explain why a record was flagged, including rule severity (hard/soft), "
            "Reader 2 quotes, and investigator notes."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Record UUID."},
                "invoice_number": {"type": "string", "description": "Invoice number."},
            },
        },
    },
    {
        "name": "get_metrics",
        "description": "Get workspace record counts by status and overall flag metrics.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "connector_status",
        "description": "Check which external connectors are enabled/configured.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "generate_chart",
        "description": "Generate an analytics chart (enabled in Phase 11).",
        "parameters": {
            "type": "object",
            "properties": {
                "chart_type": {"type": "string", "description": "Requested chart name."},
            },
        },
    },
    {
        "name": "export_pdf",
        "description": "Export a PDF evidence pack or report (enabled in Phase 11B).",
        "parameters": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Optional record UUID."},
            },
        },
    },
    {
        "name": "export_excel",
        "description": "Export filtered records to Excel (enabled in Phase 11B).",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "approve_record",
        "description": (
            "Propose approving an invoice awaiting review. Creates a confirmation card; "
            "never executes without the user clicking Confirm."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Record UUID."},
                "invoice_number": {"type": "string", "description": "Invoice number."},
                "reason": {
                    "type": "string",
                    "description": "Written reason (required when soft flags or R7 exist).",
                },
                "edits": {
                    "type": "object",
                    "description": "Optional field corrections before approving.",
                },
            },
        },
    },
    {
        "name": "reject_record",
        "description": (
            "Propose rejecting an invoice awaiting review. Creates a confirmation card; "
            "never executes without confirmation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Record UUID."},
                "invoice_number": {"type": "string", "description": "Invoice number."},
                "reason": {
                    "type": "string",
                    "description": (
                        "One of: wrong_company, suspected_fake, duplicate, "
                        "wrong_amount, other."
                    ),
                },
            },
        },
    },
    {
        "name": "modify_record",
        "description": (
            "Propose modifying fields or sending a check instruction on an invoice "
            "awaiting review. Creates a confirmation card; never executes directly."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Record UUID."},
                "invoice_number": {"type": "string", "description": "Invoice number."},
                "edits": {"type": "object", "description": "Field edits to apply."},
                "instruction": {
                    "type": "string",
                    "description": "Instruction for the investigator to check.",
                },
            },
        },
    },
    {
        "name": "start_processing",
        "description": (
            "Propose starting the extraction and validation pipeline on a pending "
            "attached file. Creates a confirmation card."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Pending record UUID."},
            },
            "required": ["record_id"],
        },
    },
    {
        "name": "push_to_xero",
        "description": (
            "Propose pushing an approved invoice as a DRAFT bill to Xero. "
            "Admin role required. Creates a confirmation card; never pushes directly."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Record UUID."},
                "invoice_number": {"type": "string", "description": "Invoice number."},
            },
        },
    },
]


def _company_uuid(user: User) -> uuid.UUID | None:
    return uuid.UUID(user.company_id) if user.company_id else None


def _apply_scope(stmt: Any, user: User) -> Any:
    comp = _company_uuid(user)
    if comp is not None:
        stmt = stmt.where(Record.company_id == comp)
    if user.role == Role.uploader:
        stmt = stmt.where(Document.uploaded_by == user.email)
    return stmt


def _resolve_record(
    db: Session,
    user: User,
    *,
    record_id: str | None = None,
    invoice_number: str | None = None,
) -> tuple[Record | None, Document | None, str | None]:
    if record_id:
        try:
            rec_uuid = uuid.UUID(str(record_id))
        except (ValueError, TypeError):
            return None, None, f"Invalid record_id '{record_id}'."
        stmt = (
            select(Record, Document)
            .join(Document, Record.document_id == Document.id)
            .where(Record.id == rec_uuid)
        )
        stmt = _apply_scope(stmt, user)
        row = db.execute(stmt).first()
        if row is None:
            return None, None, "Record not found or access denied."
        return row[0], row[1], None

    if invoice_number:
        stmt = (
            select(Record, Document)
            .join(Document, Record.document_id == Document.id)
            .where(Record.invoice_number.ilike(invoice_number.strip()))
        )
        stmt = _apply_scope(stmt, user)
        rows = db.execute(stmt.limit(5)).all()
        if not rows:
            return None, None, f"No record found with invoice_number '{invoice_number}'."
        if len(rows) > 1:
            ids = ", ".join(str(r[0].id)[:8] for r in rows)
            return (
                None,
                None,
                f"Multiple records match '{invoice_number}' ({ids}). Please specify record_id.",
            )
        return rows[0][0], rows[0][1], None

    return None, None, "Provide either record_id or invoice_number."


_FILENAME_IN_QUERY_RE = re.compile(
    r"\b([\w.\-]+\.(?:pdf|png|jpg|jpeg|webp|docx|xlsx|csv|txt))\b",
    re.IGNORECASE,
)


def _tool_search_documents(
    db: Session,
    user: User,
    *,
    query: str,
    record_id: str | None = None,
    vendor: str | None = None,
    top_k: int = 5,
    **_: Any,
) -> dict[str, Any]:
    cleaned = (query or "").strip()
    if not cleaned:
        return {"status": "error", "error": "query cannot be empty"}

    rec_uuid: uuid.UUID | None = None
    if record_id:
        rec, _, err = _resolve_record(db, user, record_id=record_id)
        if err or rec is None:
            return {"status": "not_found", "error": err or "Record not found"}
        rec_uuid = rec.id

    comp = _company_uuid(user)
    safe_top_k = max(1, min(int(top_k or 5), 10))

    # Explicit filename match (e.g. "Summarize malicious_trap.pdf")
    named_files = _FILENAME_IN_QUERY_RE.findall(cleaned)
    if named_files and rec_uuid is None:
        doc_stmt = (
            select(Record, Document)
            .join(Document, Record.document_id == Document.id)
            .where(Document.filename.ilike(named_files[0]))
        )
        doc_stmt = _apply_scope(doc_stmt, user)
        matched_doc = db.execute(doc_stmt).first()
        if matched_doc is not None:
            matched_rec, matched_file = matched_doc
            chunk_rows = db.scalars(
                select(Chunk)
                .where(Chunk.record_id == matched_rec.id)
                .order_by(Chunk.page_number.asc(), Chunk.position.asc())
                .limit(safe_top_k)
            ).all()
            if chunk_rows:
                matches = []
                citations = []
                seen_pages: set[int] = set()
                for ch in chunk_rows:
                    page = ch.page_number or 1
                    matches.append(
                        {
                            "citation_tag": f"[{matched_file.filename} p.{page}]",
                            "record_id": str(matched_rec.id),
                            "filename": matched_file.filename,
                            "page_number": page,
                            "score": 1.0,
                            "text": ch.chunk_text[:800],
                        }
                    )
                    if page not in seen_pages:
                        seen_pages.add(page)
                        citations.append(
                            {
                                "label": f"{matched_file.filename} p.{page}",
                                "recordId": str(matched_rec.id),
                                "documentId": str(matched_file.id),
                                "filename": matched_file.filename,
                                "page_number": page,
                            }
                        )
                return {
                    "status": "ok",
                    "matches": matches,
                    "citations": citations,
                    "used_keyword_fallback": False,
                }

    res = search_hybrid(
        db,
        cleaned,
        company_id=comp,
        allow_all_companies=(comp is None),
        record_id=rec_uuid,
        vendor=vendor,
        top_k=safe_top_k,
    )

    chunks = res.chunks
    if user.role == Role.uploader and chunks:
        doc_ids = {c.document_id for c in chunks}
        allowed_ids = set(
            db.scalars(
                select(Document.id).where(
                    Document.id.in_(doc_ids),
                    Document.uploaded_by == user.email,
                )
            ).all()
        )
        chunks = [c for c in chunks if c.document_id in allowed_ids]

    threshold = settings.retrieval_min_score
    passing = [c for c in chunks if c.score >= threshold]
    if not passing:
        return {
            "status": "not_found",
            "matches": [],
            "citations": [],
            "message": "No passages met the relevance threshold.",
        }

    matches = []
    citations = []
    seen: set[tuple[uuid.UUID, int]] = set()
    for ch in passing:
        page = ch.page_number or 1
        tag = f"[{ch.filename} p.{page}]"
        matches.append(
            {
                "citation_tag": tag,
                "record_id": str(ch.record_id),
                "filename": ch.filename,
                "page_number": page,
                "score": round(ch.score, 4),
                "text": ch.chunk_text[:800],
            }
        )
        key = (ch.document_id, page)
        if key not in seen:
            seen.add(key)
            citations.append(
                {
                    "label": f"{ch.filename} p.{page}",
                    "recordId": str(ch.record_id),
                    "documentId": str(ch.document_id),
                    "filename": ch.filename,
                    "page_number": page,
                }
            )

    return {
        "status": "ok",
        "matches": matches,
        "citations": citations,
        "used_keyword_fallback": res.used_keyword_fallback,
    }


def _tool_get_record(
    db: Session,
    user: User,
    *,
    record_id: str | None = None,
    invoice_number: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    rec, doc, err = _resolve_record(
        db, user, record_id=record_id, invoice_number=invoice_number
    )
    if err or rec is None:
        return {"status": "not_found", "error": err or "Record not found"}

    items = db.scalars(
        select(LineItem)
        .where(LineItem.record_id == rec.id)
        .order_by(LineItem.position.asc())
    ).all()
    return {
        "status": "ok",
        "record": {
            "record_id": str(rec.id),
            "filename": doc.filename if doc else "unknown",
            "vendor": rec.vendor,
            "invoice_number": rec.invoice_number,
            "invoice_date": rec.invoice_date.isoformat() if rec.invoice_date else None,
            "currency": rec.currency,
            "subtotal": str(rec.subtotal) if rec.subtotal is not None else None,
            "tax": str(rec.tax) if rec.tax is not None else None,
            "total": str(rec.total) if rec.total is not None else None,
            "status": rec.status,
            "version": rec.version,
            "flags": rec.flags or [],
            "line_items": [
                {
                    "description": li.description,
                    "quantity": str(li.quantity) if li.quantity is not None else None,
                    "unit_price": str(li.unit_price) if li.unit_price is not None else None,
                    "amount": str(li.amount) if li.amount is not None else None,
                }
                for li in items
            ],
        },
    }


def _tool_list_records(
    db: Session,
    user: User,
    *,
    status_filter: str | None = None,
    vendor: str | None = None,
    limit: int = 15,
    **_: Any,
) -> dict[str, Any]:
    safe_limit = max(1, min(int(limit or 15), 50))
    stmt = select(Record, Document).join(Document, Record.document_id == Document.id)
    stmt = _apply_scope(stmt, user)
    if status_filter:
        stmt = stmt.where(Record.status == status_filter.strip())
    if vendor:
        stmt = stmt.where(Record.vendor.ilike(f"%{vendor.strip()}%"))

    rows = db.execute(
        stmt.order_by(Record.created_at.desc()).limit(safe_limit)
    ).all()
    return {
        "status": "ok",
        "count": len(rows),
        "records": [
            {
                "record_id": str(rec.id),
                "filename": doc.filename,
                "vendor": rec.vendor,
                "invoice_number": rec.invoice_number,
                "invoice_date": rec.invoice_date.isoformat() if rec.invoice_date else None,
                "currency": rec.currency,
                "total": str(rec.total) if rec.total is not None else None,
                "status": rec.status,
                "flag_count": len(rec.flags or []),
            }
            for rec, doc in rows
        ],
    }


def _tool_vendor_summary(
    db: Session,
    user: User,
    *,
    vendor: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    stmt = (
        select(
            Record.vendor,
            Record.currency,
            func.count(Record.id),
            func.coalesce(func.sum(Record.total), Decimal("0.00")),
        )
        .join(Document, Record.document_id == Document.id)
        .group_by(Record.vendor, Record.currency)
        .order_by(Record.vendor.asc(), Record.currency.asc())
    )
    stmt = _apply_scope(stmt, user)
    if vendor:
        stmt = stmt.where(Record.vendor.ilike(f"%{vendor.strip()}%"))

    rows = db.execute(stmt).all()
    if not rows:
        return {"status": "not_found", "summaries": [], "message": "No matching vendor records."}

    return {
        "status": "ok",
        "note": "Totals are strictly separated per currency.",
        "summaries": [
            {
                "vendor": v or "Unknown",
                "currency": curr or "UNKNOWN",
                "invoice_count": int(cnt),
                "total_amount": f"{Decimal(amt):.2f}",
            }
            for v, curr, cnt, amt in rows
        ],
    }


def _tool_explain_flags(
    db: Session,
    user: User,
    *,
    record_id: str | None = None,
    invoice_number: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    rec, doc, err = _resolve_record(
        db, user, record_id=record_id, invoice_number=invoice_number
    )
    if err or rec is None:
        return {"status": "not_found", "error": err or "Record not found"}

    review = db.scalar(select(Review).where(Review.record_id == rec.id))
    steps = db.scalars(
        select(AgentStep)
        .where(AgentStep.record_id == rec.id)
        .order_by(AgentStep.step_number.asc())
    ).all()
    return {
        "status": "ok",
        "record_id": str(rec.id),
        "invoice_number": rec.invoice_number,
        "filename": doc.filename if doc else None,
        "record_status": rec.status,
        "flags": rec.flags or [],
        "reader2_fields": review.fields if review else None,
        "investigator_steps": [
            {
                "step": s.step_number,
                "tool": s.tool_name,
                "result_summary": s.result_summary,
            }
            for s in steps
        ],
    }


def _tool_get_metrics(db: Session, user: User, **_: Any) -> dict[str, Any]:
    if user.role == Role.uploader:
        return {
            "status": "forbidden",
            "error": "Workspace metrics require Reviewer or Admin role.",
        }
    comp = _company_uuid(user)
    stmt = select(Record.status, func.count(Record.id)).group_by(Record.status)
    if comp is not None:
        stmt = stmt.where(Record.company_id == comp)
    by_status = {str(s): int(c) for s, c in db.execute(stmt).all()}
    total = sum(by_status.values())

    rec_stmt = select(Record)
    if comp is not None:
        rec_stmt = rec_stmt.where(Record.company_id == comp)
    flagged_count = sum(1 for r in db.scalars(rec_stmt).all() if r.flags)

    return {
        "status": "ok",
        "total_records": total,
        "by_status": by_status,
        "flagged_records": flagged_count,
    }


def _tool_connector_status(db: Session, user: User, **_: Any) -> dict[str, Any]:
    if user.role == Role.uploader:
        return {
            "status": "forbidden",
            "error": "Connector status requires Reviewer or Admin role.",
        }
    comp = _company_uuid(user)
    if comp is None:
        return {"status": "ok", "connectors": []}
    rows = db.scalars(
        select(CompanyConnector).where(CompanyConnector.company_id == comp)
    ).all()
    by_type = {r.connector_type: r for r in rows}
    return {
        "status": "ok",
        "connectors": [
            {
                "connector_type": ctype,
                "enabled": bool(by_type[ctype].enabled) if ctype in by_type else False,
                "configured": bool(by_type[ctype].config) if ctype in by_type else False,
            }
            for ctype in ("slack", "sheets", "excel", "word", "xero")
        ],
    }


def _tool_not_available(feature_name: str, phase: str) -> dict[str, Any]:
    return {
        "status": "not_available",
        "message": f"{feature_name} is scheduled for {phase} and is not enabled yet.",
    }


def _propose_decision_action(
    db: Session,
    user: User,
    *,
    thread_id: uuid.UUID | None,
    action_type: str,
    record_id: str | None = None,
    invoice_number: str | None = None,
    reason: str | None = None,
    edits: dict[str, Any] | None = None,
    instruction: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    rec, _, err = _resolve_record(
        db, user, record_id=record_id, invoice_number=invoice_number
    )
    if err or rec is None:
        return {"status": "not_found", "error": err or "Record not found"}

    args: dict[str, Any] = {
        "record_id": str(rec.id),
        "invoice_number": rec.invoice_number,
        "record_version": rec.version,
    }
    if reason is not None:
        args["reason"] = reason
    if edits is not None:
        args["edits"] = edits
    if instruction is not None:
        args["instruction"] = instruction

    try:
        pending = create_pending_action(
            db,
            user=user,
            thread_id=thread_id,
            action_type=action_type,
            arguments=args,
        )
    except HTTPException as exc:
        if exc.status_code == 403:
            return {"status": "forbidden", "error": str(exc.detail)}
        return {"status": "error", "error": str(exc.detail)}

    return {
        "status": "pending_confirmation",
        "message": (
            "Confirmation card created. Do NOT say this action is complete; "
            "tell the user to click Confirm on the card."
        ),
        "pending_action": format_action_card(pending),
    }


def _tool_start_processing(
    db: Session,
    user: User,
    *,
    thread_id: uuid.UUID | None,
    record_id: str,
    **_: Any,
) -> dict[str, Any]:
    try:
        pending = create_pending_action(
            db,
            user=user,
            thread_id=thread_id,
            action_type="start_processing",
            arguments={"record_id": str(record_id)},
        )
    except HTTPException as exc:
        if exc.status_code == 403:
            return {"status": "forbidden", "error": str(exc.detail)}
        return {"status": "error", "error": str(exc.detail)}

    return {
        "status": "pending_confirmation",
        "message": (
            "Confirmation card created to process the uploaded file. "
            "Wait for the user to click Confirm."
        ),
        "pending_action": format_action_card(pending),
    }


def _tool_push_to_xero(
    db: Session,
    user: User,
    *,
    thread_id: uuid.UUID | None,
    record_id: str | None = None,
    invoice_number: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    rec, _, err = _resolve_record(
        db, user, record_id=record_id, invoice_number=invoice_number
    )
    if err or rec is None:
        return {"status": "not_found", "error": err or "Record not found"}

    if rec.status not in ("approved", "auto_approved"):
        return {
            "status": "error",
            "error": (
                f"Only approved invoices can be pushed to Xero "
                f"(current status: {rec.status})."
            ),
        }

    args: dict[str, Any] = {
        "record_id": str(rec.id),
        "invoice_number": rec.invoice_number,
        "vendor": rec.vendor,
        "currency": rec.currency,
        "total": str(rec.total) if rec.total is not None else None,
    }
    try:
        pending = create_pending_action(
            db,
            user=user,
            thread_id=thread_id,
            action_type="push_to_xero",
            arguments=args,
        )
    except HTTPException as exc:
        if exc.status_code == 403:
            return {"status": "forbidden", "error": str(exc.detail)}
        return {"status": "error", "error": str(exc.detail)}

    return {
        "status": "pending_confirmation",
        "message": (
            "Confirmation card created to push a DRAFT bill to Xero. "
            "Do NOT say it has been pushed; tell the user to click Confirm."
        ),
        "pending_action": format_action_card(pending),
    }


_TOOL_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "search_documents": lambda db, user, tid, **kw: _tool_search_documents(db, user, **kw),
    "get_record": lambda db, user, tid, **kw: _tool_get_record(db, user, **kw),
    "list_records": lambda db, user, tid, **kw: _tool_list_records(db, user, **kw),
    "vendor_summary": lambda db, user, tid, **kw: _tool_vendor_summary(db, user, **kw),
    "explain_flags": lambda db, user, tid, **kw: _tool_explain_flags(db, user, **kw),
    "get_metrics": lambda db, user, tid, **kw: _tool_get_metrics(db, user, **kw),
    "connector_status": lambda db, user, tid, **kw: _tool_connector_status(db, user, **kw),
    "generate_chart": lambda db, user, tid, **kw: _tool_not_available("Chart generation", "Phase 11"),
    "export_pdf": lambda db, user, tid, **kw: _tool_not_available("PDF export", "Phase 11B"),
    "export_excel": lambda db, user, tid, **kw: _tool_not_available("Excel export", "Phase 11B"),
    "approve_record": lambda db, user, tid, **kw: _propose_decision_action(
        db, user, thread_id=tid, action_type="approve_record", **kw
    ),
    "reject_record": lambda db, user, tid, **kw: _propose_decision_action(
        db, user, thread_id=tid, action_type="reject_record", **kw
    ),
    "modify_record": lambda db, user, tid, **kw: _propose_decision_action(
        db, user, thread_id=tid, action_type="modify_record", **kw
    ),
    "start_processing": lambda db, user, tid, **kw: _tool_start_processing(
        db, user, thread_id=tid, **kw
    ),
    "push_to_xero": lambda db, user, tid, **kw: _tool_push_to_xero(
        db, user, thread_id=tid, **kw
    ),
}


def execute_chat_tool(
    db: Session,
    *,
    user: User,
    thread_id: uuid.UUID | None,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dispatch one chat tool safely, enforcing workspace and role boundaries."""
    handler = _TOOL_HANDLERS.get(tool_name)
    if handler is None:
        return {"status": "error", "error": f"Unknown tool: {tool_name}"}
    clean_args = arguments if isinstance(arguments, dict) else {}
    try:
        return handler(db, user, thread_id, **clean_args)
    except Exception as exc:
        logger.warning("Chat tool %s failed: %s", tool_name, exc)
        return {"status": "error", "error": str(exc)}
