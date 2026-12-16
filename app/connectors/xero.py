"""Xero Accounting API v2 connector (Demo Company / OAuth 2.0 granular scopes).

Supports:
  - OAuth 2.0 authorization URL, code exchange, and rotating refresh tokens.
  - Read-only bill lookup (`find_xero_bill`) for duplicate checking and Investigator.
  - Guarded DRAFT ACCPAY bill creation with find-or-create Contact and
    post-create read-back total comparison (`needs_attention` if mismatch).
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
from app.db.models import Company, Record

XERO_AUTH_URL = "https://login.xero.com/identity/connect/authorize"
XERO_TOKEN_URL = "https://identity.xero.com/connect/token"
XERO_CONNECTIONS_URL = "https://api.xero.com/connections"
XERO_API_BASE = "https://api.xero.com/api.xro/2.0"
XERO_SCOPES = "offline_access accounting.invoices accounting.contacts"


def _escape_where_value(value: str) -> str:
    """Escape quotes in Xero `where` query filter strings."""
    return (value or "").replace("\\", "\\\\").replace('"', '\\"').strip()


def resolve_xero_config(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, dict[str, Any]]:
    """Return `(enabled, config_dict)` for Xero, respecting company isolation."""
    env_defaults = {
        "client_id": settings.xero_client_id.strip(),
        "client_secret": settings.xero_client_secret.strip(),
        "tenant_id": settings.xero_tenant_id.strip(),
        "redirect_uri": settings.xero_redirect_uri.strip(),
        "account_code": settings.xero_account_code.strip() or "400",
        "tax_type": settings.xero_tax_type.strip() or "NONE",
        "auto_push": settings.xero_auto_push,
    }

    if company_id is not None:
        enabled, cfg = get_company_connector(db, company_id, "xero")
        if enabled or cfg:
            merged = {
                **env_defaults,
                **{k: v for k, v in cfg.items() if v not in ("", None)},
            }
            return enabled, merged

        company = db.get(Company, company_id)
        if company is not None and company.is_creator and env_defaults["client_id"]:
            return True, env_defaults
        return False, {}

    return False, {}


def build_xero_authorize_url(
    client_id: str,
    redirect_uri: str,
    *,
    state: str,
) -> str:
    """Build Xero OAuth 2.0 consent URL using 2026 granular scopes."""
    params = urlencode(
        {
            "response_type": "code",
            "client_id": client_id.strip(),
            "redirect_uri": redirect_uri.strip(),
            "scope": XERO_SCOPES,
            "state": state,
        }
    )
    return f"{XERO_AUTH_URL}?{params}"


def _basic_auth_header(client_id: str, client_secret: str) -> str:
    raw = f"{client_id}:{client_secret}".encode()
    return "Basic " + base64.b64encode(raw).decode("ascii")


def exchange_xero_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Exchange OAuth authorization `code` for access/refresh tokens and tenant_id."""
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        tok_resp = client.post(
            XERO_TOKEN_URL,
            headers={
                "Authorization": _basic_auth_header(client_id, client_secret),
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            },
        )
        raise_for_http_status(tok_resp, "Xero OAuth")
        tok_data = tok_resp.json()

        conn_resp = client.get(
            XERO_CONNECTIONS_URL,
            headers={"Authorization": f"Bearer {tok_data['access_token']}"},
        )
        raise_for_http_status(conn_resp, "Xero Connections")
        connections = conn_resp.json() or []

    tenant_id = str(connections[0].get("tenantId") or "") if connections else ""
    tenant_name = str(connections[0].get("tenantName") or "") if connections else ""
    expires_in = int(tok_data.get("expires_in") or 1800)

    return {
        "access_token": tok_data["access_token"],
        "refresh_token": tok_data.get("refresh_token", ""),
        "token_expires_at": int(time.time()) + expires_in - 60,
        "tenant_id": tenant_id,
        "tenant_name": tenant_name,
    }


