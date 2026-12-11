"""Google Sheets connector: 1-Click Google OAuth (Sheets API v4) + Apps Script fallback.

Security & reliability rules:
  - OAuth scopes strictly limited to `spreadsheets` + `drive.file` ($0 verification, no CASA audit).
  - Never stores tokens, `webhook_url`, or `shared_token` in `connector_log`.
  - Neutralizes spreadsheet formula prefixes (=, +, -, @) and uses `valueInputOption=RAW`.
  - Enforces approval + idempotency + retries via `deliver_with_guardrails()`.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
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

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"
GOOGLE_SHEETS_SCOPES = (
    "https://www.googleapis.com/auth/spreadsheets "
    "https://www.googleapis.com/auth/drive.file"
)
_SHEET_HEADERS = [
    "Record ID",
    "Vendor",
    "Invoice Number",
    "Invoice Date",
    "Currency",
    "Subtotal",
    "Tax",
    "Total",
    "Status",
    "Filename",
    "Recorded At",
]


def _safe_cell(value: Any) -> str:
    """Prevent spreadsheet formula injection on untrusted text values."""
    text = str(value or "").strip()
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def resolve_sheets_config(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, dict[str, Any]]:
    """Return `(enabled, config_dict)` for Google Sheets respecting company isolation."""
    if company_id is not None:
        enabled, cfg = get_company_connector(db, company_id, "sheets")
        if enabled or cfg:
            return enabled, cfg

        company = db.get(Company, company_id)
        if company is not None and company.is_creator and settings.sheet_webhook_url:
            return (
                True,
                {
                    "webhook_url": settings.sheet_webhook_url.strip(),
                    "shared_token": settings.sheet_webhook_token.strip(),
                },
            )
        return False, {}

    return False, {}


def resolve_sheets_settings(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, str, str]:
    """Return `(enabled, webhook_url, shared_token)` for legacy Apps Script mode."""
    enabled, cfg = resolve_sheets_config(db, company_id)
    url = str(cfg.get("webhook_url") or "").strip()
    token = str(cfg.get("shared_token") or "").strip()
    return enabled, url, token


def build_sheets_authorize_url(
    client_id: str,
    redirect_uri: str,
    *,
    state: str,
) -> str:
    """Build Google OAuth 2.0 consent URL for Sheets + drive.file."""
    params = urlencode(
        {
            "client_id": client_id.strip(),
            "redirect_uri": redirect_uri.strip(),
            "response_type": "code",
            "scope": GOOGLE_SHEETS_SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )
    return f"{GOOGLE_AUTH_URL}?{params}"


def exchange_sheets_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Exchange Google OAuth code for access and refresh tokens."""
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "redirect_uri": redirect_uri.strip(),
                "grant_type": "authorization_code",
            },
        )
    raise_for_http_status(resp, "Google Sheets OAuth")
    data = resp.json() or {}
    expires_in = int(data.get("expires_in") or 3600)
    return {
        "access_token": str(data.get("access_token") or "").strip(),
        "refresh_token": str(data.get("refresh_token") or "").strip(),
        "token_expires_at": int(time.time()) + expires_in - 60,
        "auth_mode": "oauth",
    }


def refresh_sheets_tokens(
    *,
    client_id: str,
    client_secret: str,
    refresh_token: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Refresh an expired Google OAuth access token."""
    if not refresh_token:
        raise PermanentConnectorError(
            "Google Sheets refresh_token is missing. Please reconnect Google Sheets."
        )

    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "grant_type": "refresh_token",
            },
        )
    raise_for_http_status(resp, "Google Sheets Token Refresh")
    data = resp.json() or {}
    expires_in = int(data.get("expires_in") or 3600)
    return {
        "access_token": str(data.get("access_token") or "").strip(),
        "refresh_token": str(data.get("refresh_token") or refresh_token).strip(),
        "token_expires_at": int(time.time()) + expires_in - 60,
    }


def ensure_ledgewise_spreadsheet(
    access_token: str,
    *,
    title: str = "Ledgewise Ledger",
    sheet_title: str = "Invoices",
    transport: httpx.BaseTransport | None = None,
) -> dict[str, str]:
    """Create an Ledgewise Ledger spreadsheet with header row via Sheets API v4."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        create_resp = client.post(
            GOOGLE_SHEETS_API_BASE,
            headers=headers,
            json={
                "properties": {"title": title},
                "sheets": [{"properties": {"title": sheet_title}}],
            },
        )
        raise_for_http_status(create_resp, "Google Sheets Create")
        created = create_resp.json() or {}
        spreadsheet_id = str(created.get("spreadsheetId") or "").strip()
        spreadsheet_url = str(created.get("spreadsheetUrl") or "").strip()
        if not spreadsheet_id:
            raise PermanentConnectorError(
                "Google Sheets did not return a spreadsheetId."
            )

        hdr_resp = client.put(
            f"{GOOGLE_SHEETS_API_BASE}/{spreadsheet_id}/values/{sheet_title}!A1:K1",
            headers=headers,
            params={"valueInputOption": "RAW"},
            json={"values": [_SHEET_HEADERS]},
        )
        raise_for_http_status(hdr_resp, "Google Sheets Header Write")

    return {
        "spreadsheet_id": spreadsheet_id,
        "spreadsheet_url": spreadsheet_url,
        "sheet_title": sheet_title,
    }


