"""Chat assistant tools: workspace-scoped reads + propose-only actions."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.charts import generate_all_eligible_charts
from app.auth import Role, User
from app.chat.pending_actions import create_pending_action, format_action_card
from app.config import settings
from app.connectors.crypto import decrypt_config
from app.connectors.dropbox import list_dropbox_files
from app.connectors.excel import resolve_excel_path
from app.connectors.provider_common import create_provider_client
from app.connectors.quickbooks import find_quickbooks_bill
from app.connectors.sheets import (
    GOOGLE_SHEETS_API_BASE,
    _ensure_valid_sheets_token,
    resolve_sheets_config,
)
from app.connectors.xero import find_xero_bill
from app.db.models import (
    AgentStep,
    AuditEvent,
    Chunk,
    CompanyConnector,
    Document,
    Export,
    LineItem,
    Record,
    Review,
)
from app.exports.excel import build_records_excel_bytes
from app.exports.pdf import build_record_pdf_bytes, build_report_pdf_bytes
from app.exports.router import _query_filtered_records, _sign_export_token
from app.retrieval.hybrid import search_hybrid
from app.storage import get_storage

logger = logging.getLogger("app.chat.tools")

READ_TOOL_NAMES = {
    "search_documents",
    "get_record",
    "list_records",
    "vendor_summary",
    "explain_flags",
    "get_metrics",
    "connector_status",
    "lookup_accounting_bill",
    "list_connector_sources",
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
    "push_to_quickbooks",
    "push_to_connector",
    "sync_connector_inbox",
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
        "description": (
            "Generate visual analytics charts for approved invoices. Reviewer or Admin "
            "role required. Supported chart types: spend_by_vendor, spend_over_time, "
            "subtotal_vs_tax, total_distribution, totals_per_vendor, vendor_by_month, "
            "tax_vs_subtotal, status_mix, flags_by_rule, corrections_by_field, "
            "reader_disagreement, time_to_approval, stage_latency, or 'all'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "chart_type": {
                    "type": "string",
                    "description": (
                        "Requested chart name, or 'all' to generate all eligible charts "
                        "(default 'all')."
                    ),
                },
                "currency": {
                    "type": "string",
                    "description": "Optional currency filter (e.g. USD, NGN, EUR).",
                },
            },
        },
    },
    {
        "name": "export_pdf",
        "description": (
            "Generate a downloadable PDF Evidence Pack for one invoice (by record_id "
            "or invoice_number), or an Executive Report PDF when no record is specified. "
            "Reviewer or Admin role required."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "record_id": {"type": "string", "description": "Optional record UUID."},
                "invoice_number": {
                    "type": "string",
                    "description": "Optional invoice number, e.g. INV-1003.",
                },
                "status_filter": {
                    "type": "string",
                    "description": "Optional status filter for executive report.",
                },
            },
        },
    },
    {
        "name": "export_excel",
        "description": (
            "Export filtered invoice records to a multi-sheet formula-safe Excel "
            "workbook (Records, Flags, Decisions, Summary). Reviewer or Admin required."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "status_filter": {
                    "type": "string",
                    "description": "Optional status filter, e.g. approved.",
                },
                "vendor": {"type": "string", "description": "Optional vendor filter."},
                "currency": {
                    "type": "string",
                    "description": "Optional 3-letter currency filter.",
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
    {
        "name": "lookup_accounting_bill",
        "description": (
            "Read-only lookup checking connected Xero and/or QuickBooks Online "
            "to see if an invoice/bill already exists."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "invoice_number": {
                    "type": "string",
                    "description": "Supplier invoice number to search.",
                },
                "vendor": {
                    "type": "string",
                    "description": "Optional supplier/vendor name.",
                },
                "provider": {
                    "type": "string",
                    "description": "One of: all, xero, quickbooks (default all).",
                },
            },
            "required": ["invoice_number"],
        },
    },
    {
        "name": "list_connector_sources",
        "description": (
            "Read live status and supported source previews from connected Composio "
            "apps (Dropbox, Slack, Google Sheets) and local Excel."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "provider": {
                    "type": "string",
                    "description": (
                        "Optional: all, dropbox, slack, sheets, or excel (default all)."
                    ),
                },
                "max_items": {
                    "type": "integer",
                    "description": "Max items per source (default 10).",
                },
            },
        },
    },
    {
        "name": "push_to_quickbooks",
        "description": (
            "Propose pushing an approved invoice as a bill to QuickBooks Online. "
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
    {
        "name": "push_to_connector",
        "description": (
            "Propose pushing an approved invoice to a connected destination: "
            "Xero, QuickBooks, Notion, Airtable, Zoho Books, or FreshBooks. "
            "Admin role required. Creates a confirmation card; never pushes directly."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "provider": {
                    "type": "string",
                    "description": (
                        "One of: xero, quickbooks, notion, airtable, zoho_books, freshbooks."
                    ),
                },
                "record_id": {"type": "string", "description": "Record UUID."},
                "invoice_number": {"type": "string", "description": "Invoice number."},
            },
            "required": ["provider"],
        },
    },
    {
        "name": "sync_connector_inbox",
        "description": (
            "Propose pulling new invoice files from a connected Composio email or "
            "storage source into Ledgewise. Creates a confirmation card; never syncs directly."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "provider": {
                    "type": "string",
                    "description": (
                        "Composio source to sync: gmail, outlook, onedrive, "
                        "google_drive, box, dropbox, or zoho_mail."
                    ),
                },
            },
            "required": ["provider"],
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
    all_types = (
        "slack",
        "sheets",
        "excel",
        "word",
        "xero",
        "quickbooks",
        "dropbox",
        "gmail",
        "outlook",
        "onedrive",
        "google_drive",
        "box",
        "zoho_mail",
        "notion",
        "zoho_books",
        "freshbooks",
        "teams",
        "airtable",
    )
    out = []
    for ctype in all_types:
        row = by_type.get(ctype)
        cfg = decrypt_config(row.config) if row else {}
        meta = {
            k: cfg[k]
            for k in (
                "team_name",
                "channel",
                "spreadsheet_url",
                "auth_method",
                "tenant_name",
                "realm_id",
                "account_email",
                "channel",
                "team_name",
                "organization_name",
                "parent_page_title",
                "base_name",
                "table_name",
                "folder_name",
                "account_name",
            )
            if cfg.get(k)
        }
        out.append(
            {
                "connector_type": ctype,
                "enabled": bool(row.enabled) if row else False,
                "configured": bool(row and row.config),
                "details": meta,
            }
        )
    return {"status": "ok", "connectors": out}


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

def _tool_lookup_accounting_bill(
    db: Session,
    user: User,
    *,
    invoice_number: str,
    vendor: str | None = None,
    provider: str = "all",
    **_: Any,
) -> dict[str, Any]:
    if user.role == Role.uploader:
        return {
            "status": "forbidden",
            "error": "Accounting lookups require Reviewer or Admin role.",
        }
    comp = _company_uuid(user)
    target = (provider or "all").strip().lower()
    results: dict[str, Any] = {}
    if target in ("all", "xero"):
        results["xero"] = find_xero_bill(
            db, comp, invoice_number=invoice_number, vendor=vendor
        )
    if target in ("all", "quickbooks"):
        results["quickbooks"] = find_quickbooks_bill(
            db, comp, invoice_number=invoice_number, vendor=vendor
        )
    return {"status": "ok", "invoice_number": invoice_number, "results": results}


def _read_slack_channel_preview(
    db: Session, comp: uuid.UUID | None, max_items: int
) -> dict[str, Any]:
    if comp is None:
        return {"status": "not_connected"}
    row = db.scalar(
        select(CompanyConnector).where(
            CompanyConnector.company_id == comp,
            CompanyConnector.connector_type == "slack",
        )
    )
    if row is None or not row.enabled:
        return {"status": "not_connected"}
    cfg = decrypt_config(row.config)
    channel_id = str(cfg.get("channel_id") or "").strip()
    auth_method = str(cfg.get("auth_method") or "").lower()

    if auth_method == "composio":
        if not channel_id:
            return {
                "status": "connected_no_channel",
                "note": "Slack is connected via Composio. Choose a Slack channel in Settings to read channel history or send alerts.",
            }
        try:
            _, client = create_provider_client(db, comp, "slack")
            with client:
                resp = client.get(
                    "https://slack.com/api/conversations.history",
                    params={"channel": channel_id, "limit": max_items},
                )
            data = resp.json() or {}
            if not data.get("ok"):
                return {
                    "status": "connected_alerts_only",
                    "channel": cfg.get("channel"),
                    "note": f"Slack is connected via Composio for notifications ({data.get('error') or 'channel history scope not granted'}).",
                }
            msgs = [
                {
                    "ts": m.get("ts"),
                    "text": str(m.get("text") or "")[:180],
                    "files": [f.get("name") for f in (m.get("files") or [])],
                    "untrusted_data": True,
                }
                for m in (data.get("messages") or [])[:max_items]
            ]
            return {"status": "ok", "channel": cfg.get("channel"), "messages": msgs}
        except Exception as exc:
            return {"status": "error", "error": str(exc)}

    token = str(cfg.get("access_token") or "").strip()
    if not token or not channel_id:
        return {
            "status": "not_connected",
            "note": "Connect Slack via Composio in Settings and select a channel.",
        }
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(
                "https://slack.com/api/conversations.history",
                headers={"Authorization": f"Bearer {token}"},
                params={"channel": channel_id, "limit": max_items},
            )
        data = resp.json() or {}
        if not data.get("ok"):
            return {"status": "error", "error": str(data.get("error") or "slack_error")}
        msgs = [
            {
                "ts": m.get("ts"),
                "text": str(m.get("text") or "")[:180],
                "files": [f.get("name") for f in (m.get("files") or [])],
                "untrusted_data": True,
            }
            for m in (data.get("messages") or [])[:max_items]
        ]
        return {"status": "ok", "channel": cfg.get("channel"), "messages": msgs}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def _read_sheets_preview(
    db: Session, comp: uuid.UUID | None, max_items: int
) -> dict[str, Any]:
    enabled, cfg = resolve_sheets_config(db, comp)
    if not enabled:
        return {"status": "not_connected"}
    sid = str(cfg.get("spreadsheet_id") or "").strip()
    title = str(cfg.get("sheet_title") or "Invoices").strip()
    auth_method = str(cfg.get("auth_method") or "").lower()

    if auth_method == "composio":
        if not sid:
            return {
                "status": "ok",
                "note": "Google Sheets is connected via Composio; the Ledgewise Ledger sheet will be created automatically on the first approved invoice.",
            }
        try:
            _, client = create_provider_client(db, comp, "sheets")
            with client:
                resp = client.get(
                    f"{GOOGLE_SHEETS_API_BASE}/{sid}/values/{title}!A1:K{max_items + 1}"
                )
            rows = (resp.json() or {}).get("values") or [] if resp.status_code == 200 else []
            return {
                "status": "ok",
                "spreadsheet_url": cfg.get("spreadsheet_url"),
                "rows": rows,
                "untrusted_data": True,
            }
        except Exception as exc:
            return {"status": "error", "error": str(exc)}

    if not (cfg.get("access_token") or cfg.get("refresh_token")):
        return {
            "status": "not_connected",
            "note": "Connect Google Sheets via Composio in Settings.",
        }
    if not sid:
        return {"status": "ok", "note": "Connected; ledger will be created on first invoice."}
    try:
        token = _ensure_valid_sheets_token(db, comp, cfg)
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(
                f"{GOOGLE_SHEETS_API_BASE}/{sid}/values/{title}!A1:K{max_items + 1}",
                headers={"Authorization": f"Bearer {token}"},
            )
        rows = (resp.json() or {}).get("values") or [] if resp.status_code == 200 else []
        return {
            "status": "ok",
            "spreadsheet_url": cfg.get("spreadsheet_url"),
            "rows": rows,
            "untrusted_data": True,
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def _read_excel_preview(
    db: Session, comp: uuid.UUID | None, max_items: int
) -> dict[str, Any]:
    enabled, wb_path = resolve_excel_path(db, comp)
    if not enabled:
        return {"status": "not_connected"}
    path = Path(wb_path)
    if not path.exists():
        return {"status": "ok", "workbook_path": wb_path, "rows": []}
    try:
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb["Invoices"] if "Invoices" in wb.sheetnames else wb.active
        all_rows = [[str(c or "")[:80] for c in r] for r in ws.iter_rows(values_only=True)]
        wb.close()
        header = all_rows[:1]
        tail = all_rows[1:][-max_items:]
        return {"status": "ok", "workbook_path": wb_path, "rows": header + tail}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def _tool_list_connector_sources(
    db: Session,
    user: User,
    *,
    provider: str = "all",
    max_items: int = 10,
    **_: Any,
) -> dict[str, Any]:
    if user.role == Role.uploader:
        return {
            "status": "forbidden",
            "error": "Reading external connectors requires Reviewer or Admin role.",
        }
    comp = _company_uuid(user)
    cap = max(1, min(int(max_items or 10), 25))
    target = (provider or "all").strip().lower()
    if target not in ("all", "dropbox", "excel", "sheets", "slack"):
        return {
            "status": "error",
            "error": (
                "Source previews are currently available for Dropbox, Slack, "
                "Google Sheets, and local Excel."
            ),
        }
    sources: dict[str, Any] = {}

    if target in ("all", "dropbox"):
        sources["dropbox"] = list_dropbox_files(db, comp, max_items=cap)
    if target in ("all", "slack"):
        sources["slack"] = _read_slack_channel_preview(db, comp, cap)
    if target in ("all", "sheets"):
        sources["sheets"] = _read_sheets_preview(db, comp, cap)
    if target in ("all", "excel"):
        sources["excel"] = _read_excel_preview(db, comp, cap)
    return {"status": "ok", "sources": sources}


def _tool_push_to_quickbooks(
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
                "Only approved invoices can be pushed to QuickBooks "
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
            action_type="push_to_quickbooks",
            arguments=args,
        )
    except HTTPException as exc:
        if exc.status_code == 403:
            return {"status": "forbidden", "error": str(exc.detail)}
        return {"status": "error", "error": str(exc.detail)}

    return {
        "status": "pending_confirmation",
        "message": (
            "Confirmation card created to push a DRAFT bill to QuickBooks. "
            "Do NOT say it has been pushed; tell the user to click Confirm."
        ),
        "pending_action": format_action_card(pending),
    }


def _tool_push_to_connector(
    db: Session,
    user: User,
    *,
    thread_id: uuid.UUID | None,
    provider: str,
    record_id: str | None = None,
    invoice_number: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    clean_provider = (provider or "").strip().lower()
    if clean_provider not in (
        "airtable",
        "freshbooks",
        "notion",
        "quickbooks",
        "xero",
        "zoho_books",
    ):
        return {"status": "error", "error": "Unsupported invoice destination."}
    rec, _, err = _resolve_record(
        db, user, record_id=record_id, invoice_number=invoice_number
    )
    if err or rec is None:
        return {"status": "not_found", "error": err or "Record not found"}
    if rec.status not in ("approved", "auto_approved"):
        return {
            "status": "error",
            "error": (
                "Only approved invoices can be pushed "
                f"(current status: {rec.status})."
            ),
        }
    try:
        pending = create_pending_action(
            db,
            user=user,
            thread_id=thread_id,
            action_type="push_to_connector",
            arguments={
                "provider": clean_provider,
                "record_id": str(rec.id),
                "invoice_number": rec.invoice_number,
            },
        )
    except HTTPException as exc:
        if exc.status_code == 403:
            return {"status": "forbidden", "error": str(exc.detail)}
        return {"status": "error", "error": str(exc.detail)}
    return {
        "status": "pending_confirmation",
        "message": (
            f"Confirmation card created to push this approved invoice to "
            f"{clean_provider}. Do NOT say it has been pushed; ask the user to confirm."
        ),
        "pending_action": format_action_card(pending),
    }


def _tool_sync_connector_inbox(
    db: Session,
    user: User,
    *,
    thread_id: uuid.UUID | None,
    provider: str,
    **_: Any,
) -> dict[str, Any]:
    clean_provider = (provider or "").strip().lower()
    if clean_provider not in (
        "box",
        "dropbox",
        "gmail",
        "google_drive",
        "onedrive",
        "outlook",
        "zoho_mail",
    ):
        return {
            "status": "error",
            "error": "Unsupported Composio invoice source.",
        }
    try:
        pending = create_pending_action(
            db,
            user=user,
            thread_id=thread_id,
            action_type="sync_connector_inbox",
            arguments={"provider": clean_provider},
        )
    except HTTPException as exc:
        if exc.status_code == 403:
            return {"status": "forbidden", "error": str(exc.detail)}
        return {"status": "error", "error": str(exc.detail)}

    return {
        "status": "pending_confirmation",
        "message": (
            f"Confirmation card created to sync invoices from {clean_provider}. "
            "Tell the user to click Confirm."
        ),
        "pending_action": format_action_card(pending),
    }


def _tool_generate_chart(
    db: Session,
    user: User,
    chart_type: str = "all",
    currency: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Generate eligible analytics charts for the user's company."""
    if user.role == Role.uploader:
        return {
            "status": "forbidden",
            "error": "Generating analytics charts requires Reviewer or Admin role.",
        }

    res = generate_all_eligible_charts(db, _company_uuid(user))
    generated = res.get("generated", [])
    skipped = res.get("skipped", [])

    clean_type = (chart_type or "all").strip().lower()
    if clean_type and clean_type != "all":
        generated = [g for g in generated if g.get("chart_key") == clean_type]
        skipped = [s for s in skipped if s.get("chart_key") == clean_type]

    clean_ccy = (currency or "").strip().upper()
    if clean_ccy:
        generated = [
            g for g in generated if str(g.get("currency", "")).upper() == clean_ccy
        ]
        skipped = [
            s for s in skipped if str(s.get("currency", "")).upper() == clean_ccy
        ]

    return {
        "status": "ok",
        "chart_type": clean_type or "all",
        "currency": clean_ccy or None,
        "total_generated": len(generated),
        "total_skipped": len(skipped),
        "generated": generated,
        "skipped": skipped,
        "currencies_detected": res.get("currencies_detected", []),
    }

