"""CSV connector and formula-safe serializer.

Appends approved invoice records to a CSV file keyed by `record_id`, and
provides an in-memory `records_to_csv_text()` helper for clean flat exports.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.connectors.base import (
    ConnectorResult,
    PermanentConnectorError,
    TransientConnectorError,
    deliver_with_guardrails,
    record_to_payload,
)
from app.db.models import Record

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_CSV_HEADERS = [
    "record_id",
    "vendor",
    "invoice_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax",
    "total",
    "status",
    "filename",
    "recorded_at",
]


def safe_csv_cell(value: Any) -> str:
    """Neutralize leading spreadsheet formula characters on untrusted cells."""
    text = str(value or "").strip()
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def _payload_to_csv_row(payload: dict[str, Any]) -> list[str]:
    return [
        str(payload.get("record_id") or ""),
        safe_csv_cell(payload.get("vendor") or ""),
        safe_csv_cell(payload.get("invoice_number") or ""),
        str(payload.get("invoice_date") or ""),
        safe_csv_cell(payload.get("currency") or ""),
        str(payload.get("subtotal") or ""),
        str(payload.get("tax") or ""),
        str(payload.get("total") or ""),
        safe_csv_cell(payload.get("status") or ""),
        safe_csv_cell(payload.get("filename") or ""),
        datetime.now(UTC).isoformat(timespec="seconds"),
    ]


def append_record_to_csv(
    csv_path: str | Path,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Append one invoice row to `csv_path`, keyed by `record_id`."""
    raw_path = str(csv_path or "").strip()
    if not raw_path:
        raise PermanentConnectorError("CSV output path is empty.")

    path = Path(raw_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PermanentConnectorError(
            f"Cannot create directory for CSV file: {exc}"
        ) from exc

    record_id = str(payload.get("record_id") or "")
    try:
        existing_ids: set[str] = set()
        needs_header = not path.exists() or path.stat().st_size == 0

        if not needs_header:
            with path.open("r", encoding="utf-8", newline="") as f:
                reader = csv.reader(f)
                for idx, row in enumerate(reader):
                    if idx == 0 or not row:
                        continue
                    existing_ids.add(row[0])

        if record_id and record_id in existing_ids:
            return {
                "csv_path": str(path),
                "already_in_csv": True,
            }

        with path.open("a", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            if needs_header:
                writer.writerow(_CSV_HEADERS)
            writer.writerow(_payload_to_csv_row(payload))

        return {
            "csv_path": str(path),
            "external_id": f"{path.name}:{record_id}",
        }
    except PermissionError as exc:
        raise TransientConnectorError(
            f"CSV file '{path}' is locked: {exc}"
        ) from exc
    except OSError as exc:
        raise TransientConnectorError(
            f"Temporary file error writing CSV '{path}': {exc}"
        ) from exc


def send_to_csv(
    db: Session,
    record: Record,
    *,
    csv_path: str | Path,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
) -> ConnectorResult:
    """Append an approved invoice to a CSV file with full guardrails."""
    payload = record_to_payload(record)
    return deliver_with_guardrails(
        db,
        connector_name="csv",
        record=record,
        request_payload=payload,
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=lambda p: append_record_to_csv(csv_path, p),
    )


def records_to_csv_text(records: list[Record]) -> str:
    """Serialize a list of Record objects into formula-safe CSV text."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(_CSV_HEADERS)
    for rec in records:
        writer.writerow(_payload_to_csv_row(record_to_payload(rec)))
    return buf.getvalue()
