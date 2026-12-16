"""Tests for exact 18-connector catalog, Composio-only checks, options dropdowns, and assistant gating."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import httpx
from fastapi.testclient import TestClient

from app.auth import Role, User
from app.chat.pending_actions import cancel_pending_action, confirm_pending_action
from app.chat.tools import execute_chat_tool
from app.connectors.base import ConnectorResult
from app.connectors.options import fetch_connector_options
from app.db.models import CompanyConnector, Document, Record
from app.db.session import SessionLocal
from app.main import app


def _signup_staff(client: TestClient) -> tuple[dict, dict, dict, uuid.UUID]:
    tag = uuid.uuid4().hex[:6]
    adm = client.post(
        "/signup",
        json={
            "company_name": f"OptConn-{tag}",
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
        "/signin", json={"email": f"reviewer-{tag}@demo.test", "password": "Password123!"}
    ).json()["access_token"]
    up_tok = client.post(
        "/signin", json={"email": f"uploader-{tag}@demo.test", "password": "Password123!"}
    ).json()["access_token"]
    return (
        a_hdr,
        {"Authorization": f"Bearer {rev_tok}"},
        {"Authorization": f"Bearer {up_tok}"},
        comp_id,
    )


def _seed_composio_connector(
    company_id: uuid.UUID, provider: str, extra: dict | None = None
) -> None:
    with SessionLocal() as db:
        row = CompanyConnector(
            company_id=company_id,
            connector_type=provider,
            enabled=True,
            config={
                "auth_method": "composio",
                "composio_provider": provider,
                "composio_user_id": f"company:{company_id}",
                "auth_config_id": f"ac_{provider}_test",
                "connected_account_id": f"ca_{provider}_test",
                "composio_status": "ACTIVE",
                **(extra or {}),
            },
        )
        db.add(row)
        db.commit()


def test_exact_18_connectors_and_no_legacy_entries():
    client = TestClient(app)
    a_hdr, _, _, _ = _signup_staff(client)
    res = client.get("/connectors", headers=a_hdr)
    assert res.status_code == 200
    types = [c["connector_type"] for c in res.json()]
    assert len(types) == 18
    assert set(types) == {
        "gmail",
        "notion",
        "slack",
        "sheets",
        "dropbox",
        "quickbooks",
        "outlook",
        "onedrive",
        "zoho_books",
        "google_drive",
        "box",
        "freshbooks",
        "teams",
        "airtable",
        "xero",
        "zoho_mail",
        "excel",
        "word",
    }
    assert "microsoft" not in types
    assert "inbound_email" not in types
    assert "sharepoint" not in types


def test_composio_status_exposes_booleans_only_and_put_blocks_raw_secrets(monkeypatch):
    client = TestClient(app)
    a_hdr, _, _, _ = _signup_staff(client)

    monkeypatch.setattr("app.connectors.routes.settings.composio_api_key", "cmp_secret_123")
    monkeypatch.setattr(
        "app.connectors.composio_client.settings.composio_auth_config_slack",
        "ac_secret_slack_999",
    )

    status_res = client.get("/connectors/composio/status", headers=a_hdr)
    assert status_res.status_code == 200
    body_text = status_res.text
    assert "cmp_secret_123" not in body_text
    assert "ac_secret_slack_999" not in body_text
    assert status_res.json()["providers"]["slack"] is True

    for forbidden_key in (
        "webhook_url",
        "client_id",
        "client_secret",
        "api_key",
        "access_token",
        "auth_config_id",
        "connected_account_id",
    ):
        put_res = client.put(
            "/connectors/slack",
            headers=a_hdr,
            json={"enabled": True, "config": {forbidden_key: "injected"}},
        )
        assert put_res.status_code == 400


def test_test_connector_requires_composio_for_cloud_and_keeps_excel_word_local(monkeypatch):
    client = TestClient(app)
    a_hdr, _, _, comp_id = _signup_staff(client)

    # Seed Slack without Composio -> test_connector refuses native fallback
    with SessionLocal() as db:
        db.add(
            CompanyConnector(
                company_id=comp_id,
                connector_type="slack",
                enabled=True,
                config={"webhook_url": "https://hooks.slack.com/services/T/B/X"},
            )
        )
        db.commit()

    slack_test = client.post("/connectors/slack/test", headers=a_hdr)
    assert slack_test.status_code == 200
    assert slack_test.json()["ok"] is False
    assert "Composio" in slack_test.json()["message"]

    # Local Excel & Word work without Composio
    client.put("/connectors/excel", headers=a_hdr, json={"enabled": True, "config": {}})
    excel_test = client.post("/connectors/excel/test", headers=a_hdr)
    assert excel_test.status_code == 200
    assert excel_test.json()["ok"] is True

    client.put("/connectors/word", headers=a_hdr, json={"enabled": True, "config": {}})
    word_test = client.post("/connectors/word/test", headers=a_hdr)
    assert word_test.status_code == 200
    assert word_test.json()["ok"] is True


def test_fetch_connector_options_friendly_choices_and_blockers(monkeypatch):
    client = TestClient(app)
    a_hdr, _, _, comp_id = _signup_staff(client)

    # Disconnected provider returns clear blocker
    disc = client.get("/connectors/slack/options", headers=a_hdr)
    assert disc.status_code == 200
    assert disc.json()["ok"] is False
    assert "Composio" in disc.json()["blocker"]

    monkeypatch.setattr(
        "app.connectors.composio_client.get_auth_config_id",
        lambda p: f"ac_{p}_test",
    )

    _seed_composio_connector(comp_id, "slack")
    _seed_composio_connector(comp_id, "teams")
    _seed_composio_connector(comp_id, "airtable")
    _seed_composio_connector(comp_id, "notion")
    _seed_composio_connector(comp_id, "zoho_books")
    _seed_composio_connector(comp_id, "freshbooks")

    def _mock_transport(handler):
        return httpx.MockTransport(handler)

    with SessionLocal() as db:
        # Slack channels
        slack_opts = fetch_connector_options(
            db,
            comp_id,
            "slack",
            transport=_mock_transport(
                lambda req: httpx.Response(
                    200,
                    json={
                        "ok": True,
                        "channels": [
                            {"id": "C111", "name": "finance", "is_private": False},
                            {"id": "C222", "name": "audit-private", "is_private": True},
                        ],
                    },
                )
            ),
        )
        assert slack_opts["ok"] is True
        assert slack_opts["fields"][0]["options"] == [
            {"value": "C111", "label": "#finance"},
            {"value": "C222", "label": "#audit-private (private)"},
        ]

        # Teams cascading team_id -> channel_id
        teams_opts = fetch_connector_options(
            db,
            comp_id,
            "teams",
            selection={"team_id": "T-1"},
            transport=_mock_transport(
                lambda req: (
                    httpx.Response(
                        200,
                        json={"value": [{"id": "T-1", "displayName": "Finance Dept"}]},
                    )
                    if req.url.path.endswith("/joinedTeams")
                    else httpx.Response(
                        200,
                        json={"value": [{"id": "CH-9", "displayName": "Invoices"}]},
                    )
                )
            ),
        )
        assert teams_opts["ok"] is True
        assert teams_opts["fields"][0]["options"] == [{"value": "T-1", "label": "Finance Dept"}]
        assert teams_opts["fields"][1]["options"] == [{"value": "CH-9", "label": "Invoices"}]

        # Airtable bases & tables with Ledgewise Record ID hint
        at_opts = fetch_connector_options(
            db,
            comp_id,
            "airtable",
            selection={"base_id": "app1"},
            transport=_mock_transport(
                lambda req: (
                    httpx.Response(
                        200, json={"bases": [{"id": "app1", "name": "AP Ledger"}]}
                    )
                    if req.url.path.endswith("/meta/bases")
                    else httpx.Response(
                        200,
                        json={
                            "tables": [
                                {
                                    "id": "tbl1",
                                    "name": "Bills",
                                    "fields": [{"name": "Ledgewise Record ID"}],
                                }
                            ]
                        },
                    )
                )
            ),
        )
        assert at_opts["ok"] is True
        assert at_opts["fields"][1]["options"] == [{"value": "tbl1", "label": "Bills"}]

        # Notion empty shared pages -> explicit blocker
        notion_opts = fetch_connector_options(
            db,
            comp_id,
            "notion",
            transport=_mock_transport(
                lambda req: httpx.Response(200, json={"results": []})
            ),
        )
        assert notion_opts["ok"] is False
        assert "No Notion pages" in notion_opts["blocker"]

        # Zoho Books orgs + expense accounts
        zb_opts = fetch_connector_options(
            db,
            comp_id,
            "zoho_books",
            transport=_mock_transport(
                lambda req: (
                    httpx.Response(
                        200,
                        json={
                            "code": 0,
                            "organizations": [{"organization_id": "ORG1", "name": "Acme Ltd"}],
                        },
                    )
                    if "organizations" in req.url.path
                    else httpx.Response(
                        200,
                        json={
                            "code": 0,
                            "chartofaccounts": [{"account_id": "ACC1", "account_name": "Software"}],
                        },
                    )
                )
            ),
        )
        assert zb_opts["ok"] is True
        assert zb_opts["fields"][1]["options"] == [{"value": "ORG1", "label": "Acme Ltd"}]
        assert zb_opts["fields"][2]["options"] == [{"value": "ACC1", "label": "Software"}]

        # FreshBooks business + categories + document_type
        fb_opts = fetch_connector_options(
            db,
            comp_id,
            "freshbooks",
            transport=_mock_transport(
                lambda req: (
                    httpx.Response(
                        200,
                        json={
                            "response": {
                                "business_memberships": [
                                    {"business": {"account_id": "FB1", "name": "Studio Co"}}
                                ]
                            }
                        },
                    )
                    if req.url.path.endswith("/users/me")
                    else httpx.Response(
                        200,
                        json={
                            "response": {
                                "result": {
                                    "categories": [{"categoryid": 77, "category": "Supplies"}]
                                }
                            }
                        },
                    )
                )
            ),
        )
        assert fb_opts["ok"] is True
        assert fb_opts["fields"][0]["options"] == [{"value": "FB1", "label": "Studio Co"}]
        assert fb_opts["fields"][1]["options"] == [{"value": "77", "label": "Supplies"}]
        assert [o["value"] for o in fb_opts["fields"][2]["options"]] == ["bill", "expense"]


def test_chat_connector_actions_require_confirmation_and_enforce_rbac(monkeypatch):
    client = TestClient(app)
    a_hdr, _, u_hdr, comp_id = _signup_staff(client)

    me_adm = client.get("/me", headers=a_hdr).json()
    me_up = client.get("/me", headers=u_hdr).json()

    with SessionLocal() as db:
        doc = Document(
            company_id=comp_id,
            sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            filename="chat_inv.pdf",
            file_type="pdf",
            size_bytes=512,
            storage_path="/tmp/chat_inv.pdf",
            uploaded_by=me_up["email"],
        )
        db.add(doc)
        db.flush()
        rec = Record(
            company_id=comp_id,
            document_id=doc.id,
            vendor="Vendor Co",
            invoice_number="INV-CHAT-1",
            invoice_date=date(2026, 12, 1),
            currency="USD",
            subtotal=Decimal("100.00"),
            tax=Decimal("0.00"),
            total=Decimal("100.00"),
            status="approved",
        )
        db.add(rec)
        db.commit()
        rec_id = str(rec.id)
    admin_user = User(
        id=me_adm["id"],
        email=me_adm["email"],
        name=me_adm["name"],
        role=Role.admin,
        company_id=str(comp_id),
    )
    uploader_user = User(
        id=me_up["id"],
        email=me_up["email"],
        name=me_up["name"],
        role=Role.uploader,
        company_id=str(comp_id),
    )

    called = {"pushed": False}

    def _mock_notion(*_a, **_kw):
        called["pushed"] = True
        return ConnectorResult(
            ok=True,
            status="success",
            connector_name="notion",
            external_id="page-123",
            response_payload={"external_id": "page-123"},
        )

    monkeypatch.setattr("app.chat.pending_actions.push_record_to_notion", _mock_notion)

    with SessionLocal() as db:
        # Connector status reports exact 18 connectors
        status_res = execute_chat_tool(
            db,
            user=admin_user,
            thread_id=None,
            tool_name="connector_status",
            arguments={},
        )
        assert len(status_res["connectors"]) == 18

        # Uploader cannot propose push or sync
        up_push = execute_chat_tool(
            db,
            user=uploader_user,
            thread_id=None,
            tool_name="push_to_connector",
            arguments={"provider": "notion", "record_id": rec_id},
        )
        assert up_push["status"] == "forbidden"

        up_sync = execute_chat_tool(
            db,
            user=uploader_user,
            thread_id=None,
            tool_name="sync_connector_inbox",
            arguments={"provider": "gmail"},
        )
        assert up_sync["status"] == "forbidden"

        # Admin proposes push -> card created, nothing executed yet
        proposed = execute_chat_tool(
            db,
            user=admin_user,
            thread_id=None,
            tool_name="push_to_connector",
            arguments={"provider": "notion", "record_id": rec_id},
        )
        assert proposed["status"] == "pending_confirmation"
        assert called["pushed"] is False
        action_id = proposed["pending_action"]["id"]

        # Cancelling leaves pushed=False
        cancel_pending_action(db, action_id=action_id, user=admin_user)
        assert called["pushed"] is False

        # Propose again and confirm -> now executes
        proposed2 = execute_chat_tool(
            db,
            user=admin_user,
            thread_id=None,
            tool_name="push_to_connector",
            arguments={"provider": "notion", "record_id": rec_id},
        )
        assert called["pushed"] is False
        confirm_pending_action(
            db, action_id=proposed2["pending_action"]["id"], user=admin_user
        )
        assert called["pushed"] is True


def test_composio_permission_denied_preserves_cors_and_returns_502(monkeypatch):
    from composio_client import PermissionDeniedError

    client = TestClient(app)
    a_hdr, _, _, _ = _signup_staff(client)
    monkeypatch.setattr("app.connectors.routes.is_composio_ready", lambda _p: True)

    def _raise_403(*_a, **_kw):
        req = httpx.Request("GET", "https://backend.composio.dev/api/v3/connected_accounts")
        resp = httpx.Response(403, request=req)
        raise PermissionDeniedError("missing connected_accounts scope", response=resp, body=None)

    monkeypatch.setattr("app.connectors.routes.create_composio_connect_link", _raise_403)

    res = client.get(
        "/connect/composio/slack",
        headers={**a_hdr, "Origin": "http://localhost:5173"},
    )
    assert res.status_code == 502
    assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "connected_accounts" in res.json()["detail"]


def test_composio_callback_accepts_status_success(monkeypatch):
    from urllib.parse import parse_qs, urlparse

    client = TestClient(app)
    a_hdr, _, _, comp_id = _signup_staff(client)

    monkeypatch.setattr("app.connectors.routes.is_composio_ready", lambda _p: True)
    monkeypatch.setattr("app.connectors.routes.get_auth_config_id", lambda _p: "ac_sheets_test")
    monkeypatch.setattr("app.connectors.composio_client.get_auth_config_id", lambda _p: "ac_sheets_test")
    monkeypatch.setattr(
        "app.connectors.routes.create_composio_connect_link",
        lambda _comp, _prov, *, callback_url: (
            "https://connect.composio.dev/sheets-link",
            "req-sheets-mock",
        ),
    )

    auth_resp = client.get("/connect/composio/sheets", headers=a_hdr)
    assert auth_resp.status_code == 200
    state_val = parse_qs(urlparse(auth_resp.json()["redirect_uri"]).query)["state"][0]

    monkeypatch.setattr(
        "app.connectors.routes.verify_composio_connection",
        lambda **_kw: {
            "ok": True,
            "message": "Google Sheets is connected through Composio.",
            "provider_metadata": {},
        },
    )

    cb = client.get(
        f"/connect/composio/sheets/callback?state={state_val}&status=success&connected_account_id=ca_sheets_real_1"
    )
    assert cb.status_code == 200
    assert "connector_connected" in cb.text

    conns = client.get("/connectors", headers=a_hdr).json()
    sheets = next(c for c in conns if c["connector_type"] == "sheets")
    assert sheets["enabled"] is True
    assert sheets["config"]["auth_method"] == "composio"
def test_fetch_connector_options_resilience_and_probing(monkeypatch):
    client = TestClient(app)
    a_hdr, _, _, comp_id = _signup_staff(client)

    monkeypatch.setattr(
        "app.connectors.composio_client.get_auth_config_id",
        lambda p: f"ac_{p}_test",
    )

    _seed_composio_connector(comp_id, "quickbooks", {"realm_id": "999001"})
    _seed_composio_connector(comp_id, "freshbooks")
    _seed_composio_connector(comp_id, "teams")
    _seed_composio_connector(comp_id, "airtable")
    _seed_composio_connector(comp_id, "zoho_books")
    _seed_composio_connector(comp_id, "zoho_mail")

    with SessionLocal() as db:
        # 1. QuickBooks: sandbox 401 code 120 -> production 200 succeeds and pre-selects production
        qb_ok = fetch_connector_options(
            db,
            comp_id,
            "quickbooks",
            transport=httpx.MockTransport(
                lambda req: (
                    httpx.Response(
                        401,
                        json={
                            "Fault": {
                                "Error": [{"Message": "Authorization Failure", "code": "120"}],
                                "type": "AuthorizationFault",
                            }
                        },
                    )
                    if "sandbox-quickbooks" in req.url.host
                    else httpx.Response(
                        200,
                        json={"QueryResponse": {"Account": [{"Id": "42", "Name": "Office Supplies"}]}},
                    )
                )
            ),
        )
        assert qb_ok["ok"] is True
        assert qb_ok["fields"][0]["options"] == [{"value": "42", "label": "Office Supplies"}]
        assert qb_ok["fields"][1]["key"] == "environment"
        assert qb_ok["fields"][1]["selected"] == "production"

        # 2. QuickBooks: both environments return 401 -> surfaces clear error instead of ok=True
        qb_err = fetch_connector_options(
            db,
            comp_id,
            "quickbooks",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    401,
                    json={"Fault": {"Error": [{"code": "120"}], "type": "AuthorizationFault"}},
                )
            ),
        )
        assert qb_err["ok"] is False
        assert "120" in qb_err["blocker"]

        # 3. FreshBooks: 403 on categories still loads account_id & document_type with clear blocker
        fb_403 = fetch_connector_options(
            db,
            comp_id,
            "freshbooks",
            transport=httpx.MockTransport(
                lambda req: (
                    httpx.Response(
                        200,
                        json={
                            "response": {
                                "business_memberships": [
                                    {"business": {"account_id": "FB9", "name": "Demo Studio"}}
                                ]
                            }
                        },
                    )
                    if req.url.path.endswith("/users/me")
                    else httpx.Response(
                        403,
                        json={
                            "response": {
                                "errors": [
                                    {"message": "403 Forbidden: insufficient_scope", "errno": 403}
                                ]
                            }
                        },
                    )
                )
            ),
        )
        assert fb_403["ok"] is True
        assert fb_403["fields"][0]["options"] == [{"value": "FB9", "label": "Demo Studio"}]
        assert fb_403["fields"][0]["selected"] == "FB9"
        assert "user:expenses:read" in (fb_403["fields"][1]["blocker"] or "")
        assert fb_403["fields"][2]["selected"] == "bill"

        # 4. Teams: license error vs generic 401
        teams_lic = fetch_connector_options(
            db,
            comp_id,
            "teams",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    401,
                    json={"error": {"code": "Unauthorized", "message": "Invoked API requires a valid license."}},
                )
            ),
        )
        assert teams_lic["ok"] is False
        assert "Microsoft 365 Teams license" in teams_lic["blocker"]

        teams_auth = fetch_connector_options(
            db,
            comp_id,
            "teams",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    401,
                    json={"error": {"code": "InvalidAuthenticationToken", "message": "Access token expired."}},
                )
            ),
        )
        assert teams_auth["ok"] is False
        assert "authorization failed" in teams_auth["blocker"].lower()

        # 5. Airtable: empty bases returns ok=False and empty fields
        at_empty = fetch_connector_options(
            db,
            comp_id,
            "airtable",
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"bases": []})),
        )
        assert at_empty["ok"] is False
        assert at_empty["fields"] == []
        assert "Airtable bases" in at_empty["blocker"]

        # 6. Zoho Books: probes .eu when .com has 0 orgs and pre-selects www.zohoapis.eu
        zb_eu = fetch_connector_options(
            db,
            comp_id,
            "zoho_books",
            transport=httpx.MockTransport(
                lambda req: (
                    httpx.Response(200, json={"code": 0, "organizations": []})
                    if req.url.host == "www.zohoapis.com"
                    else (
                        httpx.Response(
                            200,
                            json={"code": 0, "organizations": [{"organization_id": "ORG_EU", "name": "EU Co"}]},
                        )
                        if "organizations" in req.url.path
                        else httpx.Response(
                            200,
                            json={"code": 0, "chartofaccounts": [{"account_id": "EXP_1", "account_name": "Rent"}]},
                        )
                    )
                )
            ),
        )
        assert zb_eu["ok"] is True
        assert zb_eu["fields"][0]["selected"] == "www.zohoapis.eu"
        assert zb_eu["fields"][1]["selected"] == "ORG_EU"

        # 7. Zoho Mail: surfaces HTTP 500 across all regions, and detects .in when .in succeeds
        zm_500 = fetch_connector_options(
            db,
            comp_id,
            "zoho_mail",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(500, json={"status": {"code": 500, "description": "Internal Error"}})
            ),
        )
        assert zm_500["ok"] is False
        assert "HTTP 500" in zm_500["blocker"]

        zm_in = fetch_connector_options(
            db,
            comp_id,
            "zoho_mail",
            transport=httpx.MockTransport(
                lambda req: (
                    httpx.Response(200, json={"data": [{"accountId": "ZM1", "primaryEmailAddress": "ap@demo.in"}]})
                    if req.url.host == "mail.zoho.in" and req.url.path.endswith("/accounts")
                    else (
                        httpx.Response(200, json={"data": [{"folderId": "F1", "folderName": "Inbox"}]})
                        if req.url.host == "mail.zoho.in"
                        else httpx.Response(500, json={"status": {"code": 500}})
                    )
                )
            ),
        )
        assert zm_in["ok"] is True
        assert zm_in["fields"][0]["selected"] == "mail.zoho.in"


def test_options_route_caches_ok_responses_and_respects_refresh_and_disconnect(monkeypatch):
    client = TestClient(app)
    a_hdr, _, _, comp_id = _signup_staff(client)
    _seed_composio_connector(comp_id, "slack")

    calls = 0

    def _fake_fetch(_db, _cid, _prov, *, selection=None, transport=None):
        nonlocal calls
        calls += 1
        return {
            "ok": True,
            "provider": "slack",
            "blocker": None,
            "fields": [
                {
                    "key": "channel_id",
                    "label": "Slack Channel",
                    "required": True,
                    "options": [{"value": "C1", "label": "#general"}],
                    "blocker": None,
                    "hint": None,
                    "selected": None,
                }
            ],
        }

    monkeypatch.setattr("app.connectors.routes.fetch_connector_options", _fake_fetch)

    r1 = client.get("/connectors/slack/options", headers=a_hdr)
    assert r1.status_code == 200 and r1.json()["ok"] is True
    r2 = client.get("/connectors/slack/options", headers=a_hdr)
    assert r2.status_code == 200 and r2.json()["ok"] is True
    assert calls == 1  # served from cache

    r3 = client.get("/connectors/slack/options?refresh=true", headers=a_hdr)
    assert r3.status_code == 200
    assert calls == 2  # bypassed cache

    assert client.delete("/connectors/slack", headers=a_hdr).status_code == 200
    r4 = client.get("/connectors/slack/options", headers=a_hdr)
    assert r4.status_code == 200
    assert calls == 3  # cache invalidated on disconnect
