"""Excel (.xlsx) workbook connector using openpyxl.

Features:
  - Appends approved invoices to an "Invoices" sheet, keyed by `record_id`.
  - Neutralizes spreadsheet formula injection (=, +, -, @) as plain text.
  - Converts Windows file-lock PermissionError into TransientConnectorError so
    `deliver_with_guardrails()` retries and logs cleanly if Excel is open.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.base import (
    ConnectorResult,
    PermanentConnectorError,
    TransientConnectorError,
    deliver_with_guardrails,
    get_company_connector,
    record_to_payload,
)
from app.db.models import Company, Record

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_HEADERS = [
    "Record ID",
    "Vendor",
    "Invoice Number",
    "Invoice Date",
    "Currency",
    "Subtotal",
    "Tax",
    "Total",
    "Status",
    "Filename",
    "Recorded At",
]


def safe_excel_text(value: Any) -> str:
    """Neutralize leading formula characters so Excel treats text as plain text."""
    text = str(value or "").strip()
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def _parse_number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(Decimal(str(value)))
    except Exception:
        return None


def _parse_date(value: Any) -> date | str | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except Exception:
        return str(value)


def resolve_excel_path(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, str]:
    """Return `(enabled, workbook_path)` respecting company isolation."""
    if company_id is not None:
        enabled, cfg = get_company_connector(db, company_id, "excel")
        path = str(cfg.get("workbook_path") or "").strip()
        if enabled and not path:
            path = settings.excel_path.strip() or "output/invoices.xlsx"
        if enabled or cfg:
            return enabled, path

        company = db.get(Company, company_id)
        if company is not None and company.is_creator and settings.excel_path:
            return True, settings.excel_path.strip()
        return False, ""

    return False, ""


def append_record_to_workbook(
    workbook_path: str | Path,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Append one invoice row to `workbook_path`, keyed by `record_id`."""
    raw_path = str(workbook_path or "").strip()
    if not raw_path:
        raise PermanentConnectorError("Excel workbook_path is empty.")

    path = Path(raw_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PermanentConnectorError(
            f"Cannot create directory for Excel workbook: {exc}"
        ) from exc

    try:
        if path.exists():
            wb = load_workbook(path)
            if "Invoices" in wb.sheetnames:
                ws = wb["Invoices"]
            else:
                ws = wb.create_sheet(title="Invoices")
                ws.append(_HEADERS)
        else:
            wb = Workbook()
            ws = wb.active
            ws.title = "Invoices"
            ws.append(_HEADERS)
            for col_idx in range(1, len(_HEADERS) + 1):
                ws.cell(row=1, column=col_idx).font = Font(bold=True)

        record_id = str(payload.get("record_id") or "")
        existing_ids = {
            str(ws.cell(row=r, column=1).value or "")
            for r in range(2, ws.max_row + 1)
        }
        if record_id and record_id in existing_ids:
            return {
                "workbook_path": str(path),
                "already_in_sheet": True,
                "row_count": ws.max_row - 1,
            }

        row_idx = ws.max_row + 1
        values: list[tuple[Any, str | None]] = [
            (record_id, "s"),
            (safe_excel_text(payload.get("vendor") or ""), "s"),
            (safe_excel_text(payload.get("invoice_number") or ""), "s"),
            (_parse_date(payload.get("invoice_date")), None),
            (safe_excel_text(payload.get("currency") or ""), "s"),
            (_parse_number(payload.get("subtotal")), None),
            (_parse_number(payload.get("tax")), None),
            (_parse_number(payload.get("total")), None),
            (safe_excel_text(payload.get("status") or ""), "s"),
            (safe_excel_text(payload.get("filename") or ""), "s"),
            (datetime.now(UTC).isoformat(timespec="seconds"), "s"),
        ]

        for col_idx, (val, force_type) in enumerate(values, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            if force_type == "s":
                cell.data_type = "s"
                cell.number_format = "@"
            elif isinstance(val, float):
                cell.number_format = "#,##0.00"
            elif isinstance(val, date):
                cell.number_format = "yyyy-mm-dd"

        wb.save(path)
        return {
            "workbook_path": str(path),
            "row_number": row_idx,
            "external_id": f"{path.name}#row-{row_idx}",
        }
    except PermissionError as exc:
        raise TransientConnectorError(
            f"Excel workbook '{path}' is locked (close it in Excel and retry)."
        ) from exc
    except OSError as exc:
        raise TransientConnectorError(
            f"Temporary file error writing Excel workbook '{path}': {exc}"
        ) from exc


def send_to_excel(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
) -> ConnectorResult:
    """Append an approved invoice to the configured Excel workbook."""
    enabled, workbook_path = resolve_excel_path(db, record.company_id)
    if not enabled:
        return ConnectorResult(
            ok=True,
            status="skipped",
            connector_name="excel",
            response_payload={"reason": "connector_disabled"},
        )

    if not workbook_path:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="excel",
            error_message="Excel connector is enabled but workbook_path is missing.",
        )

    payload = record_to_payload(record)
    return deliver_with_guardrails(
        db,
        connector_name="excel",
        record=record,
        request_payload=payload,
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=lambda p: append_record_to_workbook(workbook_path, p),
    )


def verify_excel_workbook(workbook_path: str) -> dict[str, Any]:
    """Verify the workbook path is writable from Settings -> Test."""
    raw = (workbook_path or "").strip()
    if not raw:
        return {"ok": False, "message": "Excel workbook_path is missing."}

    path = Path(raw)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            wb = load_workbook(path)
            wb.save(path)
            return {
                "ok": True,
                "message": f"Excel workbook '{path}' is accessible and writable.",
            }
        return {
            "ok": True,
            "message": f"Excel directory '{path.parent}' is ready; '{path.name}' will be created on first approved invoice.",
        }
    except PermissionError:
        return {
            "ok": False,
            "message": f"Excel file '{path}' is currently open/locked. Close it in Excel first.",
        }
    except Exception as exc:
        return {"ok": False, "message": f"Excel path check failed: {exc}"}
