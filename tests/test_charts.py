"""Automated tests for Phase 11 analytics charts, guards, Word embedding, and Chat tool."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.analytics.charts import generate_all_eligible_charts
from app.auth import Role, User
from app.chat.tools import execute_chat_tool
from app.db.models import Decision, Document, Record, RunEvent
from app.db.session import SessionLocal
from app.main import app


def _signup_staff(client: TestClient) -> tuple[dict, dict, dict, uuid.UUID]:
    tag = uuid.uuid4().hex[:6]
    adm = client.post(
        "/signup",
        json={
            "company_name": f"ChartsCo-{tag}",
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


def _seed_records(
    company_id: uuid.UUID,
    *,
    usd_count: int = 0,
    ngn_count: int = 0,
    flagged_count: int = 0,
    add_decisions_and_runs: bool = False,
) -> list[uuid.UUID]:
    vendors = ["Acme Corp", "Kora Digital", "Zeta Logistics", "Northwind Co"]
    months = [
        date(2026, 8, 15),
        date(2026, 9, 15),
        date(2026, 10, 15),
        date(2026, 11, 15),
    ]
    created_ids: list[uuid.UUID] = []

    with SessionLocal() as db:
        idx = 0
        for ccy, count in [("USD", usd_count), ("NGN", ngn_count)]:
            for i in range(count):
                doc = Document(
                    company_id=company_id,
                    sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    filename=f"inv_{ccy}_{i}.pdf",
                    file_type="pdf",
                    size_bytes=1024,
                    storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
                    uploaded_by="adm@demo.test",
                )
                db.add(doc)
                db.flush()

                sub = Decimal(str(100 + (i % 7) * 50))
                tax = (sub * Decimal("0.10")).quantize(Decimal("0.01"))
                rec = Record(
                    company_id=company_id,
                    document_id=doc.id,
                    vendor=vendors[i % len(vendors)],
                    invoice_number=f"INV-{ccy}-{idx}",
                    invoice_date=months[i % len(months)],
                    currency=ccy,
                    subtotal=sub,
                    tax=tax,
                    total=sub + tax,
                    status="auto_approved" if i % 2 == 0 else "approved",
                    flags=[],
                )
                db.add(rec)
                db.flush()
                created_ids.append(rec.id)

                if add_decisions_and_runs:
                    if i < 12 and ccy == "USD":
                        db.add(
                            Decision(
                                record_id=rec.id,
                                decision_key=f"dec-app-{rec.id}",
                                action="approve",
                                user_id="rev@demo.test",
                                user_role="reviewer",
                                record_version=1,
                            )
                        )
                    if i < 3 and ccy == "USD":
                        db.add(
                            Decision(
                                record_id=rec.id,
                                decision_key=f"dec-mod-{rec.id}",
                                action="modify",
                                edits={"vendor": vendors[i % len(vendors)], "total": "110.00"},
                                user_id="rev@demo.test",
                                user_role="reviewer",
                                record_version=1,
                            )
                        )
                    if idx < 25:
                        now = datetime.now(UTC)
                        db.add(
                            RunEvent(
                                record_id=rec.id,
                                step="extract",
                                status="finished",
                                started_at=now - timedelta(seconds=2),
                                finished_at=now,
                            )
                        )
                idx += 1

        for j in range(flagged_count):
            doc = Document(
                company_id=company_id,
                sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                filename=f"flagged_{j}.pdf",
                file_type="pdf",
                size_bytes=1024,
                storage_path=f"/tmp/{uuid.uuid4().hex}.pdf",
                uploaded_by="adm@demo.test",
            )
            db.add(doc)
            db.flush()
            rec = Record(
                company_id=company_id,
                document_id=doc.id,
                vendor=vendors[j % len(vendors)],
                invoice_number=f"INV-FLG-{j}",
                invoice_date=months[0],
                currency="USD",
                subtotal=Decimal("200.00"),
                tax=Decimal("20.00"),
                total=Decimal("220.00"),
                status="needs_review",
                flags=[
                    {
                        "rule_id": "R14",
                        "field": "total",
                        "severity": "hard",
                        "message": "Reader 1 and Reader 2 disagree on total.",
                    },
                    {
                        "rule_id": "R4",
                        "field": "total",
                        "severity": "hard",
                        "message": "Subtotal + tax mismatch.",
                    },
                ],
            )
            db.add(rec)

        db.commit()
    return created_ids


def test_charts_with_0_records_and_rbac(tmp_path):
    client = TestClient(app)
    _, r_hdr, u_hdr, comp_id = _signup_staff(client)

    # Uploader cannot generate plots
    assert client.post("/plots", headers=u_hdr).status_code == 403

    # Reviewer with 0 records gets 0 charts and plain reasons
    res = client.post("/plots", headers=r_hdr)
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["total_generated"] == 0
    assert body["total_skipped"] == 13
    assert body["currencies_detected"] == []
    assert all(item["reason"] for item in body["skipped"])

    # Catalog endpoint works
    cat_res = client.get("/plots/catalog", headers=u_hdr)
    assert cat_res.status_code == 200
    assert len(cat_res.json()) == 13


def test_charts_with_1_record_shows_plain_reasons(tmp_path):
    client = TestClient(app)
    _, _, _, comp_id = _signup_staff(client)
    _seed_records(comp_id, usd_count=1)

    with SessionLocal() as db:
        res = generate_all_eligible_charts(db, comp_id, output_dir=tmp_path)

    assert res["total_generated"] == 0
    assert res["total_skipped"] == 13
    assert res["currencies_detected"] == ["USD"]
    reasons = {s["chart_key"]: s["reason"] for s in res["skipped"]}
    assert "3 unique vendors" in reasons["spend_by_vendor"]
    assert "3 distinct months" in reasons["spend_over_time"]
    assert "20 approved invoices" in reasons["total_distribution"]
    assert "10 total invoices" in reasons["status_mix"]


def test_charts_with_50_records_separates_currencies(tmp_path, monkeypatch):
    client = TestClient(app)
    _, r_hdr, _, comp_id = _signup_staff(client)
    # 30 USD + 15 NGN + 5 flagged = 50 total records
    _seed_records(
        comp_id,
        usd_count=30,
        ngn_count=15,
        flagged_count=5,
        add_decisions_and_runs=True,
    )

    with SessionLocal() as db:
        res = generate_all_eligible_charts(db, comp_id, output_dir=tmp_path)

    assert res["ok"] is True
    assert res["currencies_detected"] == ["NGN", "USD"]

    generated = res["generated"]
    usd_keys = {g["chart_key"] for g in generated if g["currency"] == "USD"}
    ngn_keys = {g["chart_key"] for g in generated if g["currency"] == "NGN"}
    all_keys = {g["chart_key"] for g in generated if g["currency"] == "ALL"}

    # USD (30 records) satisfies all 7 currency-specific charts
    assert {
        "spend_by_vendor",
        "spend_over_time",
        "subtotal_vs_tax",
        "total_distribution",
        "totals_per_vendor",
        "vendor_by_month",
        "tax_vs_subtotal",
    }.issubset(usd_keys)

    # NGN (15 records) draws vendor/month/boxplot charts, skips 20-record charts
    assert "spend_by_vendor" in ngn_keys
    assert "total_distribution" not in ngn_keys
    assert "tax_vs_subtotal" not in ngn_keys

    # All 6 workspace-wide Quality & System charts rendered
    assert {
        "status_mix",
        "flags_by_rule",
        "corrections_by_field",
        "reader_disagreement",
        "time_to_approval",
        "stage_latency",
    }.issubset(all_keys)

    # Every generated chart has a valid PNG file + base64 payload + proper title
    for g in generated:
        assert Path(g["file_path"]).exists()
        assert g["base64_image"].startswith("data:image/png;base64,")
        assert "records," in g["title"]
        if g["currency"] != "ALL":
            assert g["currency"] in g["title"]

    # Verify Word Export embeds charts
    monkeypatch.chdir(tmp_path)
    docx_res = client.post("/export/docx", headers=r_hdr)
    assert docx_res.status_code == 200
    doc = DocxDocument(io.BytesIO(docx_res.content))
    assert len(doc.inline_shapes) > 0

    # Verify Chat generate_chart tool works for Reviewer and blocks Uploader
    rev_user = User(
        id=str(uuid.uuid4()),
        company_id=str(comp_id),
        email="rev@demo.test",
        name="Reviewer",
        role=Role.reviewer,
    )
    up_user = User(
        id=str(uuid.uuid4()),
        company_id=str(comp_id),
        email="up@demo.test",
        name="Uploader",
        role=Role.uploader,
    )
    with SessionLocal() as db:
        up_out = execute_chat_tool(
            db,
            user=up_user,
            thread_id=None,
            tool_name="generate_chart",
            arguments={"chart_type": "spend_by_vendor"},
        )
        assert up_out["status"] == "forbidden"

        rev_out = execute_chat_tool(
            db,
            user=rev_user,
            thread_id=None,
            tool_name="generate_chart",
            arguments={"chart_type": "spend_by_vendor", "currency": "USD"},
        )
        assert rev_out["status"] == "ok"
        assert rev_out["total_generated"] == 1
        assert rev_out["generated"][0]["currency"] == "USD"
        assert rev_out["generated"][0]["base64_image"].startswith(
            "data:image/png;base64,"
        )
