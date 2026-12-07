"""Tests for Excel connector in app/connectors/excel.py."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

import app.connectors.excel as excel_mod
from app.connectors.excel import send_to_excel, verify_excel_workbook
from app.db.models import Company, CompanyConnector, Document, Record
from app.db.session import SessionLocal


def _seed_excel_record(
    workbook_path: Path,
    *,
    status: str = "approved",
    vendor: str = "Lagos Freight Ltd",
) -> uuid.UUID:
    with SessionLocal() as db:
        comp = Company(name=f"ExcelTest-{uuid.uuid4().hex[:8]}")
        db.add(comp)
        db.flush()

        db.add(
            CompanyConnector(
                company_id=comp.id,
                connector_type="excel",
                enabled=True,
                config={"workbook_path": str(workbook_path)},
            )
        )

        doc = Document(
            company_id=comp.id,
            sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            filename="freight.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=750,
            storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
            uploaded_by="finance@example.com",
        )
        db.add(doc)
        db.flush()

        rec = Record(
            document_id=doc.id,
            company_id=comp.id,
            vendor=vendor,
            invoice_number="INV-501",
            invoice_date=date(2026, 11, 25),
            currency="NGN",
            subtotal=Decimal("5000.00"),
            tax=Decimal("375.00"),
            total=Decimal("5375.00"),
            status=status,
        )
        db.add(rec)
        db.commit()
        return rec.id


def test_excel_appends_row_preserves_types_and_is_idempotent(tmp_path: Path):
    xlsx = tmp_path / "invoices.xlsx"
    rec_id = _seed_excel_record(xlsx, status="approved")

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res1 = send_to_excel(db, rec, fast_retry_for_tests=True)
        assert res1.ok is True
        assert res1.status == "success"

        # Second call skips via ConnectorLog idempotency
        res2 = send_to_excel(db, rec, fast_retry_for_tests=True)
        assert res2.status == "skipped"

    wb = load_workbook(xlsx)
    ws = wb["Invoices"]
    assert ws.max_row == 2
    assert ws.cell(row=2, column=1).value == str(rec_id)
    assert ws.cell(row=2, column=2).value == "Lagos Freight Ltd"
    assert ws.cell(row=2, column=8).value == 5375.0


def test_excel_formula_injection_stored_as_plain_text(tmp_path: Path):
    xlsx = tmp_path / "safe.xlsx"
    rec_id = _seed_excel_record(xlsx, vendor="=SUM(1,2)")

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = send_to_excel(db, rec, fast_retry_for_tests=True)
        assert res.ok is True

    wb = load_workbook(xlsx)
    ws = wb["Invoices"]
    vendor_cell = ws.cell(row=2, column=2)
    assert vendor_cell.data_type == "s"
    assert vendor_cell.value == "'=SUM(1,2)"


def test_excel_retries_windows_file_lock_and_logs_failure(tmp_path: Path, monkeypatch):
    xlsx = tmp_path / "locked.xlsx"
    rec_id = _seed_excel_record(xlsx, status="auto_approved")

    def _locked_save(self, _filename):
        raise PermissionError("WinError 32: file is open in Excel")

    # Seed file first so load_workbook succeeds and save() raises PermissionError
    xlsx.touch()
    from openpyxl import Workbook

    Workbook().save(xlsx)
    monkeypatch.setattr("openpyxl.workbook.workbook.Workbook.save", _locked_save)

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = send_to_excel(db, rec, fast_retry_for_tests=True)
        assert res.ok is False
        assert res.status == "failed"
        assert res.attempts == 3
        assert "locked" in (res.error_message or "").lower()

        db.refresh(rec)
        assert rec.status == "auto_approved"


def test_excel_verify_helper(tmp_path: Path):
    xlsx = tmp_path / "new_dir" / "invoices.xlsx"
    res = verify_excel_workbook(str(xlsx))
    assert res["ok"] is True
    assert excel_mod.safe_excel_text("@cmd") == "'@cmd"