def refresh_xero_tokens(
    *,
    client_id: str,
    client_secret: str,
    refresh_token: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Refresh an expired Xero access token (persists rotated refresh_token)."""
    if not refresh_token:
        raise PermanentConnectorError(
            "Xero refresh_token is missing. Please reconnect Xero."
        )

    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            XERO_TOKEN_URL,
            headers={
                "Authorization": _basic_auth_header(client_id, client_secret),
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
        )
    raise_for_http_status(resp, "Xero Token Refresh")
    data = resp.json()
    expires_in = int(data.get("expires_in") or 1800)
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token") or refresh_token,
        "token_expires_at": int(time.time()) + expires_in - 60,
    }


def _persist_tokens(
    db: Session,
    company_id: uuid.UUID | None,
    tokens: dict[str, Any],
) -> None:
    persist_connector_updates(db, company_id, "xero", tokens)


def _ensure_valid_credentials(
    db: Session,
    company_id: uuid.UUID | None,
    cfg: dict[str, Any],
    *,
    transport: httpx.BaseTransport | None = None,
) -> tuple[str, str]:
    """Return `(access_token, tenant_id)`, refreshing if expired."""
    if str(cfg.get("auth_method") or "").lower() == "composio":
        if transport is None:
            raise PermanentConnectorError(
                "Xero Composio proxy is not configured. Reconnect Xero."
            )
        tenant_id = str(cfg.get("tenant_id") or "").strip()
        if not tenant_id:
            client_kwargs: dict[str, Any] = {"timeout": 15.0, "transport": transport}
            with httpx.Client(**client_kwargs) as client:
                resp = client.get(XERO_CONNECTIONS_URL)
            raise_for_http_status(resp, "Xero Connections")
            connections = resp.json()
            tenant_id = str(
                (connections[0] if isinstance(connections, list) and connections else {}).get(
                    "tenantId", ""
                )
            ).strip()
            if not tenant_id:
                raise PermanentConnectorError(
                    "Composio could not identify an active Xero tenant. Reconnect Xero."
                )
            persist_connector_updates(
                db,
                company_id,
                "xero",
                {"tenant_id": tenant_id},
            )
        return "", tenant_id

    access_token = str(cfg.get("access_token") or "").strip()
    refresh_token = str(cfg.get("refresh_token") or "").strip()
    tenant_id = str(cfg.get("tenant_id") or "").strip()
    expires_at = int(cfg.get("token_expires_at") or 0)

    needs_refresh = (not access_token) or (expires_at and time.time() >= expires_at)
    if needs_refresh and refresh_token:
        client_id = str(cfg.get("client_id") or "").strip()
        client_secret = str(cfg.get("client_secret") or "").strip()
        if not client_id or not client_secret:
            raise PermanentConnectorError(
                "Xero client_id and client_secret are required to refresh token."
            )
        new_tokens = refresh_xero_tokens(
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh_token,
            transport=transport,
        )
        _persist_tokens(db, company_id, new_tokens)
        access_token = new_tokens["access_token"]

    if not access_token:
        raise PermanentConnectorError(
            "Xero is not authorized yet. Connect your Xero Demo Company first."
        )
    if not tenant_id:
        raise PermanentConnectorError(
            "Xero tenant_id is missing. Reconnect Xero to select Demo Company."
        )
    return access_token, tenant_id


def _xero_headers(access_token: str, tenant_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token}",
        "Xero-tenant-id": tenant_id,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _find_or_create_contact(
    client: httpx.Client,
    headers: dict[str, str],
    vendor_name: str,
) -> str:
    safe_vendor = _escape_where_value(vendor_name or "Unknown Vendor")
    search_resp = client.get(
        f"{XERO_API_BASE}/Contacts",
        headers=headers,
        params={"where": f'Name=="{safe_vendor}"'},
    )
    raise_for_http_status(search_resp, "Xero Contacts Lookup")
    contacts = (search_resp.json() or {}).get("Contacts") or []
    if contacts:
        return str(contacts[0]["ContactID"])

    create_resp = client.put(
        f"{XERO_API_BASE}/Contacts",
        headers=headers,
        json={"Contacts": [{"Name": vendor_name or "Unknown Vendor"}]},
    )
    raise_for_http_status(create_resp, "Xero Create Contact")
    created = (create_resp.json() or {}).get("Contacts") or []
    if not created:
        raise PermanentConnectorError("Xero did not return a ContactID.")
    return str(created[0]["ContactID"])


def find_xero_bill(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    invoice_number: str | None,
    vendor: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Read-only lookup: check if an ACCPAY bill or ACCPAYCREDIT credit note exists."""
    enabled, cfg = resolve_xero_config(db, company_id)
    if not enabled:
        return {
            "status": "not_available",
            "reason": "not_connected",
            "note": "Xero connector is not enabled for this workspace.",
        }

    inv_num = (invoice_number or "").strip()
    if not inv_num:
        return {"status": "error", "error": "invoice_number is required"}

    transport = transport_for_composio_connector(
        company_id=company_id,
        provider="xero",
        connector_config=cfg,
        transport=transport,
    )
    try:
        access_token, tenant_id = _ensure_valid_credentials(
            db, company_id, cfg, transport=transport
        )
    except PermanentConnectorError as exc:
        return {
            "status": "not_available",
            "reason": "not_authorized",
            "note": str(exc),
        }

    headers = _xero_headers(access_token, tenant_id)
    safe_inv = _escape_where_value(inv_num)
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    def _fetch(
        endpoint_suffix: str,
        payload_key: str,
        xero_type: str,
        number_field: str,
        id_field: str,
    ) -> list[dict[str, Any]]:
        with httpx.Client(**client_kwargs) as client:
            resp = client.get(
                f"{XERO_API_BASE}/{endpoint_suffix}",
                headers=headers,
                params={"where": f'Type=="{xero_type}" AND {number_field}=="{safe_inv}"'},
            )
        raise_for_http_status(resp, f"Xero {payload_key} Lookup")
        return (resp.json() or {}).get(payload_key) or []

    bills = _fetch("Invoices", "Invoices", "ACCPAY", "InvoiceNumber", "InvoiceID")
    credit_notes = _fetch("CreditNotes", "CreditNotes", "ACCPAYCREDIT", "CreditNoteNumber", "CreditNoteID")

    combined: list[dict[str, Any]] = []
    for b in bills:
        combined.append({
            "invoice_id": b.get("InvoiceID"),
            "invoice_number": b.get("InvoiceNumber"),
            "status": b.get("Status"),
            "contact": (b.get("Contact") or {}).get("Name"),
            "total": b.get("Total"),
            "currency": b.get("CurrencyCode"),
            "document_type": "ACCPAY",
        })
    for cn in credit_notes:
        combined.append({
            "invoice_id": cn.get("CreditNoteID"),
            "invoice_number": cn.get("CreditNoteNumber"),
            "status": cn.get("Status"),
            "contact": (cn.get("Contact") or {}).get("Name"),
            "total": cn.get("Total"),
            "currency": cn.get("CurrencyCode"),
            "document_type": "ACCPAYCREDIT",
        })

    if vendor:
        v_norm = vendor.strip().lower()
        narrowed = [
            b for b in combined
            if (b.get("contact") or "").strip().lower() == v_norm
        ]
        if narrowed:
            combined = narrowed

    return {
        "status": "ok",
        "found": len(combined) > 0,
        "match_count": len(combined),
        "matches": combined[:5],
    }


def _create_and_verify_xero_bill(
    payload: dict[str, Any],
    *,
    access_token: str,
    tenant_id: str,
    account_code: str,
    tax_type: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    vendor = str(payload.get("vendor") or "Unknown Vendor").strip()
    inv_num = str(payload.get("invoice_number") or "").strip()
    inv_date = str(payload.get("invoice_date") or "").strip()
    currency = str(payload.get("currency") or "USD").strip().upper()

    if not inv_num:
        raise PermanentConnectorError(
            "Cannot push to Xero without an invoice_number."
        )

    subtotal_dec = Decimal(str(payload.get("subtotal") or "0.00"))
    tax_dec = Decimal(str(payload.get("tax") or "0.00"))
    total_dec = Decimal(str(payload.get("total") or "0.00"))

    if subtotal_dec == Decimal("0.00") and total_dec != Decimal("0.00"):
        subtotal_dec = total_dec - tax_dec

    # Xero forbids negative totals on /Invoices (Type ACCPAY).
    # Supplier credit notes live on /CreditNotes (Type ACCPAYCREDIT)
    # with positive line amounts.
    is_credit_note = total_dec < Decimal("0.00")
    endpoint = (
        f"{XERO_API_BASE}/CreditNotes"
        if is_credit_note
        else f"{XERO_API_BASE}/Invoices"
    )
    payload_key = "CreditNotes" if is_credit_note else "Invoices"
    xero_type = "ACCPAYCREDIT" if is_credit_note else "ACCPAY"
    number_field = "CreditNoteNumber" if is_credit_note else "InvoiceNumber"
    id_field = "CreditNoteID" if is_credit_note else "InvoiceID"

    line_unit = float(abs(subtotal_dec)) if is_credit_note else float(subtotal_dec)
    line_tax = float(abs(tax_dec)) if is_credit_note else float(tax_dec)
    expected_total = abs(total_dec) if is_credit_note else total_dec

    headers = _xero_headers(access_token, tenant_id)
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        contact_id = _find_or_create_contact(client, headers, vendor)

        safe_inv = _escape_where_value(inv_num)
        dup_resp = client.get(
            endpoint,
            headers=headers,
            params={"where": f'Type=="{xero_type}" AND {number_field}=="{safe_inv}"'},
        )
        raise_for_http_status(dup_resp, "Xero Duplicate Check")
        existing = [
            b
            for b in ((dup_resp.json() or {}).get(payload_key) or [])
            if str((b.get("Contact") or {}).get("ContactID") or "") == contact_id
            or str((b.get("Contact") or {}).get("Name") or "").strip().lower()
            == vendor.lower()
        ]
        if existing:
            bill = existing[0]
            xero_total = Decimal(str(bill.get("Total") or "0.00"))
            total_matched = abs(abs(xero_total) - expected_total) <= Decimal("0.01")
            return {
                "external_id": str(bill.get(id_field) or ""),
                "xero_invoice_id": bill.get(id_field),
                "xero_status": bill.get("Status"),
                "already_in_xero": True,
                "our_total": str(expected_total.quantize(Decimal("0.01"))),
                "xero_total": str(xero_total.quantize(Decimal("0.01"))),
                "total_matched": total_matched,
                "needs_attention": not total_matched,
            }

        bill_body: dict[str, Any] = {
            payload_key: [
                {
                    "Type": xero_type,
                    "Status": "DRAFT",
                    "Contact": {"ContactID": contact_id},
                    number_field: inv_num,
                    "CurrencyCode": currency,
                    "LineAmountTypes": "Exclusive",
                    "LineItems": [
                        {
                            "Description": f"Invoice {inv_num} ({vendor})"[:250],
                            "Quantity": 1,
                            "UnitAmount": line_unit,
                            "AccountCode": account_code or "400",
                            "TaxType": tax_type or "NONE",
                            "TaxAmount": line_tax,
                        }
                    ],
                }
            ]
        }
        if inv_date:
            bill_body[payload_key][0]["Date"] = inv_date

        put_headers = {
            **headers,
            "Idempotency-Key": str(payload.get("record_id") or inv_num),
        }
        create_resp = client.put(
            endpoint,
            headers=put_headers,
            json=bill_body,
        )
        raise_for_http_status(create_resp, "Xero Create Draft Bill")
        created_list = (create_resp.json() or {}).get(payload_key) or []
        if not created_list:
            raise PermanentConnectorError("Xero did not return a created bill.")

        xero_id = str(created_list[0][id_field])

        readback_resp = client.get(
            f"{endpoint}/{xero_id}",
            headers=headers,
        )
        raise_for_http_status(readback_resp, "Xero Bill Readback")
        readback_list = (readback_resp.json() or {}).get(payload_key) or created_list
        final_bill = readback_list[0]
        xero_total = Decimal(str(final_bill.get("Total") or "0.00"))
        total_matched = abs(abs(xero_total) - expected_total) <= Decimal("0.01")

        return {
            "external_id": xero_id,
            "xero_invoice_id": xero_id,
            "xero_status": final_bill.get("Status") or "DRAFT",
            "our_total": str(expected_total.quantize(Decimal("0.01"))),
            "xero_total": str(xero_total.quantize(Decimal("0.01"))),
            "total_matched": total_matched,
            "needs_attention": not total_matched,
        }

def push_record_to_xero(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    """Create a DRAFT ACCPAY bill in Xero for an approved Record."""
    enabled, cfg = resolve_xero_config(db, record.company_id)
    if not enabled:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="xero",
            error_message="Xero connector is not enabled for this workspace.",
        )

    transport = transport_for_composio_connector(
        company_id=record.company_id,
        provider="xero",
        connector_config=cfg,
        transport=transport,
    )
    payload = record_to_payload(record)

    def _send(p: dict[str, Any]) -> dict[str, Any]:
        access_token, tenant_id = _ensure_valid_credentials(
            db, record.company_id, cfg, transport=transport
        )
        return _create_and_verify_xero_bill(
            p,
            access_token=access_token,
            tenant_id=tenant_id,
            account_code=str(cfg.get("account_code") or "400"),
            tax_type=str(cfg.get("tax_type") or "NONE"),
            transport=transport,
        )

    return deliver_with_guardrails(
        db,
        connector_name="xero",
        record=record,
        request_payload=payload,
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=_send,
    )


def verify_xero_connection(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Verify Xero configuration & live connectivity from Settings -> Test."""
    enabled, cfg = resolve_xero_config(db, company_id)
    if not enabled:
        return {"ok": False, "message": "Xero is not enabled yet."}
    transport = transport_for_composio_connector(
        company_id=company_id,
        provider="xero",
        connector_config=cfg,
        transport=transport,
    )
    if cfg.get("auth_method") != "composio" and (
        not cfg.get("client_id") or not cfg.get("client_secret")
    ):
        return {
            "ok": False,
            "message": "Xero client_id and client_secret are required.",
        }

    try:
        access_token, tenant_id = _ensure_valid_credentials(
            db, company_id, cfg, transport=transport
        )
        client_kwargs: dict[str, Any] = {"timeout": 10.0}
        if transport is not None:
            client_kwargs["transport"] = transport
        with httpx.Client(**client_kwargs) as client:
            resp = client.get(
                f"{XERO_API_BASE}/Invoices",
                headers=_xero_headers(access_token, tenant_id),
                params={"page": 1},
            )
            raise_for_http_status(resp, "Xero Invoices Check")
        return {
            "ok": True,
            "message": f"Connected to Xero tenant {tenant_id}.",
        }
    except Exception as exc:
        return {"ok": False, "message": f"Xero connection check failed: {exc}"}
