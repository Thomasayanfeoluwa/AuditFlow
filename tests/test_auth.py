"""Authentication and role-based access control tests."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.session import SessionLocal
from app.main import app


@pytest.fixture(scope="module", autouse=True)
def db_reachable():
    try:
        db = SessionLocal()
        db.execute(select(1))
        db.close()
    except Exception as e:
        pytest.skip(f"DB not reachable: {e}")


@pytest.fixture
def client():
    return TestClient(app)


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/signin", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_signin_valid_users_and_me(client):
    for email, pw, expected_role in [
        ("amara@auditflow.demo", "admin123", "admin"),
        ("daniel@auditflow.demo", "reviewer123", "reviewer"),
        ("grace@auditflow.demo", "uploader123", "uploader"),
    ]:
        resp = client.post("/signin", json={"email": email, "password": pw})
        assert resp.status_code == 200
        body = resp.json()
        assert body["token_type"] == "bearer"
        assert body["user"]["role"] == expected_role

        me = client.get(
            "/me", headers={"Authorization": f"Bearer {body['access_token']}"}
        )
        assert me.status_code == 200
        assert me.json()["email"] == email
        assert me.json()["role"] == expected_role


def test_signin_invalid_credentials_rejected(client):
    r1 = client.post(
        "/signin",
        json={"email": "amara@auditflow.demo", "password": "wrong-password"},
    )
    assert r1.status_code == 401

    r2 = client.post(
        "/signin",
        json={"email": "nobody@auditflow.demo", "password": "admin123"},
    )
    assert r2.status_code == 401


def test_me_requires_valid_token(client):
    assert client.get("/me").status_code == 401
    assert (
        client.get("/me", headers={"Authorization": "Bearer fake.token.here"}).status_code
        == 401
    )


def test_role_based_access_control(client):
    uploader_tok = _login(client, "grace@auditflow.demo", "uploader123")
    reviewer_tok = _login(client, "daniel@auditflow.demo", "reviewer123")
    admin_tok = _login(client, "amara@auditflow.demo", "admin123")

    u_hdr = {"Authorization": f"Bearer {uploader_tok}"}
    r_hdr = {"Authorization": f"Bearer {reviewer_tok}"}
    a_hdr = {"Authorization": f"Bearer {admin_tok}"}

    # Unauthenticated requests blocked on protected routes
    assert client.get("/records").status_code == 401
    assert client.get("/pipeline/overview").status_code == 401
    assert client.get("/audit").status_code == 401
    assert client.get("/users").status_code == 401

    # Uploader allowed on /records, blocked from /pipeline/overview, /audit, /users
    assert client.get("/records", headers=u_hdr).status_code == 200
    assert client.get("/pipeline/overview", headers=u_hdr).status_code == 403
    assert client.get("/audit", headers=u_hdr).status_code == 403
    assert client.get("/users", headers=u_hdr).status_code == 403

    # Uploader cannot submit a decision
    fake_id = str(uuid.uuid4())
    dec_resp = client.post(
        f"/records/{fake_id}/decision",
        headers=u_hdr,
        json={"action": "approve", "record_version": 1},
    )
    assert dec_resp.status_code == 403

    # Reviewer allowed on /records and /pipeline/overview, blocked from /audit and /users
    assert client.get("/records", headers=r_hdr).status_code == 200
    assert client.get("/pipeline/overview", headers=r_hdr).status_code == 200
    assert client.get("/audit", headers=r_hdr).status_code == 403
    assert client.get("/users", headers=r_hdr).status_code == 403

    # Admin allowed everywhere
    assert client.get("/records", headers=a_hdr).status_code == 200
    assert client.get("/pipeline/overview", headers=a_hdr).status_code == 200
    assert client.get("/audit", headers=a_hdr).status_code == 200
    assert client.get("/users", headers=a_hdr).status_code == 200
