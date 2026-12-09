"""QuickBooks Online (Intuit) API v3 connector.

Supports:
  - 1-Click OAuth 2.0 authorization URL, code exchange (`realmId`), and token refresh.
  - Read-only bill lookup (`find_quickbooks_bill`) for duplicate checks.
  - Guarded Bill creation with find-or-create Vendor and read-back total comparison.
  - Auto-push is OFF by default.
"""

from __future__ import annotations

import base64
import time
import uuid
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.base import (
    ConnectorResult,
    PermanentConnectorError,
    deliver_with_guardrails,
    get_company_connector,
    persist_connector_updates,
    raise_for_http_status,
    record_to_payload,
)
from app.connectors.composio_client import transport_for_composio_connector
from app.connectors.oauth import build_callback_redirect_uri
from app.db.models import Company, Record

QBO_AUTH_URL = "https://appcenter.intuit.com/connect/oauth2"
QBO_TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
QBO_SCOPES = "com.intuit.quickbooks.accounting"
QBO_SANDBOX_BASE = "https://sandbox-quickbooks.api.intuit.com/v3/company"
QBO_PROD_BASE = "https://quickbooks.api.intuit.com/v3/company"


def _qbo_api_base(environment: str) -> str:
    if (environment or "").strip().lower() == "production":
        return QBO_PROD_BASE
    return QBO_SANDBOX_BASE


