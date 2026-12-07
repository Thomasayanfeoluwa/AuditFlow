"""Tests for Creator-only /creator/overview endpoint (metadata only, zero invoice leakage)."""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.intake.router as intake_router_mod
from app.config import settings
from app.db.session import SessionLocal
from app.main import app


@pytest.fixture(scope="module", autouse=True)
def db_reachable():
    try:
        db = SessionLocal()
        db.execute(select(1))
        db.close()
    except Exception as exc:
        pytest.skip(f"DB not reachable: {exc}")


@pytest.fixture
def client():
    return TestClient(app)


def test_creator_overview_blocks_non_creators_and_never_leaks_invoices(
    client, monkeypatch
):
    monkeypatch.setattr(intake_router_mod, "run_pipeline", lambda _rid: None)

    # 1. Sign up a regular company + upload a secret vendor invoice
    tag = uuid.uuid4().hex[:6]
    reg = client.post(
        "/signup",
        json={
            "company_name": f"Visitor Co {tag}",
            "name": "Visitor Admin",
            "email": f"vadmin-{tag}@visitor.demo",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 200
    v_hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    secret_vendor = f"SecretVendor-{tag}"
    ing = client.post(
        "/ingest",
        headers=v_hdr,
        files={
            "file": (
                f"secret-{tag}.txt",
                f"Vendor: {secret_vendor}\nTotal: 999.00 USD\n".encode(),
                "text/plain",
            )
        },
    )
    assert ing.status_code == 200
    visitor_rid = ing.json()["record_id"]

    # 2. Start a sandbox workspace
    sb = client.post("/sandbox")
    assert sb.status_code == 200
    sb_hdr = {"Authorization": f"Bearer {sb.json()['access_token']}"}

    # 3. Regular Admin and Sandbox Admin MUST receive 403
    assert client.get("/creator/overview", headers=v_hdr).status_code == 403
    assert client.get("/creator/overview", headers=sb_hdr).status_code == 403
    assert client.get("/creator/overview").status_code == 401

    # 4. Creator receives full metadata summary with ZERO invoice details
    c_tok = client.post(
        "/signin",
        json={"email": settings.creator_email, "password": settings.creator_password},
    ).json()["access_token"]
    c_hdr = {"Authorization": f"Bearer {c_tok}"}

    ov = client.get("/creator/overview", headers=c_hdr)
    assert ov.status_code == 200, ov.text
    payload = ov.json()

    assert payload["summary"]["registered_companies"] >= 1
    assert payload["summary"]["sandbox_workspaces"] >= 1

    raw_text = json.dumps(payload)
    assert secret_vendor not in raw_text
    assert f"secret-{tag}.txt" not in raw_text
    assert "password_hash" not in raw_text

    matched = [w for w in payload["workspaces"] if w["name"] == f"Visitor Co {tag}"]
    assert len(matched) == 1
    assert matched[0]["workspace_type"] == "registered"
    assert matched[0]["usage_count"] == 1
    assert matched[0]["record_count"] == 1
    assert matched[0]["users"][0]["email"] == f"vadmin-{tag}@visitor.demo"

    # 5. Creator's own /records stays completely isolated from Visitor Co's invoice
    creator_records = client.get("/records", headers=c_hdr).json()["items"]
    assert all(r["id"] != visitor_rid for r in creator_records)
