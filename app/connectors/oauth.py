"""Shared 1-click OAuth helpers: HMAC state, popup postMessage, encrypted persistence."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import time
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.crypto import decrypt_config, encrypt_config
from app.db.models import AuditEvent, CompanyConnector


class OAuthStateError(ValueError):
    """Raised when an OAuth state parameter is invalid, tampered, or expired."""


def build_callback_redirect_uri(provider: str) -> str:
    """Return the backend OAuth callback URL for a given connector provider."""
    if provider == "xero" and settings.xero_redirect_uri.strip():
        return settings.xero_redirect_uri.strip()
    base = settings.oauth_redirect_base_url.rstrip("/")
    return f"{base}/connect/{provider}/callback"


def sign_oauth_state(
    company_id: str,
    actor_email: str,
    provider: str,
    *,
    ttl_seconds: int = 600,
) -> str:
    """Create a short-lived HMAC-SHA256 signed OAuth state bound to company + provider."""
    payload = json.dumps(
        {
            "company_id": company_id,
            "actor": actor_email,
            "provider": provider,
            "exp": int(time.time()) + ttl_seconds,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(
        settings.auth_secret.encode("utf-8"),
        b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{b64}.{sig}"


def verify_oauth_state(
    state: str,
    *,
    expected_provider: str | None = None,
) -> dict[str, Any]:
    """Verify HMAC signature, expiry, and optional provider binding on OAuth state."""
    if not state or "." not in state:
        raise OAuthStateError("Invalid OAuth state")
    b64, sig = state.rsplit(".", 1)
    expected_sig = hmac.new(
        settings.auth_secret.encode("utf-8"),
        b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        raise OAuthStateError("Invalid OAuth state signature")

    pad = "=" * (-len(b64) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
    except Exception as exc:
        raise OAuthStateError("Malformed OAuth state payload") from exc

    if int(data.get("exp", 0)) < int(time.time()):
        raise OAuthStateError("OAuth state expired")

    if expected_provider and data.get("provider") not in (None, expected_provider):
        raise OAuthStateError("OAuth state provider mismatch")

    return data


def save_oauth_connection(
    db: Session,
    *,
    company_id: uuid.UUID,
    connector_type: str,
    actor: str,
    updates: dict[str, Any],
    event_type: str | None = None,
    audit_payload: dict[str, Any] | None = None,
) -> CompanyConnector:
    """Merge OAuth tokens/metadata, Fernet-encrypt secrets, enable, and audit."""
    row = db.scalar(
        select(CompanyConnector).where(
            CompanyConnector.company_id == company_id,
            CompanyConnector.connector_type == connector_type,
        )
    )
    existing_plain = decrypt_config(row.config if row else {})
    merged_plain = {**existing_plain, **updates}
    encrypted_cfg = encrypt_config(merged_plain)

    if row is None:
        row = CompanyConnector(
            company_id=company_id,
            connector_type=connector_type,
            enabled=True,
            config=encrypted_cfg,
        )
        db.add(row)
    else:
        row.enabled = True
        row.config = encrypted_cfg

    db.add(
        AuditEvent(
            company_id=company_id,
            event_type=event_type or f"{connector_type}.connected",
            actor=actor,
            payload=audit_payload or {"connector": connector_type},
        )
    )
    db.commit()
    db.refresh(row)
    return row


def disconnect_company_connector(
    db: Session,
    *,
    company_id: uuid.UUID,
    connector_type: str,
    actor: str,
) -> bool:
    """Wipe stored credentials/config and disable a company's connector."""
    row = db.scalar(
        select(CompanyConnector).where(
            CompanyConnector.company_id == company_id,
            CompanyConnector.connector_type == connector_type,
        )
    )
    if row is not None:
        row.enabled = False
        row.config = {}

    db.add(
        AuditEvent(
            company_id=company_id,
            event_type=f"{connector_type}.disconnected",
            actor=actor,
            payload={"connector": connector_type},
        )
    )
    db.commit()
    return row is not None


def render_oauth_popup_html(
    *,
    provider: str,
    title: str,
    subtitle: str = "",
    ok: bool = True,
) -> str:
    """Render an XSS-safe callback page that notifies the parent window and closes."""
    safe_title = html.escape(title)
    safe_subtitle = html.escape(subtitle)
    msg_type = "connector_connected" if ok else "connector_error"
    js_payload = json.dumps(
        {"type": msg_type, "provider": provider, "message": title}
    )
    accent = "#0f766e" if ok else "#be123c"
    bg = "#f0fdfa" if ok else "#fff1f2"
    border = "#99f6e4" if ok else "#fecdd3"
    auto_close_js = "setTimeout(function(){window.close();},600);" if ok else ""

    return (
        "<!doctype html><html><head><meta charset='utf-8'/>"
        f"<title>{safe_title}</title></head>"
        "<body style='font-family:system-ui,-apple-system,sans-serif;"
        "display:flex;align-items:center;justify-content:center;"
        "min-height:90vh;margin:0;background:#f8fafc;color:#0f172a;'>"
        f"<div style='max-width:420px;padding:24px;border-radius:12px;"
        f"background:{bg};border:1px solid {border};text-align:center;'>"
        f"<h2 style='margin:0 0 8px;color:{accent};font-size:18px;'>{safe_title}</h2>"
        f"<p style='margin:0 0 16px;font-size:14px;color:#334155;'>{safe_subtitle}</p>"
        "<button type='button' onclick='window.close()' "
        "style='padding:8px 16px;border:none;border-radius:8px;cursor:pointer;"
        f"background:{accent};color:#fff;font-weight:600;font-size:13px;'>"
        "Close Window</button></div>"
        "<script>"
        "try{"
        f"if(window.opener){{window.opener.postMessage({js_payload},'*');}}"
        "}catch(e){}"
        f"{auto_close_js}"
        "</script></body></html>"
    )
