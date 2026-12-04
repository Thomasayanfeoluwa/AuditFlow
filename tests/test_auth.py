"""Authentication, company sign-up, team creation, and RBAC tests."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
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


def _signup_company(client: TestClient, tag: str) -> tuple[str, str]:
    email = f"admin-{tag}-{uuid.uuid4().hex[:6]}@company.demo"
    resp = client.post(
        "/signup",
        json={
            "company_name": f"Test Co {tag}",
            "name": f"Admin {tag}",
            "email": email,
            "password": "Password123!",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"], email


def test_signup_signin_and_validation(client):
    bad_email = client.post(
        "/signup",
        json={
            "company_name": "Bad Co",
            "name": "Test",
            "email": "not-an-email",
            "password": "Password123!",
        },
    )
    assert bad_email.status_code == 400

    short_pw = client.post(
        "/signup",
        json={
            "company_name": "Bad Co",
            "name": "Test",
            "email": f"ok-{uuid.uuid4().hex[:6]}@demo.com",
            "password": "123",
        },
    )
    assert short_pw.status_code == 400

    token, email = _signup_company(client, "alpha")
    me = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == email
    assert me.json()["role"] == "admin"
    assert me.json()["usage"]["is_unrestricted"] is False
    assert me.json()["usage"]["usage_limit"] == 3

    # Sign in with wrong password fails
    bad_login = client.post(
        "/signin", json={"email": email, "password": "wrong-password"}
    )
    assert bad_login.status_code == 401

    # Sign in with valid credentials succeeds
    ok_login = client.post(
        "/signin", json={"email": email, "password": "Password123!"}
    )
    assert ok_login.status_code == 200


def test_creator_account_is_unrestricted(client):
    resp = client.post(
        "/signin",
        json={
            "email": settings.creator_email,
            "password": settings.creator_password,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["user"]["is_creator"] is True
    assert body["user"]["role"] == "admin"
    assert body["usage"]["is_unrestricted"] is True


def test_sandbox_creates_isolated_workspace(client):
    r1 = client.post("/sandbox")
    r2 = client.post("/sandbox")
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["user"]["company_id"] != r2.json()["user"]["company_id"]
    assert r1.json()["usage"]["usage_limit"] == 3


def test_admin_creates_team_and_enforces_hierarchy(client):
    admin_tok, _ = _signup_company(client, "hier")
    a_hdr = {"Authorization": f"Bearer {admin_tok}"}

    rev_email = f"rev-{uuid.uuid4().hex[:6]}@company.demo"
    up_email = f"up-{uuid.uuid4().hex[:6]}@company.demo"

    r_rev = client.post(
        "/users",
        headers=a_hdr,
        json={
            "name": "Daniel Reviewer",
            "email": rev_email,
            "password": "Password123!",
            "role": "reviewer",
        },
    )
    assert r_rev.status_code == 200, r_rev.text

    r_up = client.post(
        "/users",
        headers=a_hdr,
        json={
            "name": "Grace Uploader",
            "email": up_email,
            "password": "Password123!",
            "role": "uploader",
        },
    )
    assert r_up.status_code == 200, r_up.text

    rev_tok = client.post(
        "/signin", json={"email": rev_email, "password": "Password123!"}
    ).json()["access_token"]
    up_tok = client.post(
        "/signin", json={"email": up_email, "password": "Password123!"}
    ).json()["access_token"]

    r_hdr = {"Authorization": f"Bearer {rev_tok}"}
    u_hdr = {"Authorization": f"Bearer {up_tok}"}

    # Unauthenticated blocked
    assert client.get("/me").status_code == 401
    assert client.get("/records").status_code == 401

    # Uploader permissions
    assert client.get("/records", headers=u_hdr).status_code == 200
    assert client.get("/pipeline/overview", headers=u_hdr).status_code == 403
    assert client.get("/audit", headers=u_hdr).status_code == 403
    assert client.get("/users", headers=u_hdr).status_code == 403
    assert client.get("/connectors", headers=u_hdr).status_code == 403
    assert (
        client.post(
            f"/records/{uuid.uuid4()}/decision",
            headers=u_hdr,
            json={"action": "approve", "record_version": 1},
        ).status_code
        == 403
    )

    # Reviewer permissions (higher than uploader, lower than admin)
    assert client.get("/records", headers=r_hdr).status_code == 200
    assert client.get("/pipeline/overview", headers=r_hdr).status_code == 200
    assert client.get("/audit", headers=r_hdr).status_code == 403
    assert client.get("/users", headers=r_hdr).status_code == 403
    assert client.get("/connectors", headers=r_hdr).status_code == 403

    # Admin permissions
    assert client.get("/users", headers=a_hdr).status_code == 200
    assert len(client.get("/users", headers=a_hdr).json()) == 3
    assert client.get("/audit", headers=a_hdr).status_code == 200
    assert client.get("/connectors", headers=a_hdr).status_code == 200
