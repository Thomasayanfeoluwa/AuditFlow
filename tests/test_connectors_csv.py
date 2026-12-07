"""Tests for CSV connector in app/connectors/csv.py."""

from __future__ import annotations

import csv
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.connectors.csv import records_to_csv_text, safe_csv_cell, send_to_csv
from app.db.models import Company, Document, Record
from app.db.session import SessionLocal


def _seed_csv_record(
    *,
    status: str = "approved",
    vendor: str = "Delta Traders",
) -> uuid.UUID:
    with SessionLocal() as db:
        comp = Company(name=f"CsvTest-{uuid.uuid4().hex[:8]}")
        db.add(comp)
        db.flush()

        doc = Document(
            company_id=comp.id,
            sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            filename="delta.pdf",
            file_type="pdf",
            mime_type="application/pdf",
            size_bytes=420,
            storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
            uploaded_by="clerk@example.com",
        )
        db.add(doc)
        db.flush()

        rec = Record(
            document_id=doc.id,
            company_id=comp.id,
            vendor=vendor,
            invoice_number="INV-77",
            invoice_date=date(2026, 11, 28),
            currency="EUR",
            subtotal=Decimal("300.00"),
            tax=Decimal("60.00"),
            total=Decimal("360.00"),
            status=status,
        )
        db.add(rec)
        db.commit()
        return rec.id


def test_csv_appends_idempotently_and_sanitizes_formulas(tmp_path: Path):
    csv_file = tmp_path / "approved.csv"
    rec_id = _seed_csv_record(status="approved", vendor="=cmd|'/C calc'!A0")

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res1 = send_to_csv(db, rec, csv_path=csv_file, fast_retry_for_tests=True)
        assert res1.ok is True
        assert res1.status == "success"

        res2 = send_to_csv(db, rec, csv_path=csv_file, fast_retry_for_tests=True)
        assert res2.status == "skipped"

        text_dump = records_to_csv_text([rec])
        assert "'=cmd|'/C calc'!A0" in text_dump

    with csv_file.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 2
    assert rows[0][0] == "record_id"
    assert rows[1][1] == "'=cmd|'/C calc'!A0"
    assert safe_csv_cell("+1+1") == "'+1+1"


def test_csv_blocks_unapproved_record(tmp_path: Path):
    csv_file = tmp_path / "blocked.csv"
    rec_id = _seed_csv_record(status="needs_review")

    with SessionLocal() as db:
        rec = db.get(Record, rec_id)
        res = send_to_csv(db, rec, csv_path=csv_file)
        assert res.ok is False
        assert not csv_file.exists()