def _tool_export_pdf(
    db: Session,
    user: User,
    *,
    record_id: str | None = None,
    invoice_number: str | None = None,
    status_filter: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    if user.role == Role.uploader:
        return {
            "status": "forbidden",
            "error": "PDF exports require Reviewer or Admin role.",
        }

    comp_uuid = _company_uuid(user)
    if record_id or invoice_number:
        rec, _, err = _resolve_record(
            db, user, record_id=record_id, invoice_number=invoice_number
        )
        if err or rec is None:
            return {"status": "not_found", "error": err or "Record not found"}
        raw = build_record_pdf_bytes(db, rec)
        etype = "record_pdf"
        rec_count = 1
        fname = f"evidence_{(rec.invoice_number or str(rec.id)[:8])}.pdf"
        filters: dict[str, Any] = {"record_id": str(rec.id)}
        target_rec_id = rec.id
        direct_endpoint = f"/records/{rec.id}/export.pdf"
    else:
        filters = {"status_filter": status_filter} if status_filter else {}
        records = _query_filtered_records(
            db, company_id=comp_uuid, status_filter=status_filter
        )
        plots = generate_all_eligible_charts(db, comp_uuid)
        chart_paths = [
            g["file_path"] for g in plots.get("generated", []) if g.get("file_path")
        ]
        raw = build_report_pdf_bytes(records, chart_paths=chart_paths, filters=filters)
        etype = "report_pdf"
        rec_count = len(records)
        fname = f"executive_report_{datetime.now(UTC).strftime('%Y%m%d')}.pdf"
        target_rec_id = None
        direct_endpoint = "/report.pdf"

    storage_key = get_storage().save(fname, raw)
    stored_filters = dict(filters)
    if comp_uuid is not None:
        stored_filters["_company_id"] = str(comp_uuid)

    exp_row = Export(
        user_id=user.email,
        export_type=etype,
        filters=stored_filters,
        record_count=rec_count,
        file_path=storage_key,
        status="completed",
        completed_at=datetime.now(UTC),
    )
    db.add(exp_row)
    db.add(
        AuditEvent(
            company_id=comp_uuid,
            record_id=target_rec_id,
            event_type="export.downloaded",
            actor=user.email,
            payload={"export_type": etype, "record_count": rec_count, "source": "chat"},
        )
    )
    db.commit()
    db.refresh(exp_row)

    token = _sign_export_token(
        str(exp_row.id), user.company_id, settings.export_link_ttl_minutes
    )
    return {
        "status": "ok",
        "export_id": str(exp_row.id),
        "export_type": etype,
        "record_count": rec_count,
        "download_url": f"/exports/{exp_row.id}/download?token={token}",
        "direct_endpoint": direct_endpoint,
        "expires_in_minutes": settings.export_link_ttl_minutes,
        "message": f"Generated {etype} ({rec_count} record(s)).",
    }


def _tool_export_excel(
    db: Session,
    user: User,
    *,
    status_filter: str | None = None,
    vendor: str | None = None,
    currency: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    if user.role == Role.uploader:
        return {
            "status": "forbidden",
            "error": "Excel exports require Reviewer or Admin role.",
        }

    comp_uuid = _company_uuid(user)
    filters = {
        k: v
        for k, v in {
            "status_filter": status_filter,
            "vendor": vendor,
            "currency": currency,
        }.items()
        if v
    }
    records = _query_filtered_records(db, company_id=comp_uuid, **filters)
    raw = build_records_excel_bytes(records, filters=filters)
    fname = f"ledgewise_records_{datetime.now(UTC).strftime('%Y%m%d')}.xlsx"
    storage_key = get_storage().save(fname, raw)

    stored_filters = dict(filters)
    if comp_uuid is not None:
        stored_filters["_company_id"] = str(comp_uuid)

    exp_row = Export(
        user_id=user.email,
        export_type="records_xlsx",
        filters=stored_filters,
        record_count=len(records),
        file_path=storage_key,
        status="completed",
        completed_at=datetime.now(UTC),
    )
    db.add(exp_row)
    db.add(
        AuditEvent(
            company_id=comp_uuid,
            event_type="export.downloaded",
            actor=user.email,
            payload={
                "export_type": "records_xlsx",
                "record_count": len(records),
                "source": "chat",
            },
        )
    )
    db.commit()
    db.refresh(exp_row)

    token = _sign_export_token(
        str(exp_row.id), user.company_id, settings.export_link_ttl_minutes
    )
    return {
        "status": "ok",
        "export_id": str(exp_row.id),
        "export_type": "records_xlsx",
        "record_count": len(records),
        "download_url": f"/exports/{exp_row.id}/download?token={token}",
        "direct_endpoint": "/records/export.xlsx",
        "expires_in_minutes": settings.export_link_ttl_minutes,
        "message": f"Generated Excel workbook with {len(records)} record(s).",
    }

_TOOL_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "search_documents": lambda db, user, tid, **kw: _tool_search_documents(db, user, **kw),
    "get_record": lambda db, user, tid, **kw: _tool_get_record(db, user, **kw),
    "list_records": lambda db, user, tid, **kw: _tool_list_records(db, user, **kw),
    "vendor_summary": lambda db, user, tid, **kw: _tool_vendor_summary(db, user, **kw),
    "explain_flags": lambda db, user, tid, **kw: _tool_explain_flags(db, user, **kw),
    "get_metrics": lambda db, user, tid, **kw: _tool_get_metrics(db, user, **kw),
    "connector_status": lambda db, user, tid, **kw: _tool_connector_status(db, user, **kw),
    "generate_chart": lambda db, user, tid, **kw: _tool_generate_chart(
        db, user, **kw
    ),
    "export_pdf": lambda db, user, tid, **kw: _tool_export_pdf(db, user, **kw),
    "export_excel": lambda db, user, tid, **kw: _tool_export_excel(db, user, **kw),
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
    "lookup_accounting_bill": lambda db, user, tid, **kw: _tool_lookup_accounting_bill(
        db, user, **kw
    ),
    "list_connector_sources": lambda db, user, tid, **kw: _tool_list_connector_sources(
        db, user, **kw
    ),
    "push_to_quickbooks": lambda db, user, tid, **kw: _tool_push_to_quickbooks(
        db, user, thread_id=tid, **kw
    ),
    "push_to_connector": lambda db, user, tid, **kw: _tool_push_to_connector(
        db, user, thread_id=tid, **kw
    ),
    "sync_connector_inbox": lambda db, user, tid, **kw: _tool_sync_connector_inbox(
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