def _escape_qbo_query(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace("'", "\\'").strip()


def _basic_auth_header(client_id: str, client_secret: str) -> str:
    raw = f"{client_id}:{client_secret}".encode()
    return "Basic " + base64.b64encode(raw).decode("ascii")


def resolve_quickbooks_config(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, dict[str, Any]]:
    """Return `(enabled, config_dict)` for QuickBooks respecting company isolation."""
    env_defaults = {
        "client_id": settings.quickbooks_client_id.strip(),
        "client_secret": settings.quickbooks_client_secret.strip(),
        "environment": settings.quickbooks_environment.strip() or "sandbox",
        "redirect_uri": build_callback_redirect_uri("quickbooks"),
        "account_ref": "1",
        "auto_push": False,
    }

    if company_id is not None:
        enabled, cfg = get_company_connector(db, company_id, "quickbooks")
        if enabled or cfg:
            merged = {
                **env_defaults,
                **{k: v for k, v in cfg.items() if v not in ("", None)},
            }
            return enabled, merged

        company = db.get(Company, company_id)
        if company is not None and company.is_creator and env_defaults["client_id"]:
            return False, env_defaults
        return False, {}

    return False, {}


def build_quickbooks_authorize_url(
    client_id: str,
    redirect_uri: str,
    *,
    state: str,
) -> str:
    """Build Intuit OAuth 2.0 consent URL."""
    params = urlencode(
        {
            "client_id": client_id.strip(),
            "response_type": "code",
            "scope": QBO_SCOPES,
            "redirect_uri": redirect_uri.strip(),
            "state": state,
        }
    )
    return f"{QBO_AUTH_URL}?{params}"


def exchange_quickbooks_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    realm_id: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Exchange Intuit authorization code for access/refresh tokens + realm_id."""
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            QBO_TOKEN_URL,
            headers={
                "Authorization": _basic_auth_header(client_id, client_secret),
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            },
        )
    raise_for_http_status(resp, "QuickBooks OAuth")
    data = resp.json() or {}
    expires_in = int(data.get("expires_in") or 3600)
    return {
        "access_token": str(data.get("access_token") or "").strip(),
        "refresh_token": str(data.get("refresh_token") or "").strip(),
        "token_expires_at": int(time.time()) + expires_in - 60,
        "realm_id": str(realm_id or "").strip(),
        "auth_mode": "oauth",
    }


def refresh_quickbooks_tokens(
    *,
    client_id: str,
    client_secret: str,
    refresh_token: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Refresh an expired QuickBooks access token."""
    if not refresh_token:
        raise PermanentConnectorError(
            "QuickBooks refresh_token is missing. Please reconnect QuickBooks."
        )

    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            QBO_TOKEN_URL,
            headers={
                "Authorization": _basic_auth_header(client_id, client_secret),
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
        )
    raise_for_http_status(resp, "QuickBooks Token Refresh")
    data = resp.json() or {}
    expires_in = int(data.get("expires_in") or 3600)
    return {
        "access_token": str(data.get("access_token") or "").strip(),
        "refresh_token": str(data.get("refresh_token") or refresh_token).strip(),
        "token_expires_at": int(time.time()) + expires_in - 60,
    }


def _ensure_valid_qbo_credentials(
    db: Session,
    company_id: uuid.UUID | None,
    cfg: dict[str, Any],
    *,
    transport: httpx.BaseTransport | None = None,
) -> tuple[str, str, str]:
    """Return `(access_token, realm_id, environment)` refreshing if expired."""
    access_token = str(cfg.get("access_token") or "").strip()
    refresh_token = str(cfg.get("refresh_token") or "").strip()
    realm_id = str(cfg.get("realm_id") or "").strip()
    env = str(cfg.get("environment") or settings.quickbooks_environment or "sandbox")
    expires_at = int(cfg.get("token_expires_at") or 0)

    if str(cfg.get("auth_method") or "").lower() == "composio":
        if not realm_id:
            raise PermanentConnectorError(
                "QuickBooks Composio connection is missing its company realm ID. Reconnect QuickBooks."
            )
        return "", realm_id, env

    needs_refresh = (not access_token) or (expires_at and time.time() >= expires_at)
    if needs_refresh and refresh_token:
        client_id = str(cfg.get("client_id") or settings.quickbooks_client_id).strip()
        client_secret = str(
            cfg.get("client_secret") or settings.quickbooks_client_secret
        ).strip()
        if not client_id or not client_secret:
            raise PermanentConnectorError(
                "QUICKBOOKS_CLIENT_ID and QUICKBOOKS_CLIENT_SECRET are required."
            )
        new_tokens = refresh_quickbooks_tokens(
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh_token,
            transport=transport,
        )
        persist_connector_updates(db, company_id, "quickbooks", new_tokens)
        access_token = new_tokens["access_token"]

    if not access_token:
        raise PermanentConnectorError(
            "QuickBooks is not authorized yet. Click Connect on QuickBooks Online."
        )
    if not realm_id:
        raise PermanentConnectorError(
            "QuickBooks realm_id is missing. Reconnect QuickBooks to select a company."
        )
    return access_token, realm_id, env


def _qbo_headers(access_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _find_or_create_vendor(
    client: httpx.Client,
    base_url: str,
    headers: dict[str, str],
    vendor_name: str,
) -> str:
    safe_name = _escape_qbo_query(vendor_name or "Unknown Vendor")
    q = f"SELECT * FROM Vendor WHERE DisplayName = '{safe_name}'"
    search_resp = client.get(
        f"{base_url}/query",
        headers=headers,
        params={"query": q, "minorversion": "70"},
    )
    raise_for_http_status(search_resp, "QuickBooks Vendor Lookup")
    vendors = (
        ((search_resp.json() or {}).get("QueryResponse") or {}).get("Vendor") or []
    )
    if vendors:
        return str(vendors[0]["Id"])

    create_resp = client.post(
        f"{base_url}/vendor",
        headers=headers,
        params={"minorversion": "70"},
        json={"DisplayName": (vendor_name or "Unknown Vendor")[:100]},
    )
    raise_for_http_status(create_resp, "QuickBooks Create Vendor")
    vendor_obj = (create_resp.json() or {}).get("Vendor") or {}
    if not vendor_obj.get("Id"):
        raise PermanentConnectorError("QuickBooks did not return a Vendor Id.")
    return str(vendor_obj["Id"])


def find_quickbooks_bill(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    invoice_number: str | None,
    vendor: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Read-only lookup: check if a Bill already exists in QuickBooks Online."""
    enabled, cfg = resolve_quickbooks_config(db, company_id)
    if not enabled:
        return {
            "status": "not_available",
            "reason": "not_connected",
            "note": "QuickBooks Online is not connected for this workspace.",
        }

    inv_num = (invoice_number or "").strip()
    if not inv_num:
        return {"status": "error", "error": "invoice_number is required"}

    transport = transport_for_composio_connector(
        company_id=company_id,
        provider="quickbooks",
        connector_config=cfg,
        transport=transport,
    )
    try:
        access_token, realm_id, env = _ensure_valid_qbo_credentials(
            db, company_id, cfg, transport=transport
        )
    except PermanentConnectorError as exc:
        return {"status": "not_available", "reason": "not_authorized", "note": str(exc)}

    base_url = f"{_qbo_api_base(env)}/{realm_id}"
    safe_inv = _escape_qbo_query(inv_num[:21])
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.get(
            f"{base_url}/query",
            headers=_qbo_headers(access_token),
            params={
                "query": f"SELECT * FROM Bill WHERE DocNumber = '{safe_inv}'",
                "minorversion": "70",
            },
        )
        raise_for_http_status(resp, "QuickBooks Bill Lookup")
        bills = ((resp.json() or {}).get("QueryResponse") or {}).get("Bill") or []

    if vendor:
        v_norm = vendor.strip().lower()
        narrowed = [
            b
            for b in bills
            if str((b.get("VendorRef") or {}).get("name") or "").strip().lower()
            == v_norm
        ]
        if narrowed:
            bills = narrowed

    return {
        "status": "ok",
        "found": len(bills) > 0,
        "match_count": len(bills),
        "matches": [
            {
                "bill_id": b.get("Id"),
                "doc_number": b.get("DocNumber"),
                "vendor": (b.get("VendorRef") or {}).get("name"),
                "total": b.get("TotalAmt"),
                "currency": (b.get("CurrencyRef") or {}).get("value"),
            }
            for b in bills[:5]
        ],
    }


def _create_and_verify_qbo_bill(
    payload: dict[str, Any],
    *,
    access_token: str,
    realm_id: str,
    environment: str,
    account_ref: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    vendor = str(payload.get("vendor") or "Unknown Vendor").strip()
    inv_num = str(payload.get("invoice_number") or "").strip()
    inv_date = str(payload.get("invoice_date") or "").strip()
    currency = str(payload.get("currency") or "").strip().upper()

    if not inv_num:
        raise PermanentConnectorError(
            "Cannot push to QuickBooks without an invoice_number."
        )

    doc_number = inv_num[:21]
    subtotal_dec = Decimal(str(payload.get("subtotal") or "0.00"))
    tax_dec = Decimal(str(payload.get("tax") or "0.00"))
    total_dec = Decimal(str(payload.get("total") or "0.00"))
    if subtotal_dec == Decimal("0.00") and total_dec > Decimal("0.00"):
        subtotal_dec = total_dec - tax_dec

    base_url = f"{_qbo_api_base(environment)}/{realm_id}"
    headers = _qbo_headers(access_token)
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        vendor_id = _find_or_create_vendor(client, base_url, headers, vendor)

        safe_inv = _escape_qbo_query(doc_number)
        dup_resp = client.get(
            f"{base_url}/query",
            headers=headers,
            params={
                "query": f"SELECT * FROM Bill WHERE DocNumber = '{safe_inv}'",
                "minorversion": "70",
            },
        )
        raise_for_http_status(dup_resp, "QuickBooks Duplicate Check")
        existing = [
            b
            for b in (
                ((dup_resp.json() or {}).get("QueryResponse") or {}).get("Bill") or []
            )
            if str((b.get("VendorRef") or {}).get("value") or "") == vendor_id
            or str((b.get("VendorRef") or {}).get("name") or "").strip().lower()
            == vendor.lower()
        ]
        if existing:
            bill = existing[0]
            qbo_total = Decimal(str(bill.get("TotalAmt") or "0.00"))
            matched = abs(qbo_total - total_dec) <= Decimal("0.01")
            return {
                "external_id": str(bill.get("Id") or ""),
                "quickbooks_bill_id": bill.get("Id"),
                "already_in_quickbooks": True,
                "our_total": str(total_dec.quantize(Decimal("0.01"))),
                "quickbooks_total": str(qbo_total.quantize(Decimal("0.01"))),
                "total_matched": matched,
                "needs_attention": not matched,
            }

        lines: list[dict[str, Any]] = [
            {
                "DetailType": "AccountBasedExpenseLineDetail",
                "Amount": float(subtotal_dec),
                "Description": f"Invoice {inv_num} ({vendor})"[:400],
                "AccountBasedExpenseLineDetail": {
                    "AccountRef": {"value": account_ref or "1"}
                },
            }
        ]
        if tax_dec > Decimal("0.00"):
            lines.append(
                {
                    "DetailType": "AccountBasedExpenseLineDetail",
                    "Amount": float(tax_dec),
                    "Description": f"Tax on {inv_num}"[:400],
                    "AccountBasedExpenseLineDetail": {
                        "AccountRef": {"value": account_ref or "1"}
                    },
                }
            )

        bill_body: dict[str, Any] = {
            "VendorRef": {"value": vendor_id},
            "DocNumber": doc_number,
            "PrivateNote": "AuditFlow verified draft bill",
            "Line": lines,
        }
        if inv_date:
            bill_body["TxnDate"] = inv_date
        if currency:
            bill_body["CurrencyRef"] = {"value": currency}

        create_resp = client.post(
            f"{base_url}/bill",
            headers=headers,
            params={"minorversion": "70"},
            json=bill_body,
        )
        raise_for_http_status(create_resp, "QuickBooks Create Bill")
        created_bill = (create_resp.json() or {}).get("Bill") or {}
        bill_id = str(created_bill.get("Id") or "").strip()
        if not bill_id:
            raise PermanentConnectorError("QuickBooks did not return a Bill Id.")

        readback_resp = client.get(
            f"{base_url}/bill/{bill_id}",
            headers=headers,
            params={"minorversion": "70"},
        )
        raise_for_http_status(readback_resp, "QuickBooks Bill Readback")
        final_bill = (readback_resp.json() or {}).get("Bill") or created_bill
        qbo_total = Decimal(str(final_bill.get("TotalAmt") or "0.00"))
        matched = abs(qbo_total - total_dec) <= Decimal("0.01")

        return {
            "external_id": bill_id,
            "quickbooks_bill_id": bill_id,
            "our_total": str(total_dec.quantize(Decimal("0.01"))),
            "quickbooks_total": str(qbo_total.quantize(Decimal("0.01"))),
            "total_matched": matched,
            "needs_attention": not matched,
        }


def push_record_to_quickbooks(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    """Create a guarded Bill in QuickBooks Online for an approved Record."""
    enabled, cfg = resolve_quickbooks_config(db, record.company_id)
    if not enabled:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="quickbooks",
            error_message="QuickBooks Online is not connected for this workspace.",
        )

    transport = transport_for_composio_connector(
        company_id=record.company_id,
        provider="quickbooks",
        connector_config=cfg,
        transport=transport,
    )
    payload = record_to_payload(record)

    def _send(p: dict[str, Any]) -> dict[str, Any]:
        access_token, realm_id, env = _ensure_valid_qbo_credentials(
            db, record.company_id, cfg, transport=transport
        )
        return _create_and_verify_qbo_bill(
            p,
            access_token=access_token,
            realm_id=realm_id,
            environment=env,
            account_ref=str(cfg.get("account_ref") or "1"),
            transport=transport,
        )

    return deliver_with_guardrails(
        db,
        connector_name="quickbooks",
        record=record,
        request_payload=payload,
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=_send,
    )


def verify_quickbooks_connection(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Verify QuickBooks Online OAuth token and company realm connectivity."""
    enabled, cfg = resolve_quickbooks_config(db, company_id)
    if not enabled:
        return {"ok": False, "message": "QuickBooks Online is not enabled yet."}

    try:
        transport = transport_for_composio_connector(
            company_id=company_id,
            provider="quickbooks",
            connector_config=cfg,
            transport=transport,
        )
        access_token, realm_id, env = _ensure_valid_qbo_credentials(
            db, company_id, cfg, transport=transport
        )
        base_url = f"{_qbo_api_base(env)}/{realm_id}"
        client_kwargs: dict[str, Any] = {"timeout": 10.0}
        if transport is not None:
            client_kwargs["transport"] = transport
        with httpx.Client(**client_kwargs) as client:
            resp = client.get(
                f"{base_url}/companyinfo/{realm_id}",
                headers=_qbo_headers(access_token),
                params={"minorversion": "70"},
            )
            raise_for_http_status(resp, "QuickBooks Company Check")
            info = (resp.json() or {}).get("CompanyInfo") or {}
            company_name = info.get("CompanyName") or realm_id
        return {
            "ok": True,
            "message": f"Connected to QuickBooks Online ({company_name}).",
        }
    except Exception as exc:
        return {"ok": False, "message": f"QuickBooks connection check failed: {exc}"}
