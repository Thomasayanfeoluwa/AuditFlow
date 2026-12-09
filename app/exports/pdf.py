"""ReportLab PDF generators: Record Evidence Pack and Executive Report PDF."""

from __future__ import annotations

import io
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AgentStep, ConnectorLog, Decision, Record, Review
from app.exports.safe_cells import build_export_stamp, format_stamp_line, pdf_escape

_TEAL = colors.HexColor("#0F766E")
_SLATE_DARK = colors.HexColor("#0F172A")
_SLATE_LIGHT = colors.HexColor("#F8FAFC")
_BORDER = colors.HexColor("#CBD5E1")


def _styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "AFTitle",
            parent=base["Heading1"],
            fontSize=16,
            textColor=_TEAL,
            spaceAfter=6,
        ),
        "h2": ParagraphStyle(
            "AFH2",
            parent=base["Heading2"],
            fontSize=11,
            textColor=_SLATE_DARK,
            spaceBefore=12,
            spaceAfter=4,
        ),
        "meta": ParagraphStyle(
            "AFMeta",
            parent=base["Normal"],
            fontSize=8,
            textColor=colors.HexColor("#475569"),
            spaceAfter=8,
        ),
        "cell": ParagraphStyle(
            "AFCell",
            parent=base["Normal"],
            fontSize=8,
            leading=10,
            textColor=_SLATE_DARK,
        ),
        "cell_bold": ParagraphStyle(
            "AFCellBold",
            parent=base["Normal"],
            fontSize=8,
            leading=10,
            fontName="Helvetica-Bold",
            textColor=colors.white,
        ),
    }