def _ensure_valid_sheets_token(
    db: Session,
    company_id: uuid.UUID | None,
    cfg: dict[str, Any],
    *,
    transport: httpx.BaseTransport | None = None,
) -> str:
    if str(cfg.get("auth_method") or "").lower() == "composio":
        return ""

    access_token = str(cfg.get("access_token") or "").strip()
    refresh_token = str(cfg.get("refresh_token") or "").strip()
    expires_at = int(cfg.get("token_expires_at") or 0)

    needs_refresh = (not access_token) or (expires_at and time.time() >= expires_at)
    if needs_refresh and refresh_token:
        client_id = str(cfg.get("client_id") or settings.google_client_id).strip()
        client_secret = str(
            cfg.get("client_secret") or settings.google_client_secret
        ).strip()
        if not client_id or not client_secret:
            raise PermanentConnectorError(
                "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are required to refresh token."
            )
        new_tokens = refresh_sheets_tokens(
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh_token,
            transport=transport,
        )
        persist_connector_updates(db, company_id, "sheets", new_tokens)
        access_token = new_tokens["access_token"]

    if not access_token:
        raise PermanentConnectorError(
            "Google Sheets is not authorized yet. Click Connect on Google Sheets."
        )
    return access_token


def build_sheet_row(payload: dict[str, Any]) -> dict[str, Any]:
    """Build the clean, formula-safe row dictionary sent to Google Sheets."""
    return {
        "record_id": str(payload.get("record_id") or ""),
        "vendor": _safe_cell(payload.get("vendor") or ""),
        "invoice_number": _safe_cell(payload.get("invoice_number") or ""),
        "invoice_date": str(payload.get("invoice_date") or ""),
        "currency": _safe_cell(payload.get("currency") or ""),
        "subtotal": payload.get("subtotal") or "0.00",
        "tax": payload.get("tax") or "0.00",
        "total": payload.get("total") or "0.00",
        "status": str(payload.get("status") or ""),
        "filename": _safe_cell(payload.get("filename") or ""),
    }


