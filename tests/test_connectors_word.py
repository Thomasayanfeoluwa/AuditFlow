"""Tests for Word export report connector in app/connectors/word.py."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from docx import Document as DocxDocument

from app.connectors.word import export_word_report, verify_word_template
from app.db.models import Company, CompanyConnector, Document, Record
from app.db.session import SessionLocal


def _seed_multi_currency_company() -> uuid.UUID:
    with SessionLocal() as db:
        comp = Company(name=f"WordTest-{uuid.uuid4().hex[:8]}")
        db.add(comp)
        db.flush()

        for idx, (vendor, ccy, total) in enumerate(
            [
                ("Acme US", "USD", Decimal("120.00")),
                ("Kora NG", "NGN", Decimal("5000.00")),
            ],
            start=1,
        ):
            doc = Document(
                company_id=comp.id,
                sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                filename=f"doc_{idx}.pdf",
                file_type="pdf",
                mime_type="application/pdf",
                size_bytes=500,
                storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
                uploaded_by="acct@example.com",
            )
            db.add(doc)
            db.flush()
            db.add(
                Record(
                    document_id=doc.id,
                    company_id=comp.id,
                    vendor=vendor,
                    invoice_number=f"INV-{idx}",
                    invoice_date=date(2026, 11, 20),
                    currency=ccy,
                    subtotal=total,
                    tax=Decimal("0.00"),
                    total=total,
                    status="approved",
                )
            )
        db.commit()
        return comp.id


def test_word_report_separates_currencies_and_embeds_chart(tmp_path: Path):
    comp_id = _seed_multi_currency_company()
    out_docx = tmp_path / "monthly_report.docx"

    # Minimal valid 1x1 PNG so python-docx embeds a real image
    png_path = tmp_path / "chart.png"
    from PIL import Image

    Image.new("RGB", (40, 20), color=(30, 120, 200)).save(png_path)

    with SessionLocal() as db:
        res = export_word_report(
            db,
            company_id=comp_id,
            output_path=out_docx,
            chart_paths=[png_path],
            fast_retry_for_tests=True,
        )
        assert res.ok is True
        assert res.status == "success"
        assert res.response_payload["record_count"] == 2
        assert res.response_payload["charts_embedded"] == 1

    parsed = DocxDocument(str(out_docx))
    full_text = "\n".join(p.text for p in parsed.paragraphs)
    assert "Ledgewise" in full_text
    # Table 1 = KPI, Table 2 = Currency Totals (USD & NGN separate), Table 3 = Items
    assert len(parsed.tables) == 3
    ccy_rows = [
        [c.text for c in r.cells] for r in parsed.tables[1].rows[1:]
    ]
    currencies = [r[0] for r in ccy_rows]
    assert currencies == ["NGN", "USD"]


def test_word_report_uses_custom_template_and_verifies(tmp_path: Path):
    comp_id = _seed_multi_currency_company()
    tpl = tmp_path / "letterhead.docx"
    tpl_doc = DocxDocument()
    tpl_doc.add_paragraph("CONFIDENTIAL COMPANY LETTERHEAD")
    tpl_doc.save(str(tpl))

    with SessionLocal() as db:
        db.add(
            CompanyConnector(
                company_id=comp_id,
                connector_type="word",
                enabled=True,
                config={"template_path": str(tpl)},
            )
        )
        db.commit()

        out_docx = tmp_path / "with_template.docx"
        res = export_word_report(
            db,
            company_id=comp_id,
            output_path=out_docx,
            fast_retry_for_tests=True,
        )
        assert res.ok is True

    parsed = DocxDocument(str(out_docx))
    assert any("CONFIDENTIAL COMPANY LETTERHEAD" in p.text for p in parsed.paragraphs)
    assert verify_word_template(str(tpl))["ok"] is True
    assert verify_word_template(str(tmp_path / "missing.docx"))["ok"] is False
