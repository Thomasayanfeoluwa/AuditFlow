"""Excel (.xlsx), CSV, and JSON builders for filtered records and batches."""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.db.models import Record
from app.exports.safe_cells import (
    build_export_stamp,
    neutralize_formula_text,
    write_safe_excel_text,
)

_HEADER_FILL = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_BOLD_FONT = Font(bold=True)


def _to_float(val: Decimal | None) -> float | None:
    if val is None:
        return None
    return float(val)


def _style_header_row(ws: Any, headers: list[str]) -> None:
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
    ws.freeze_panes = "A2"


def _autofit_columns(ws: Any, *, max_width: int = 42) -> None:
    for col_cells in ws.columns:
        col_idx = col_cells[0].column
        longest = 10
        for cell in col_cells[:200]:
            val = str(cell.value or "")
            if len(val) > longest:
                longest = len(val)
        ws.column_dimensions[get_column_letter(col_idx)].width = min(
            longest + 3, max_width
        )


def build_records_excel_bytes(
    records: list[Record],
    *,
    filters: dict[str, Any] | None = None,
    include_line_items: bool = False,
) -> bytes:
    """Build a formula-safe multi-sheet Excel workbook (Records, Flags, Decisions, Summary)."""
    wb = Workbook()

    # 1. Records sheet
    ws_rec = wb.active
    ws_rec.title = "Records"
    rec_headers = [
        "Record ID",
        "Vendor",
        "Invoice Number",
        "Invoice Date",
        "Currency",
        "Subtotal",
        "Tax",
        "Total",
        "Status",
        "Flag Count",
        "Filename",
        "Created At",
    ]
    _style_header_row(ws_rec, rec_headers)

    # 2. Flags sheet
    ws_flags = wb.create_sheet(title="Flags")
    _style_header_row(
        ws_flags,
        [
            "Record ID",
            "Invoice Number",
            "Vendor",
            "Rule ID",
            "Severity",
            "Field",
            "Message",
            "Reader 1 Value",
            "Reader 2 Value",
            "Quote",
        ],
    )

    # 3. Decisions sheet
    ws_dec = wb.create_sheet(title="Decisions")
    _style_header_row(
        ws_dec,
        [
            "Record ID",
            "Invoice Number",
            "Action",
            "User",
            "Role",
            "Reason",
            "Instruction",
            "Edits",
            "Record Version",
            "Decided At",
        ],
    )

    # Optional 5th sheet for Batch Exports
    ws_lines = None
    if include_line_items:
        ws_lines = wb.create_sheet(title="LineItems")
        _style_header_row(
            ws_lines,
            [
                "Record ID",
                "Invoice Number",
                "Position",
                "Description",
                "Quantity",
                "Unit Price",
                "Amount",
            ],
        )

    status_counts: dict[str, int] = defaultdict(int)
    by_currency: dict[str, dict[str, Any]] = {}

    for rec_idx, rec in enumerate(records, start=2):
        doc = getattr(rec, "document", None)
        flags = list(rec.flags or [])
        decisions = sorted(
            getattr(rec, "decisions", None) or [],
            key=lambda d: d.created_at,
        )

        # Write Records row
        write_safe_excel_text(ws_rec.cell(row=rec_idx, column=1), str(rec.id))
        write_safe_excel_text(ws_rec.cell(row=rec_idx, column=2), rec.vendor or "")
        write_safe_excel_text(
            ws_rec.cell(row=rec_idx, column=3), rec.invoice_number or ""
        )

        c_date = ws_rec.cell(row=rec_idx, column=4, value=rec.invoice_date)
        if isinstance(rec.invoice_date, date):
            c_date.number_format = "yyyy-mm-dd"

        ccy_text = (rec.currency or "").strip().upper()
        write_safe_excel_text(ws_rec.cell(row=rec_idx, column=5), ccy_text)

        for col_i, amt in [(6, rec.subtotal), (7, rec.tax), (8, rec.total)]:
            cell = ws_rec.cell(row=rec_idx, column=col_i, value=_to_float(amt))
            if amt is not None:
                cell.number_format = "#,##0.00"

        write_safe_excel_text(ws_rec.cell(row=rec_idx, column=9), rec.status)
        ws_rec.cell(row=rec_idx, column=10, value=len(flags))
        write_safe_excel_text(
            ws_rec.cell(row=rec_idx, column=11), doc.filename if doc else ""
        )
        created_str = rec.created_at.isoformat(timespec="seconds") if rec.created_at else ""
        write_safe_excel_text(ws_rec.cell(row=rec_idx, column=12), created_str)

        # Accumulate Summary buckets
        status_counts[rec.status] += 1
        ccy_bucket_key = ccy_text or "UNKNOWN"
        bucket = by_currency.setdefault(
            ccy_bucket_key,
            {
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

        # Write Flags rows
        for f in flags:
            if not isinstance(f, dict):
                continue
            f_row = ws_flags.max_row + 1
            write_safe_excel_text(ws_flags.cell(row=f_row, column=1), str(rec.id))
            write_safe_excel_text(
                ws_flags.cell(row=f_row, column=2), rec.invoice_number or ""
            )
            write_safe_excel_text(ws_flags.cell(row=f_row, column=3), rec.vendor or "")
            write_safe_excel_text(
                ws_flags.cell(row=f_row, column=4), f.get("rule_id") or ""
            )
            write_safe_excel_text(
                ws_flags.cell(row=f_row, column=5), f.get("severity") or ""
            )
            write_safe_excel_text(
                ws_flags.cell(row=f_row, column=6), f.get("field") or ""
            )
            write_safe_excel_text(
                ws_flags.cell(row=f_row, column=7), f.get("message") or ""
            )
            write_safe_excel_text(
                ws_flags.cell(row=f_row, column=8), f.get("reader1_value") or ""
            )
            write_safe_excel_text(
                ws_flags.cell(row=f_row, column=9), f.get("reader2_value") or ""
            )
            write_safe_excel_text(
                ws_flags.cell(row=f_row, column=10), f.get("quote") or ""
            )

        # Write Decisions rows
        for dec in decisions:
            d_row = ws_dec.max_row + 1
            write_safe_excel_text(ws_dec.cell(row=d_row, column=1), str(rec.id))
            write_safe_excel_text(
                ws_dec.cell(row=d_row, column=2), rec.invoice_number or ""
            )
            write_safe_excel_text(ws_dec.cell(row=d_row, column=3), dec.action)
            write_safe_excel_text(ws_dec.cell(row=d_row, column=4), dec.user_id)
            write_safe_excel_text(ws_dec.cell(row=d_row, column=5), dec.user_role)
            write_safe_excel_text(ws_dec.cell(row=d_row, column=6), dec.reason or "")
            write_safe_excel_text(
                ws_dec.cell(row=d_row, column=7), dec.instruction or ""
            )
            edits_str = json.dumps(dec.edits) if dec.edits else ""
            write_safe_excel_text(ws_dec.cell(row=d_row, column=8), edits_str)
            ws_dec.cell(row=d_row, column=9, value=dec.record_version)
            dec_ts = dec.created_at.isoformat(timespec="seconds") if dec.created_at else ""
            write_safe_excel_text(ws_dec.cell(row=d_row, column=10), dec_ts)

        # Write optional LineItems rows
        if ws_lines is not None:
            for li in getattr(rec, "line_items", None) or []:
                l_row = ws_lines.max_row + 1
                write_safe_excel_text(ws_lines.cell(row=l_row, column=1), str(rec.id))
                write_safe_excel_text(
                    ws_lines.cell(row=l_row, column=2), rec.invoice_number or ""
                )
                ws_lines.cell(row=l_row, column=3, value=li.position)
                write_safe_excel_text(
                    ws_lines.cell(row=l_row, column=4), li.description
                )
                ws_lines.cell(row=l_row, column=5, value=_to_float(li.quantity))
                c_up = ws_lines.cell(
                    row=l_row, column=6, value=_to_float(li.unit_price)
                )
                if li.unit_price is not None:
                    c_up.number_format = "#,##0.00"
                c_amt = ws_lines.cell(row=l_row, column=7, value=_to_float(li.amount))
                if li.amount is not None:
                    c_amt.number_format = "#,##0.00"

    # 4. Summary sheet (Export Stamp + Status Counts + Per-Currency Totals)
    ws_sum = wb.create_sheet(title="Summary")
    stamp = build_export_stamp(record_count=len(records), filters=filters)

    ws_sum.cell(row=1, column=1, value="Ledgewise Export Summary").font = Font(
        bold=True, size=13
    )
    meta_rows = [
        ("Generated At", stamp["generated_at"]),
        ("App Version", stamp["app_version"]),
        ("Record Count", stamp["record_count"]),
        ("Filters Applied", json.dumps(stamp["filters"]) if stamp["filters"] else "none"),
    ]
    row_ptr = 3
    for label, val in meta_rows:
        ws_sum.cell(row=row_ptr, column=1, value=label).font = _BOLD_FONT
        write_safe_excel_text(ws_sum.cell(row=row_ptr, column=2), str(val))
        row_ptr += 1

    row_ptr += 1
    ws_sum.cell(row=row_ptr, column=1, value="Totals by Currency (Never Mixed)").font = (
        _BOLD_FONT
    )
    row_ptr += 1
    for c_idx, h in enumerate(
        ["Currency", "Invoices", "Subtotal", "Tax", "Total"], start=1
    ):
        cell = ws_sum.cell(row=row_ptr, column=c_idx, value=h)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
    row_ptr += 1

    for ccy in sorted(by_currency):
        b = by_currency[ccy]
        write_safe_excel_text(ws_sum.cell(row=row_ptr, column=1), ccy)
        ws_sum.cell(row=row_ptr, column=2, value=b["count"])
        for c_i, amt in [(3, b["subtotal"]), (4, b["tax"]), (5, b["total"])]:
            c = ws_sum.cell(row=row_ptr, column=c_i, value=float(amt))
            c.number_format = "#,##0.00"
        row_ptr += 1

    row_ptr += 1
    ws_sum.cell(row=row_ptr, column=1, value="Status Breakdown").font = _BOLD_FONT
    row_ptr += 1
    for c_idx, h in enumerate(["Status", "Count"], start=1):
        cell = ws_sum.cell(row=row_ptr, column=c_idx, value=h)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
    row_ptr += 1
    for st in sorted(status_counts):
        write_safe_excel_text(ws_sum.cell(row=row_ptr, column=1), st)
        ws_sum.cell(row=row_ptr, column=2, value=status_counts[st])
        row_ptr += 1

    for sheet in [ws_rec, ws_flags, ws_dec, ws_sum, *([ws_lines] if ws_lines else [])]:
        _autofit_columns(sheet)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_records_csv_bytes(records: list[Record]) -> bytes:
    """Build formula-safe CSV matching the Records sheet."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "record_id",
            "vendor",
            "invoice_number",
            "invoice_date",
            "currency",
            "subtotal",
            "tax",
            "total",
            "status",
            "flag_count",
            "filename",
            "created_at",
        ]
    )
    for rec in records:
        doc = getattr(rec, "document", None)
        writer.writerow(
            [
                str(rec.id),
                neutralize_formula_text(rec.vendor or ""),
                neutralize_formula_text(rec.invoice_number or ""),
                rec.invoice_date.isoformat() if rec.invoice_date else "",
                neutralize_formula_text((rec.currency or "").upper()),
                str(rec.subtotal) if rec.subtotal is not None else "",
                str(rec.tax) if rec.tax is not None else "",
                str(rec.total) if rec.total is not None else "",
                neutralize_formula_text(rec.status),
                len(rec.flags or []),
                neutralize_formula_text(doc.filename if doc else ""),
                rec.created_at.isoformat(timespec="seconds") if rec.created_at else "",
            ]
        )
    return buf.getvalue().encode("utf-8")


def build_records_json_bytes(
    records: list[Record],
    *,
    filters: dict[str, Any] | None = None,
) -> bytes:
    """Build JSON export keeping nested line_items, flags, decisions, and export stamp."""
    stamp = build_export_stamp(record_count=len(records), filters=filters)
    items = []
    for rec in records:
        doc = getattr(rec, "document", None)
        items.append(
            {
                "record_id": str(rec.id),
                "filename": doc.filename if doc else None,
                "vendor": rec.vendor,
                "invoice_number": rec.invoice_number,
                "invoice_date": rec.invoice_date.isoformat()
                if rec.invoice_date
                else None,
                "currency": rec.currency,
                "subtotal": str(rec.subtotal) if rec.subtotal is not None else None,
                "tax": str(rec.tax) if rec.tax is not None else None,
                "total": str(rec.total) if rec.total is not None else None,
                "status": rec.status,
                "flags": list(rec.flags or []),
                "line_items": [
                    {
                        "position": li.position,
                        "description": li.description,
                        "quantity": str(li.quantity)
                        if li.quantity is not None
                        else None,
                        "unit_price": str(li.unit_price)
                        if li.unit_price is not None
                        else None,
                        "amount": str(li.amount) if li.amount is not None else None,
                    }
                    for li in (getattr(rec, "line_items", None) or [])
                ],
                "decisions": [
                    {
                        "action": d.action,
                        "user_id": d.user_id,
                        "user_role": d.user_role,
                        "reason": d.reason,
                        "instruction": d.instruction,
                        "edits": d.edits,
                        "created_at": d.created_at.isoformat()
                        if d.created_at
                        else None,
                    }
                    for d in (getattr(rec, "decisions", None) or [])
                ],
                "created_at": rec.created_at.isoformat() if rec.created_at else None,
            }
        )
    return json.dumps({"stamp": stamp, "records": items}, indent=2).encode("utf-8")