def append_row_via_sheets_api(
    access_token: str,
    spreadsheet_id: str,
    row: dict[str, Any],
    *,
    sheet_title: str = "Invoices",
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Append a formula-safe row using Google Sheets API v4 (RAW value input)."""
    values = [
        [
            str(row.get("record_id") or ""),
            _safe_cell(row.get("vendor") or ""),
            _safe_cell(row.get("invoice_number") or ""),
            str(row.get("invoice_date") or ""),
            _safe_cell(row.get("currency") or ""),
            str(row.get("subtotal") or "0.00"),
            str(row.get("tax") or "0.00"),
            str(row.get("total") or "0.00"),
            _safe_cell(row.get("status") or ""),
            _safe_cell(row.get("filename") or ""),
            datetime.now(UTC).isoformat(timespec="seconds"),
        ]
    ]
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            f"{GOOGLE_SHEETS_API_BASE}/{spreadsheet_id}/values/{sheet_title}!A:K:append",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            params={
                "valueInputOption": "RAW",
                "insertDataOption": "INSERT_ROWS",
            },
            json={"values": values},
        )
    raise_for_http_status(resp, "Google Sheets API")
    data = resp.json() or {}
    updates = data.get("updates") or {}
    updated_range = str(updates.get("updatedRange") or "")
    return {
        "spreadsheet_id": spreadsheet_id,
        "updated_range": updated_range,
        "external_id": f"{spreadsheet_id}:{updated_range}" if updated_range else spreadsheet_id,
    }


def post_sheets_webhook(
    webhook_url: str,
    shared_token: str,
    body: dict[str, Any],
    *,
    timeout_seconds: float = 15.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """POST a row (or ping) to the Google Apps Script Web App."""
    url = (webhook_url or "").strip()
    if not (url.startswith("https://") or url.startswith("http://")):
        raise PermanentConnectorError(
            "Google Sheets webhook URL must start with https:// or http://"
        )
    if not (shared_token or "").strip():
        raise PermanentConnectorError(
            "Google Sheets shared_token is required for security."
        )

    wire_payload = {**body, "token": shared_token.strip()}
    client_kwargs: dict[str, Any] = {
        "timeout": timeout_seconds,
        "follow_redirects": True,
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(url, json=wire_payload)
    raise_for_http_status(resp, "Google Sheets")

    try:
        data = resp.json()
    except Exception:
        data = {"status_code": resp.status_code, "raw": (resp.text or "")[:200]}

    if isinstance(data, dict) and data.get("ok") is False:
        raise PermanentConnectorError(
            str(data.get("error") or "Google Sheets script rejected the request.")
        )

    return data if isinstance(data, dict) else {"result": data}


def send_to_sheets(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    """Append an approved invoice row to Google Sheets (OAuth API or Apps Script)."""
    enabled, cfg = resolve_sheets_config(db, record.company_id)
    if not enabled:
        return ConnectorResult(
            ok=True,
            status="skipped",
            connector_name="sheets",
            response_payload={"reason": "connector_disabled"},
        )

    transport = transport_for_composio_connector(
        company_id=record.company_id,
        provider="sheets",
        connector_config=cfg,
        transport=transport,
    )
    has_oauth = cfg.get("auth_method") == "composio" or bool(
        cfg.get("access_token") or cfg.get("refresh_token")
    )
    webhook_url = str(cfg.get("webhook_url") or "").strip()
    shared_token = str(cfg.get("shared_token") or "").strip()

    if not has_oauth and (not webhook_url or not shared_token):
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name="sheets",
            error_message=(
                "Google Sheets is enabled but not authorized yet. "
                "Click Connect on Google Sheets."
            ),
        )

    base_payload = record_to_payload(record)
    row_data = build_sheet_row(base_payload)

    def _send_oauth(row: dict[str, Any]) -> dict[str, Any]:
        token = _ensure_valid_sheets_token(
            db, record.company_id, cfg, transport=transport
        )
        spreadsheet_id = str(cfg.get("spreadsheet_id") or "").strip()
        sheet_title = str(cfg.get("sheet_title") or "Invoices").strip()
        if not spreadsheet_id:
            created = ensure_ledgewise_spreadsheet(token, transport=transport)
            persist_connector_updates(db, record.company_id, "sheets", created)
            spreadsheet_id = created["spreadsheet_id"]
            sheet_title = created["sheet_title"]
        return append_row_via_sheets_api(
            token,
            spreadsheet_id,
            row,
            sheet_title=sheet_title,
            transport=transport,
        )

    send_fn = (
        _send_oauth
        if has_oauth
        else (
            lambda row: post_sheets_webhook(
                webhook_url,
                shared_token,
                {"action": "append_row", "row": row},
                transport=transport,
            )
        )
    )

    return deliver_with_guardrails(
        db,
        connector_name="sheets",
        record=record,
        request_payload=row_data,
        require_approved=True,
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        send_fn=send_fn,
    )


def verify_sheets_webhook(
    webhook_url: str,
    shared_token: str,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Verify the Apps Script Web App URL and shared token from Settings -> Test."""
    if not (webhook_url or "").strip() or not (shared_token or "").strip():
        return {
            "ok": False,
            "message": "Google Sheets webhook URL and shared token are both required.",
        }
    try:
        post_sheets_webhook(
            webhook_url,
            shared_token,
            {"action": "ping"},
            transport=transport,
        )
        return {"ok": True, "message": "Google Sheets connection verified."}
    except Exception as exc:
        return {"ok": False, "message": f"Google Sheets test failed: {exc}"}


def verify_sheets_connection(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Verify Google Sheets (OAuth spreadsheet access or legacy Apps Script webhook)."""
    enabled, cfg = resolve_sheets_config(db, company_id)
    if not enabled:
        return {"ok": False, "message": "Google Sheets is not enabled yet."}

    transport = transport_for_composio_connector(
        company_id=company_id,
        provider="sheets",
        connector_config=cfg,
        transport=transport,
    )
    if cfg.get("auth_method") == "composio" or cfg.get("access_token") or cfg.get(
        "refresh_token"
    ):
        try:
            token = _ensure_valid_sheets_token(
                db, company_id, cfg, transport=transport
            )
            spreadsheet_id = str(cfg.get("spreadsheet_id") or "").strip()
            if not spreadsheet_id:
                created = ensure_ledgewise_spreadsheet(token, transport=transport)
                persist_connector_updates(db, company_id, "sheets", created)
                spreadsheet_id = created["spreadsheet_id"]
            else:
                client_kwargs: dict[str, Any] = {"timeout": 10.0}
                if transport is not None:
                    client_kwargs["transport"] = transport
                with httpx.Client(**client_kwargs) as client:
                    resp = client.get(
                        f"{GOOGLE_SHEETS_API_BASE}/{spreadsheet_id}",
                        headers={"Authorization": f"Bearer {token}"},
                        params={"fields": "spreadsheetId,properties.title"},
                    )
                    raise_for_http_status(resp, "Google Sheets Verify")
            return {
                "ok": True,
                "message": f"Google Sheets connected (Ledger ID: {spreadsheet_id}).",
            }
        except Exception as exc:
            return {"ok": False, "message": f"Google Sheets test failed: {exc}"}

    return verify_sheets_webhook(
        str(cfg.get("webhook_url") or ""),
        str(cfg.get("shared_token") or ""),
        transport=transport,
    )


ensure_auditflow_spreadsheet = ensure_ledgewise_spreadsheet
