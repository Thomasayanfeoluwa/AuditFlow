"""Automated tests for Phase 11B PDF, Excel, CSV, JSON, Batch, and background exports."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from app.db.models import (
    AgentStep,
    AuditEvent,
    Batch,
    ConnectorLog,
    Decision,
    Document,
    LineItem,
    Record,
    Review,
)
from app.db.session import SessionLocal
from app.main import app


def _signup_staff(client: TestClient) -> tuple[dict, dict, dict, uuid.UUID]:
    tag = uuid.uuid4().hex[:6]
    adm = client.post(
        "/signup",
        json={
            "company_name": f"ExportsCo-{tag}",
            "name": "Admin",
            "email": f"adm-{tag}@demo.test",
            "password": "Password123!",
        },
    ).json()
    a_hdr = {"Authorization": f"Bearer {adm['access_token']}"}
    comp_id = uuid.UUID(adm["user"]["company_id"])

    for role in ("reviewer", "uploader"):
        client.post(
            "/users",
            headers=a_hdr,
            json={
                "name": role.title(),
                "email": f"{role}-{tag}@demo.test",
                "password": "Password123!",
                "role": role,
            },
        )
    rev_tok = client.post(
        "/signin",
        json={"email": f"reviewer-{tag}@demo.test", "password": "Password123!"},
    ).json()["access_token"]
    up_tok = client.post(
        "/signin",
        json={"email": f"uploader-{tag}@demo.test", "password": "Password123!"},
    ).json()["access_token"]
    return (
        a_hdr,
        {"Authorization": f"Bearer {rev_tok}"},
        {"Authorization": f"Bearer {up_tok}"},
        comp_id,
    )


def _seed_export_fixtures(company_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    with SessionLocal() as db:
        batch = Batch(
            company_id=company_id,
            uploaded_by="adm@demo.test",
            file_count=3,
            status="completed",
        )
        db.add(batch)
        db.flush()

        specs = [
            ("Kora Digital", "INV-USD-1", "USD", "1000.00", "75.00", "1075.00", "approved", True),
            ("=CMD|' /C calc'!A0", "+SUM(A1:A2)", "USD", "200.00", "20.00", "220.00", "auto_approved", True),
            ("Lagos Fiber", "INV-NGN-1", "NGN", "5000.00", "375.00", "5375.00", "approved", False),
            ("@EvilVendor", "-1+1", "USD", "100.00", "0.00", "100.00", "needs_review", True),
        ]
        first_rec_id: uuid.UUID | None = None

        for idx, (vendor, inv_no, ccy, sub, tax, tot, status, in_batch) in enumerate(specs):
            doc = Document(
                company_id=company_id,
                sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                filename=f"doc_{idx}.pdf",
                file_type="pdf",
                size_bytes=512,
                storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
                uploaded_by="adm@demo.test",
                batch_id=batch.id if in_batch else None,
            )
            db.add(doc)
            db.flush()

            rec = Record(
                company_id=company_id,
                document_id=doc.id,
                vendor=vendor,
                invoice_number=inv_no,
                invoice_date=date(2026, 12, 1),
                currency=ccy,
                subtotal=Decimal(sub),
                tax=Decimal(tax),
                total=Decimal(tot),
                status=status,
                flags=(
                    [
                        {
                            "rule_id": "R14",
                            "field": "total",
                            "severity": "hard",
                            "message": "Reader 1 vs Reader 2 mismatch",
                            "reader1_value": "1078.00",
                            "reader2_value": "1075.00",
                            "quote": "Total due 1,075.00",
                        }
                    ]
                    if idx == 0
                    else []
                ),
                reader1_model_id="gemini-3.5-flash-lite",
                reader2_model_id="openai/gpt-oss-120b",
            )
            db.add(rec)
            db.flush()

            if idx == 0:
                first_rec_id = rec.id
                db.add(
                    LineItem(
                        record_id=rec.id,
                        position=1,
                        description="Consulting Services",
                        quantity=Decimal("2"),
                        unit_price=Decimal("500.00"),
                        amount=Decimal("1000.00"),
                    )
                )
                db.add(
                    Review(
                        record_id=rec.id,
                        fields={
                            "total": {"value": "1075.00", "quote": "Total due 1,075.00"}
                        },
                        model_id="openai/gpt-oss-120b",
                        prompt_version="v1",
                    )
                )
                db.add(
                    AgentStep(
                        record_id=rec.id,
                        step_number=1,
                        tool_name="re_read_region",
                        arguments={"page_number": 1},
                        result_summary="Confirmed Total due 1,075.00",
                    )
                )
                db.add(
                    Decision(
                        record_id=rec.id,
                        decision_key=f"dec-{rec.id}",
                        action="approve",
                        reason="Verified quote",
                        user_id="rev@demo.test",
                        user_role="reviewer",
                        record_version=1,
                    )
                )
                db.add(
                    ConnectorLog(
                        record_id=rec.id,
                        connector_name="xero",
                        status="success",
                        attempt=1,
                        response_payload={"external_id": "XERO-INV-101"},
                    )
                )

        db.commit()
        return first_rec_id, batch.id


def test_excel_row_count_matches_db_and_rbac():
    client = TestClient(app)
    _, r_hdr, u_hdr, comp_id = _signup_staff(client)
    _seed_export_fixtures(comp_id)

    # Uploader cannot export
    assert client.get("/records/export.xlsx", headers=u_hdr).status_code == 403
    assert client.get("/records/export.csv", headers=u_hdr).status_code == 403
    assert client.get("/report.pdf", headers=u_hdr).status_code == 403

    # Reviewer exports all 4 records
    res_all = client.get("/records/export.xlsx", headers=r_hdr)
    assert res_all.status_code == 200
    assert "X-Ledgewise-Export-Stamp" in res_all.headers

    wb = load_workbook(io.BytesIO(res_all.content))
    assert set(wb.sheetnames) == {"Records", "Flags", "Decisions", "Summary"}
    assert wb["Records"].max_row - 1 == 4  # Exact match with DB count
    assert wb["Flags"].max_row - 1 == 1
    assert wb["Decisions"].max_row - 1 == 1

    # Filtered export matches DB count (1 NGN record)
    res_ngn = client.get("/records/export.xlsx?currency=NGN", headers=r_hdr)
    assert res_ngn.status_code == 200
    wb_ngn = load_workbook(io.BytesIO(res_ngn.content))
    assert wb_ngn["Records"].max_row - 1 == 1

    # Audit event logged
    with SessionLocal() as db:
        events = db.query(AuditEvent).filter(
            AuditEvent.company_id == comp_id,
            AuditEvent.event_type == "export.downloaded",
        ).all()
        assert len(events) >= 2


def test_formula_injection_neutralized_as_plain_text():
    client = TestClient(app)
    _, r_hdr, _, comp_id = _signup_staff(client)
    _seed_export_fixtures(comp_id)

    # Excel check
    xlsx_res = client.get("/records/export.xlsx", headers=r_hdr)
    assert xlsx_res.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_res.content))
    ws = wb["Records"]

    vendors = [ws.cell(row=r, column=2) for r in range(2, ws.max_row + 1)]
    inv_nums = [ws.cell(row=r, column=3) for r in range(2, ws.max_row + 1)]

    for cell in vendors + inv_nums:
        assert cell.data_type == "s"  # Never "f" formula
        val = str(cell.value or "")
        assert not val.startswith(("=", "+", "-", "@"))

    # CSV check
    csv_res = client.get("/records/export.csv", headers=r_hdr)
    assert csv_res.status_code == 200
    rows = list(csv.DictReader(io.StringIO(csv_res.text)))
    assert len(rows) == 4
    cmd_row = next(r for r in rows if "CMD" in r["vendor"])
    assert cmd_row["vendor"].startswith("'=CMD")
    assert cmd_row["invoice_number"].startswith("'+SUM")


def test_record_pdf_and_report_pdf_totals_match_db():
    client = TestClient(app)
    _, r_hdr, _, comp_id = _signup_staff(client)
    rec_id, _ = _seed_export_fixtures(comp_id)

    pdf_res = client.get(f"/records/{rec_id}/export.pdf", headers=r_hdr)
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    reader = PdfReader(io.BytesIO(pdf_res.content))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)

    assert "Kora Digital" in text
    assert "INV-USD-1" in text
    assert "1075.00" in text
    assert "Total due 1,075.00" in text
    assert "re_read_region" in text
    assert "XERO-INV-101" in text

    rep_res = client.get("/report.pdf", headers=r_hdr)
    assert rep_res.status_code == 200
    rep_reader = PdfReader(io.BytesIO(rep_res.content))
    rep_text = "\n".join(page.extract_text() or "" for page in rep_reader.pages)
    assert "Executive Analytics" in rep_text
    assert "1,295.00" in rep_text  # USD approved total (1075 + 220, never mixed with NGN)
    assert "5,375.00" in rep_text  # NGN approved total


def test_batch_export_and_background_expiring_link():
    client = TestClient(app)
    _, r_hdr, _, comp_id = _signup_staff(client)
    _, batch_id = _seed_export_fixtures(comp_id)

    # Batch export includes ONLY the 2 approved records in the batch (skips needs_review)
    b_xlsx = client.get(f"/batches/{batch_id}/export.xlsx", headers=r_hdr)
    assert b_xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(b_xlsx.content))
    assert wb["Records"].max_row - 1 == 2
    assert "LineItems" in wb.sheetnames

    b_json = client.get(f"/batches/{batch_id}/export.json", headers=r_hdr)
    assert b_json.status_code == 200
    payload = b_json.json()
    assert payload["stamp"]["record_count"] == 2
    assert len(payload["records"]) == 2

    # Background export job + signed expiring link
    job_res = client.post(
        "/exports",
        headers=r_hdr,
        json={"export_type": "xlsx"},
    )
    assert job_res.status_code == 200
    job_data = job_res.json()
    dl_url = job_data["download_url"]

    # Tampered token rejected
    bad_dl = client.get(f"/exports/{job_data['export_id']}/download?token=bad.sig")
    assert bad_dl.status_code == 403

    # Valid signed link downloads completed Excel file
    good_dl = client.get(dl_url)
    assert good_dl.status_code == 200
    wb_bg = load_workbook(io.BytesIO(good_dl.content))
    assert wb_bg["Records"].max_row - 1 == 4