def _styled_table(
    rows: list[list[Any]],
    col_widths: list[float],
) -> Table:
    tbl = Table(rows, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), _TEAL),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 8),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, _SLATE_LIGHT]),
                ("GRID", (0, 0), (-1, -1), 0.5, _BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return tbl


def build_record_pdf_bytes(
    db: Session,
    record: Record,
    *,
    filters: dict[str, Any] | None = None,
) -> bytes:
    """Render a complete audit-ready PDF Evidence Pack for one Record."""
    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
    )

    doc_row = getattr(record, "document", None)
    review = db.scalar(select(Review).where(Review.record_id == record.id))
    decisions = list(
        db.scalars(
            select(Decision)
            .where(Decision.record_id == record.id)
            .order_by(Decision.created_at.asc())
        ).all()
    )
    agent_steps = list(
        db.scalars(
            select(AgentStep)
            .where(AgentStep.record_id == record.id)
            .order_by(AgentStep.step_number.asc())
        ).all()
    )
    connector_logs = list(
        db.scalars(
            select(ConnectorLog)
            .where(ConnectorLog.record_id == record.id)
            .order_by(ConnectorLog.created_at.asc())
        ).all()
    )

    stamp = build_export_stamp(
        record_count=1,
        filters=filters or {"record_id": str(record.id)},
    )
    story: list[Any] = [
        Paragraph("AuditFlow - Invoice Evidence Pack", st["title"]),
        Paragraph(pdf_escape(format_stamp_line(stamp)), st["meta"]),
        Paragraph(
            f"<b>File:</b> {pdf_escape(doc_row.filename if doc_row else 'unknown')} | "
            f"<b>Status:</b> {pdf_escape(record.status)} | "
            f"<b>Version:</b> {record.version} | "
            f"<b>Reader 1:</b> {pdf_escape(record.reader1_model_id)} | "
            f"<b>Reader 2:</b> {pdf_escape(record.reader2_model_id)}",
            st["meta"],
        ),
    ]

    # 1. Extracted Fields
    story.append(Paragraph("1. Extracted Invoice Fields", st["h2"]))
    field_rows = [
        [Paragraph("Field", st["cell_bold"]), Paragraph("Value", st["cell_bold"])],
        [Paragraph("Vendor", st["cell"]), Paragraph(pdf_escape(record.vendor), st["cell"])],
        [
            Paragraph("Invoice Number", st["cell"]),
            Paragraph(pdf_escape(record.invoice_number), st["cell"]),
        ],
        [
            Paragraph("Invoice Date", st["cell"]),
            Paragraph(
                pdf_escape(
                    record.invoice_date.isoformat() if record.invoice_date else None
                ),
                st["cell"],
            ),
        ],
        [
            Paragraph("Currency", st["cell"]),
            Paragraph(pdf_escape(record.currency), st["cell"]),
        ],
        [
            Paragraph("Subtotal", st["cell"]),
            Paragraph(
                pdf_escape(f"{record.subtotal:.2f}" if record.subtotal is not None else None),
                st["cell"],
            ),
        ],
        [
            Paragraph("Tax", st["cell"]),
            Paragraph(
                pdf_escape(f"{record.tax:.2f}" if record.tax is not None else None),
                st["cell"],
            ),
        ],
        [
            Paragraph("Total", st["cell"]),
            Paragraph(
                pdf_escape(f"{record.total:.2f}" if record.total is not None else None),
                st["cell"],
            ),
        ],
    ]
    story.append(_styled_table(field_rows, [2.0 * inch, 5.2 * inch]))

    # Optional Line Items
    line_items = list(getattr(record, "line_items", None) or [])
    if line_items:
        story.append(Paragraph("Line Items", st["h2"]))
        li_rows = [
            [
                Paragraph("#", st["cell_bold"]),
                Paragraph("Description", st["cell_bold"]),
                Paragraph("Qty", st["cell_bold"]),
                Paragraph("Unit Price", st["cell_bold"]),
                Paragraph("Amount", st["cell_bold"]),
            ]
        ]
        for li in line_items:
            li_rows.append(
                [
                    Paragraph(str(li.position), st["cell"]),
                    Paragraph(pdf_escape(li.description), st["cell"]),
                    Paragraph(pdf_escape(li.quantity), st["cell"]),
                    Paragraph(pdf_escape(li.unit_price), st["cell"]),
                    Paragraph(pdf_escape(li.amount), st["cell"]),
                ]
            )
        story.append(
            _styled_table(
                li_rows,
                [0.4 * inch, 3.6 * inch, 0.9 * inch, 1.15 * inch, 1.15 * inch],
            )
        )

    # 2. Validation Flags
    story.append(Paragraph("2. Rule Book Flags & Resolution", st["h2"]))
    flags = list(record.flags or [])
    if flags:
        resolution = (
            "Approved / Resolved"
            if record.status in ("approved", "auto_approved")
            else ("Rejected" if record.status == "rejected" else "Open / In Review")
        )
        f_rows = [
            [
                Paragraph("Rule", st["cell_bold"]),
                Paragraph("Severity", st["cell_bold"]),
                Paragraph("Field", st["cell_bold"]),
                Paragraph("Message", st["cell_bold"]),
                Paragraph("Resolution", st["cell_bold"]),
            ]
        ]
        for f in flags:
            if not isinstance(f, dict):
                continue
            f_rows.append(
                [
                    Paragraph(pdf_escape(f.get("rule_id")), st["cell"]),
                    Paragraph(pdf_escape(f.get("severity")), st["cell"]),
                    Paragraph(pdf_escape(f.get("field")), st["cell"]),
                    Paragraph(pdf_escape(f.get("message")), st["cell"]),
                    Paragraph(pdf_escape(resolution), st["cell"]),
                ]
            )
        story.append(
            _styled_table(
                f_rows,
                [0.6 * inch, 0.8 * inch, 1.0 * inch, 3.5 * inch, 1.3 * inch],
            )
        )
    else:
        story.append(Paragraph("No validation flags raised.", st["cell"]))

    # 3. Dual Reader Comparison & Quotes
    story.append(Paragraph("3. Reader 1 vs Reader 2 Verification", st["h2"]))
    r2_fields = review.fields if review and isinstance(review.fields, dict) else {}
    cmp_rows = [
        [
            Paragraph("Field", st["cell_bold"]),
            Paragraph("Current / Reader 1", st["cell_bold"]),
            Paragraph("Reader 2 Value", st["cell_bold"]),
            Paragraph("Reader 2 Evidence Quote", st["cell_bold"]),
        ]
    ]
    field_vals = {
        "vendor": record.vendor,
        "invoice_number": record.invoice_number,
        "invoice_date": record.invoice_date.isoformat() if record.invoice_date else None,
        "currency": record.currency,
        "subtotal": f"{record.subtotal:.2f}" if record.subtotal is not None else None,
        "tax": f"{record.tax:.2f}" if record.tax is not None else None,
        "total": f"{record.total:.2f}" if record.total is not None else None,
    }
    for fname, fval in field_vals.items():
        r2_entry = r2_fields.get(fname) if isinstance(r2_fields.get(fname), dict) else {}
        cmp_rows.append(
            [
                Paragraph(pdf_escape(fname), st["cell"]),
                Paragraph(pdf_escape(fval), st["cell"]),
                Paragraph(pdf_escape(r2_entry.get("value")), st["cell"]),
                Paragraph(pdf_escape(r2_entry.get("quote")), st["cell"]),
            ]
        )
    story.append(
        _styled_table(
            cmp_rows,
            [1.1 * inch, 1.6 * inch, 1.6 * inch, 2.9 * inch],
        )
    )

    # 4. Investigator Notes
    story.append(Paragraph("4. Investigator Agent Steps", st["h2"]))
    if agent_steps:
        a_rows = [
            [
                Paragraph("#", st["cell_bold"]),
                Paragraph("Tool", st["cell_bold"]),
                Paragraph("Arguments", st["cell_bold"]),
                Paragraph("Result Summary", st["cell_bold"]),
            ]
        ]
        for step in agent_steps:
            a_rows.append(
                [
                    Paragraph(str(step.step_number), st["cell"]),
                    Paragraph(pdf_escape(step.tool_name), st["cell"]),
                    Paragraph(pdf_escape(str(step.arguments)[:180]), st["cell"]),
                    Paragraph(pdf_escape((step.result_summary or "")[:320]), st["cell"]),
                ]
            )
        story.append(
            _styled_table(
                a_rows,
                [0.4 * inch, 1.5 * inch, 1.8 * inch, 3.5 * inch],
            )
        )
    else:
        story.append(Paragraph("No investigator tool steps recorded.", st["cell"]))

    # 5. Human Decisions
    story.append(Paragraph("5. Human Decisions & Audit Trail", st["h2"]))
    if decisions:
        d_rows = [
            [
                Paragraph("When (UTC)", st["cell_bold"]),
                Paragraph("Action", st["cell_bold"]),
                Paragraph("Reviewer", st["cell_bold"]),
                Paragraph("Reason / Instruction / Edits", st["cell_bold"]),
            ]
        ]
        for dec in decisions:
            details_parts = []
            if dec.reason:
                details_parts.append(f"Reason: {dec.reason}")
            if dec.instruction:
                details_parts.append(f"Instruction: {dec.instruction}")
            if dec.edits:
                details_parts.append(f"Edits: {dec.edits}")
            d_rows.append(
                [
                    Paragraph(
                        pdf_escape(dec.created_at.isoformat(timespec="seconds")),
                        st["cell"],
                    ),
                    Paragraph(pdf_escape(dec.action.upper()), st["cell"]),
                    Paragraph(
                        pdf_escape(f"{dec.user_id} ({dec.user_role})"), st["cell"]
                    ),
                    Paragraph(pdf_escape(" | ".join(details_parts) or "-"), st["cell"]),
                ]
            )
        story.append(
            _styled_table(
                d_rows,
                [1.4 * inch, 0.8 * inch, 1.8 * inch, 3.2 * inch],
            )
        )
    else:
        story.append(Paragraph("No human decisions recorded.", st["cell"]))

    # 6. Delivery Results
    story.append(Paragraph("6. Connector Delivery Results", st["h2"]))
    if connector_logs:
        c_rows = [
            [
                Paragraph("Connector", st["cell_bold"]),
                Paragraph("Status", st["cell_bold"]),
                Paragraph("Attempt", st["cell_bold"]),
                Paragraph("External ID / Detail", st["cell_bold"]),
                Paragraph("When (UTC)", st["cell_bold"]),
            ]
        ]
        for clog in connector_logs:
            ext_detail = clog.error_message or (
                str((clog.response_payload or {}).get("external_id") or "Delivered")
            )
            c_rows.append(
                [
                    Paragraph(pdf_escape(clog.connector_name), st["cell"]),
                    Paragraph(pdf_escape(clog.status), st["cell"]),
                    Paragraph(f"#{clog.attempt}", st["cell"]),
                    Paragraph(pdf_escape(ext_detail), st["cell"]),
                    Paragraph(
                        pdf_escape(clog.created_at.isoformat(timespec="seconds")),
                        st["cell"],
                    ),
                ]
            )
        story.append(
            _styled_table(
                c_rows,
                [1.1 * inch, 0.9 * inch, 0.7 * inch, 3.0 * inch, 1.5 * inch],
            )
        )
    else:
        story.append(Paragraph("No external connector deliveries recorded.", st["cell"]))

    doc.build(story)
    return buf.getvalue()


