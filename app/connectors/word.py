"""Word (.docx) export report connector using python-docx.

Creates a new summary report containing:
  - Generation stamp (timestamp, app version, record count)
  - KPI overview table
  - Per-currency spend summary (never mixes currencies)
  - Optional embedded chart PNGs (used by Phase 11)
  - Reviewed / approved items table
Optionally loads a company `.docx` template as the base document.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from docx.shared import Inches
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.base import (
    ConnectorResult,
    PermanentConnectorError,
    TransientConnectorError,
    deliver_with_guardrails,
    get_company_connector,
)
from app.db.models import Company, Record


def resolve_word_template(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, str]:
    """Return `(enabled, template_path)` respecting company isolation."""
    if company_id is not None:
        enabled, cfg = get_company_connector(db, company_id, "word")
        tpl = str(cfg.get("template_path") or "").strip()
        if enabled or cfg:
            return enabled, tpl

        company = db.get(Company, company_id)
        if company is not None and company.is_creator and settings.word_template_path:
            return True, settings.word_template_path.strip()
        return True, ""  # Word report export works without a custom template

    return True, settings.word_template_path.strip()


def _summarize_records(records: list[Record]) -> dict[str, Any]:
    status_counts: dict[str, int] = defaultdict(int)
    by_currency: dict[str, dict[str, Any]] = {}

    for rec in records:
        status_counts[rec.status] += 1
        ccy = (rec.currency or "UNKNOWN").upper()
        bucket = by_currency.setdefault(
            ccy,
            {
                "currency": ccy,
                "count": 0,
                "subtotal": Decimal("0.00"),
                "tax": Decimal("0.00"),
                "total": Decimal("0.00"),
            },
        )
        bucket["count"] += 1
        if rec.subtotal is not None:
            bucket["subtotal"] += rec.subtotal
        if rec.tax is not None:
            bucket["tax"] += rec.tax
        if rec.total is not None:
            bucket["total"] += rec.total

    return {
        "total_records": len(records),
        "status_counts": dict(status_counts),
        "by_currency": sorted(by_currency.values(), key=lambda x: x["currency"]),
    }


def build_word_report_file(
    records: list[Record],
    output_path: str | Path,
    *,
    template_path: str = "",
    chart_paths: list[str | Path] | None = None,
    title: str = "Ledgewise — Invoice Export Report",
) -> dict[str, Any]:
    """Render a `.docx` report to `output_path` and return metadata."""
    out = Path(output_path)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PermanentConnectorError(
            f"Cannot create output directory for Word report: {exc}"
        ) from exc

    tpl = (template_path or "").strip()
    if tpl:
        tpl_path = Path(tpl)
        if not tpl_path.exists():
            raise PermanentConnectorError(f"Word template not found: {tpl_path}")
        if tpl_path.suffix.lower() != ".docx":
            raise PermanentConnectorError("Word template must be a .docx file.")
        doc = DocxDocument(str(tpl_path))
    else:
        doc = DocxDocument()

    summary = _summarize_records(records)
    generated_at = datetime.now(UTC).isoformat(timespec="seconds")

    doc.add_heading(title, level=1)
    doc.add_paragraph(
        f"Generated: {generated_at} | App Version: {settings.app_version} | "
        f"Records: {summary['total_records']}"
    )

    # 1. KPI Overview Table
    doc.add_heading("KPI Summary", level=2)
    sc = summary["status_counts"]
    kpi_rows = [
        ("Total Records Included", str(summary["total_records"])),
        ("Approved (Human)", str(sc.get("approved", 0))),
        ("Auto-Approved", str(sc.get("auto_approved", 0))),
        ("Needs Review", str(sc.get("needs_review", 0) + sc.get("needs_review_note", 0))),
        ("Blocked / Rejected", str(sc.get("blocked", 0) + sc.get("rejected", 0))),
    ]
    kpi_table = doc.add_table(rows=1, cols=2)
    kpi_table.style = "Table Grid"
    hdr = kpi_table.rows[0].cells
    hdr[0].text = "Metric"
    hdr[1].text = "Count"
    for label, val in kpi_rows:
        row_cells = kpi_table.add_row().cells
        row_cells[0].text = label
        row_cells[1].text = val

    # 2. Totals by Currency (never add different currencies together)
    doc.add_heading("Totals by Currency", level=2)
    if summary["by_currency"]:
        ccy_table = doc.add_table(rows=1, cols=5)
        ccy_table.style = "Table Grid"
        c_hdr = ccy_table.rows[0].cells
        for idx, name in enumerate(["Currency", "Invoices", "Subtotal", "Tax", "Total"]):
            c_hdr[idx].text = name
        for item in summary["by_currency"]:
            cells = ccy_table.add_row().cells
            cells[0].text = item["currency"]
            cells[1].text = str(item["count"])
            cells[2].text = f"{item['subtotal']:,.2f}"
            cells[3].text = f"{item['tax']:,.2f}"
            cells[4].text = f"{item['total']:,.2f}"
    else:
        doc.add_paragraph("No monetary records available in this report.")

    # 3. Charts Section (ready for Phase 11 matplotlib PNGs)
    doc.add_heading("Charts", level=2)
    embedded_charts = 0
    for cp in chart_paths or []:
        cpath = Path(cp)
        if cpath.exists() and cpath.is_file():
            doc.add_picture(str(cpath), width=Inches(6.0))
            embedded_charts += 1
    if embedded_charts == 0:
        doc.add_paragraph("No chart images attached to this export.")

    # 4. Reviewed Items Table
    doc.add_heading("Reviewed Items", level=2)
    if records:
        cols = [
            "Vendor",
            "Invoice #",
            "Date",
            "Currency",
            "Subtotal",
            "Tax",
            "Total",
            "Status",
        ]
        items_table = doc.add_table(rows=1, cols=len(cols))
        items_table.style = "Table Grid"
        for idx, col_name in enumerate(cols):
            items_table.rows[0].cells[idx].text = col_name

        for rec in records:
            row_cells = items_table.add_row().cells
            row_cells[0].text = (rec.vendor or "—")[:48]
            row_cells[1].text = (rec.invoice_number or "—")[:24]
            row_cells[2].text = rec.invoice_date.isoformat() if rec.invoice_date else "—"
            row_cells[3].text = rec.currency or "—"
            row_cells[4].text = f"{rec.subtotal:,.2f}" if rec.subtotal is not None else "—"
            row_cells[5].text = f"{rec.tax:,.2f}" if rec.tax is not None else "—"
            row_cells[6].text = f"{rec.total:,.2f}" if rec.total is not None else "—"
            row_cells[7].text = rec.status
    else:
        doc.add_paragraph("No invoice records matched the selected filter.")

    try:
        doc.save(str(out))
    except PermissionError as exc:
        raise TransientConnectorError(
            f"Word file '{out}' is open/locked. Close it and retry."
        ) from exc
    except OSError as exc:
        raise TransientConnectorError(
            f"Temporary file error saving Word report '{out}': {exc}"
        ) from exc

    return {
        "output_path": str(out),
        "record_count": summary["total_records"],
        "charts_embedded": embedded_charts,
        "external_id": out.name,
    }


def export_word_report(
    db: Session,
    *,
    company_id: uuid.UUID | None,
    output_path: str | Path,
    records: list[Record] | None = None,
    chart_paths: list[str | Path] | None = None,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
) -> ConnectorResult:
    """Build and log a Word Export Report for approved/reviewed company records."""
    enabled, template_path = resolve_word_template(db, company_id)
    if not enabled:
        return ConnectorResult(
            ok=True,
            status="skipped",
            connector_name="word",
            response_payload={"reason": "connector_disabled"},
        )

    if records is None:
        stmt = select(Record).where(Record.status.in_(["approved", "auto_approved"]))
        if company_id is not None:
            stmt = stmt.where(Record.company_id == company_id)
        records = list(db.scalars(stmt.order_by(Record.created_at.desc())).all())

    req_meta = {
        "company_id": str(company_id) if company_id else None,
        "record_count": len(records),
        "output_path": str(output_path),
    }

    return deliver_with_guardrails(
        db,
        connector_name="word",
        record=None,
        request_payload=req_meta,
        require_approved=False,
        allow_duplicate=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=lambda _p: build_word_report_file(
            records,
            output_path,
            template_path=template_path,
            chart_paths=chart_paths,
        ),
    )


def verify_word_template(template_path: str) -> dict[str, Any]:
    """Verify an optional custom `.docx` template from Settings -> Test."""
    tpl = (template_path or "").strip()
    if not tpl:
        return {
            "ok": True,
            "message": "Word export ready (using built-in clean report layout).",
        }
    path = Path(tpl)
    if not path.exists():
        return {"ok": False, "message": f"Word template not found at '{path}'."}
    if path.suffix.lower() != ".docx":
        return {"ok": False, "message": "Word template must be a .docx file."}
    try:
        DocxDocument(str(path))
        return {"ok": True, "message": f"Word template '{path.name}' loaded successfully."}
    except Exception as exc:
        return {"ok": False, "message": f"Could not read Word template: {exc}"}