def build_report_pdf_bytes(
    records: list[Record],
    *,
    chart_paths: list[str | Path] | None = None,
    filters: dict[str, Any] | None = None,
) -> bytes:
    """Render Executive Report PDF: KPI table, currency totals, charts, attention items."""
    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
    )

    stamp = build_export_stamp(record_count=len(records), filters=filters)
    story: list[Any] = [
        Paragraph("AuditFlow - Executive Analytics & Audit Report", st["title"]),
        Paragraph(pdf_escape(format_stamp_line(stamp)), st["meta"]),
    ]

    status_counts: dict[str, int] = defaultdict(int)
    by_currency: dict[str, dict[str, Any]] = {}
    attention_items: list[Record] = []

    for rec in records:
        status_counts[rec.status] += 1
        if rec.status in ("needs_review", "needs_review_note", "blocked", "failed"):
            attention_items.append(rec)

        if rec.status in ("approved", "auto_approved"):
            ccy = (rec.currency or "UNKNOWN").strip().upper()
            b = by_currency.setdefault(
                ccy,
                {
                    "count": 0,
                    "subtotal": Decimal("0.00"),
                    "tax": Decimal("0.00"),
                    "total": Decimal("0.00"),
                },
            )
            b["count"] += 1
            if rec.subtotal is not None:
                b["subtotal"] += rec.subtotal
            if rec.tax is not None:
                b["tax"] += rec.tax
            if rec.total is not None:
                b["total"] += rec.total

    # 1. KPI Table
    story.append(Paragraph("1. KPI Overview", st["h2"]))
    kpi_rows = [
        [Paragraph("Metric", st["cell_bold"]), Paragraph("Count", st["cell_bold"])],
        [Paragraph("Total Records", st["cell"]), Paragraph(str(len(records)), st["cell"])],
        [
            Paragraph("Auto-Approved", st["cell"]),
            Paragraph(str(status_counts.get("auto_approved", 0)), st["cell"]),
        ],
        [
            Paragraph("Human Approved", st["cell"]),
            Paragraph(str(status_counts.get("approved", 0)), st["cell"]),
        ],
        [
            Paragraph("Needs Review / Blocked", st["cell"]),
            Paragraph(str(len(attention_items)), st["cell"]),
        ],
        [
            Paragraph("Rejected", st["cell"]),
            Paragraph(str(status_counts.get("rejected", 0)), st["cell"]),
        ],
    ]
    story.append(_styled_table(kpi_rows, [3.6 * inch, 3.6 * inch]))

    # 2. Approved Spend by Currency
    story.append(Paragraph("2. Approved Spend by Currency (Never Mixed)", st["h2"]))
    if by_currency:
        ccy_rows = [
            [
                Paragraph("Currency", st["cell_bold"]),
                Paragraph("Approved Invoices", st["cell_bold"]),
                Paragraph("Subtotal", st["cell_bold"]),
                Paragraph("Tax", st["cell_bold"]),
                Paragraph("Total", st["cell_bold"]),
            ]
        ]
        for ccy in sorted(by_currency):
            b = by_currency[ccy]
            ccy_rows.append(
                [
                    Paragraph(pdf_escape(ccy), st["cell"]),
                    Paragraph(str(b["count"]), st["cell"]),
                    Paragraph(f"{b['subtotal']:,.2f}", st["cell"]),
                    Paragraph(f"{b['tax']:,.2f}", st["cell"]),
                    Paragraph(f"{b['total']:,.2f}", st["cell"]),
                ]
            )
        story.append(
            _styled_table(
                ccy_rows,
                [1.1 * inch, 1.3 * inch, 1.6 * inch, 1.6 * inch, 1.6 * inch],
            )
        )
    else:
        story.append(Paragraph("No approved monetary records available.", st["cell"]))

    # 3. Embedded Charts
    story.append(Paragraph("3. Analytics Charts", st["h2"]))
    embedded = 0
    for cp in chart_paths or []:
        cpath = Path(cp)
        if cpath.exists() and cpath.is_file():
            story.append(
                Image(str(cpath), width=6.6 * inch, height=3.8 * inch, kind="proportional")
            )
            story.append(Spacer(1, 8))
            embedded += 1
    if embedded == 0:
        story.append(
            Paragraph(
                "No analytics charts met minimum data thresholds yet.", st["cell"]
            )
        )

    # 4. Records Needing Attention
    story.append(Paragraph("4. Records Needing Attention", st["h2"]))
    if attention_items:
        att_rows = [
            [
                Paragraph("Vendor", st["cell_bold"]),
                Paragraph("Invoice #", st["cell_bold"]),
                Paragraph("Total", st["cell_bold"]),
                Paragraph("Status", st["cell_bold"]),
                Paragraph("Top Issue", st["cell_bold"]),
            ]
        ]
        for rec in attention_items[:40]:
            first_flag = (
                rec.flags[0].get("message")
                if rec.flags and isinstance(rec.flags[0], dict)
                else "-"
            )
            amt_txt = f"{rec.currency or ''} {rec.total:.2f}" if rec.total is not None else "-"
            att_rows.append(
                [
                    Paragraph(pdf_escape(rec.vendor), st["cell"]),
                    Paragraph(pdf_escape(rec.invoice_number), st["cell"]),
                    Paragraph(pdf_escape(amt_txt), st["cell"]),
                    Paragraph(pdf_escape(rec.status), st["cell"]),
                    Paragraph(pdf_escape(first_flag), st["cell"]),
                ]
            )
        story.append(
            _styled_table(
                att_rows,
                [1.5 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch, 2.4 * inch],
            )
        )
    else:
        story.append(Paragraph("All records are resolved; none need attention.", st["cell"]))

    doc.build(story)
    return buf.getvalue()
