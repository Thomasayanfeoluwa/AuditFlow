"""Microsoft 365 (Graph API) connector: OneDrive, SharePoint & Outlook read-only intake.

Scopes (strictly read-only):
  offline_access User.Read Files.Read.All Sites.Read.All Mail.Read
"""

from __future__ import annotations

import base64
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.base import (
    PermanentConnectorError,
    get_company_connector,
    persist_connector_updates,
    raise_for_http_status,
)
from app.connectors.intake_bridge import ingest_connector_file
from app.connectors.oauth import build_callback_redirect_uri
from app.db.models import Company
from app.graph.runner import run_pipeline

GRAPH_API_BASE = "https://graph.microsoft.com/v1.0"
MICROSOFT_SCOPES = (
    "offline_access User.Read Files.Read.All Sites.Read.All Mail.Read"
)
_SUPPORTED_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".tiff",
        ".tif",
        ".bmp",
        ".docx",
        ".xlsx",
        ".csv",
        ".txt",
    }
)


def _ms_auth_url(tenant_id: str) -> str:
    tenant = (tenant_id or "common").strip() or "common"
    return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize"


def _ms_token_url(tenant_id: str) -> str:
    tenant = (tenant_id or "common").strip() or "common"
    return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"


def resolve_microsoft_config(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, dict[str, Any]]:
    """Return `(enabled, config_dict)` for Microsoft 365 respecting company isolation."""
    env_defaults = {
        "client_id": settings.microsoft_client_id.strip(),
        "client_secret": settings.microsoft_client_secret.strip(),
        "tenant_id": settings.microsoft_tenant_id.strip() or "common",
        "redirect_uri": build_callback_redirect_uri("microsoft"),
        "folder_path": "",
    }

    if company_id is not None:
        enabled, cfg = get_company_connector(db, company_id, "microsoft")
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


def build_microsoft_authorize_url(
    client_id: str,
    redirect_uri: str,
    *,
    state: str,
    tenant_id: str = "common",
) -> str:
    """Build Microsoft Entra OAuth 2.0 read-only consent URL."""
    params = urlencode(
        {
            "client_id": client_id.strip(),
            "response_type": "code",
            "redirect_uri": redirect_uri.strip(),
            "response_mode": "query",
            "scope": MICROSOFT_SCOPES,
            "state": state,
            "prompt": "select_account",
        }
    )
    return f"{_ms_auth_url(tenant_id)}?{params}"


def exchange_microsoft_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    tenant_id: str = "common",
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Exchange Microsoft Entra OAuth code for tokens and signed-in profile."""
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        tok_resp = client.post(
            _ms_token_url(tenant_id),
            data={
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "scope": MICROSOFT_SCOPES,
                "code": code,
                "redirect_uri": redirect_uri.strip(),
                "grant_type": "authorization_code",
            },
        )
        raise_for_http_status(tok_resp, "Microsoft OAuth")
        tok_data = tok_resp.json() or {}
        access_token = str(tok_data.get("access_token") or "").strip()

        profile_resp = client.get(
            f"{GRAPH_API_BASE}/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        account_email = ""
        account_name = ""
        if profile_resp.status_code == 200:
            prof = profile_resp.json() or {}
            account_email = str(
                prof.get("mail") or prof.get("userPrincipalName") or ""
            ).strip()
            account_name = str(prof.get("displayName") or "").strip()

    expires_in = int(tok_data.get("expires_in") or 3600)
    return {
        "access_token": access_token,
        "refresh_token": str(tok_data.get("refresh_token") or "").strip(),
        "token_expires_at": int(time.time()) + expires_in - 60,
        "account_email": account_email,
        "account_name": account_name,
        "auth_mode": "oauth",
    }


def refresh_microsoft_tokens(
    *,
    client_id: str,
    client_secret: str,
    refresh_token: str,
    tenant_id: str = "common",
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Refresh an expired Microsoft Graph access token."""
    if not refresh_token:
        raise PermanentConnectorError(
            "Microsoft refresh_token is missing. Please reconnect Microsoft 365."
        )

    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            _ms_token_url(tenant_id),
            data={
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "scope": MICROSOFT_SCOPES,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
    raise_for_http_status(resp, "Microsoft Token Refresh")
    data = resp.json() or {}
    expires_in = int(data.get("expires_in") or 3600)
    return {
        "access_token": str(data.get("access_token") or "").strip(),
        "refresh_token": str(data.get("refresh_token") or refresh_token).strip(),
        "token_expires_at": int(time.time()) + expires_in - 60,
    }


def _ensure_valid_ms_token(
    db: Session,
    company_id: uuid.UUID | None,
    cfg: dict[str, Any],
    *,
    transport: httpx.BaseTransport | None = None,
) -> str:
    access_token = str(cfg.get("access_token") or "").strip()
    refresh_token = str(cfg.get("refresh_token") or "").strip()
    tenant_id = str(cfg.get("tenant_id") or settings.microsoft_tenant_id or "common")
    expires_at = int(cfg.get("token_expires_at") or 0)

    needs_refresh = (not access_token) or (expires_at and time.time() >= expires_at)
    if needs_refresh and refresh_token:
        client_id = str(cfg.get("client_id") or settings.microsoft_client_id).strip()
        client_secret = str(
            cfg.get("client_secret") or settings.microsoft_client_secret
        ).strip()
        if not client_id or not client_secret:
            raise PermanentConnectorError(
                "MICROSOFT_CLIENT_ID and MICROSOFT_CLIENT_SECRET are required."
            )
        new_tokens = refresh_microsoft_tokens(
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh_token,
            tenant_id=tenant_id,
            transport=transport,
        )
        persist_connector_updates(db, company_id, "microsoft", new_tokens)
        access_token = new_tokens["access_token"]

    if not access_token:
        raise PermanentConnectorError(
            "Microsoft 365 is not authorized yet. Click Connect on Microsoft 365."
        )
    return access_token


def _onedrive_children_url(folder_path: str) -> str:
    cleaned = (folder_path or "").strip().strip("/")
    if not cleaned:
        return f"{GRAPH_API_BASE}/me/drive/root/children"
    encoded = quote(cleaned, safe="/")
    return f"{GRAPH_API_BASE}/me/drive/root:/{encoded}:/children"


def list_microsoft_sources(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    folder_path: str = "",
    max_items: int = 10,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Read-only listing of available OneDrive files and Outlook invoice emails."""
    enabled, cfg = resolve_microsoft_config(db, company_id)
    if not enabled:
        return {
            "status": "not_available",
            "reason": "not_connected",
            "note": "Microsoft 365 is not connected for this workspace.",
        }

    try:
        token = _ensure_valid_ms_token(db, company_id, cfg, transport=transport)
    except PermanentConnectorError as exc:
        return {"status": "not_available", "reason": "not_authorized", "note": str(exc)}

    headers = {"Authorization": f"Bearer {token}"}
    folder = folder_path or str(cfg.get("folder_path") or "")
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    drive_items: list[dict[str, Any]] = []
    mail_items: list[dict[str, Any]] = []

    with httpx.Client(**client_kwargs) as client:
        drv_resp = client.get(
            _onedrive_children_url(folder),
            headers=headers,
            params={"$top": max_items},
        )
        if drv_resp.status_code == 200:
            for item in (drv_resp.json() or {}).get("value") or []:
                if "file" not in item:
                    continue
                name = str(item.get("name") or "")
                if Path(name).suffix.lower() not in _SUPPORTED_EXTENSIONS:
                    continue
                drive_items.append(
                    {
                        "id": item.get("id"),
                        "name": name,
                        "size": item.get("size"),
                        "last_modified": item.get("lastModifiedDateTime"),
                    }
                )

        mail_resp = client.get(
            f"{GRAPH_API_BASE}/me/messages",
            headers=headers,
            params={
                "$filter": "hasAttachments eq true",
                "$top": max_items,
                "$select": "id,subject,receivedDateTime,from,hasAttachments",
            },
        )
        if mail_resp.status_code == 200:
            for msg in (mail_resp.json() or {}).get("value") or []:
                sender = (
                    ((msg.get("from") or {}).get("emailAddress") or {}).get("address")
                    or ""
                )
                mail_items.append(
                    {
                        "id": msg.get("id"),
                        "subject": str(msg.get("subject") or "")[:120],
                        "from": sender,
                        "received_at": msg.get("receivedDateTime"),
                    }
                )

    return {
        "status": "ok",
        "onedrive_files": drive_items,
        "outlook_messages_with_attachments": mail_items,
    }


def sync_microsoft_invoices(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    actor: str = "system",
    folder_path: str = "",
    include_onedrive: bool = True,
    include_outlook: bool = True,
    max_items: int = 10,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any = run_pipeline,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Pull eligible invoice files from OneDrive and Outlook into AuditFlow intake."""
    enabled, cfg = resolve_microsoft_config(db, company_id)
    if not enabled:
        return {
            "ok": False,
            "message": "Microsoft 365 is not connected for this workspace.",
            "queued": [],
            "skipped": [],
            "errors": [],
        }

    token = _ensure_valid_ms_token(db, company_id, cfg, transport=transport)
    headers = {"Authorization": f"Bearer {token}"}
    folder = folder_path or str(cfg.get("folder_path") or "")

    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[str] = []

    client_kwargs: dict[str, Any] = {"timeout": 20.0, "follow_redirects": True}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        if include_onedrive:
            drv_resp = client.get(
                _onedrive_children_url(folder),
                headers=headers,
                params={"$top": max_items},
            )
            raise_for_http_status(drv_resp, "Microsoft OneDrive List")
            for item in (drv_resp.json() or {}).get("value") or []:
                if "file" not in item:
                    continue
                fname = str(item.get("name") or "")
                if Path(fname).suffix.lower() not in _SUPPORTED_EXTENSIONS:
                    continue
                item_id = str(item.get("id") or "")
                dl = client.get(
                    f"{GRAPH_API_BASE}/me/drive/items/{item_id}/content",
                    headers=headers,
                )
                if dl.status_code != 200:
                    errors.append(f"OneDrive '{fname}': HTTP {dl.status_code}")
                    continue
                res = ingest_connector_file(
                    db,
                    company_id=company_id,
                    source_connector="microsoft_onedrive",
                    filename=fname,
                    content=dl.content,
                    actor=actor,
                    source_ref=f"onedrive:{item_id}",
                    background_tasks=background_tasks,
                    pipeline_fn=pipeline_fn,
                )
                if res["status"] == "queued":
                    queued.append(res)
                else:
                    skipped.append(res)

        if include_outlook:
            mail_resp = client.get(
                f"{GRAPH_API_BASE}/me/messages",
                headers=headers,
                params={
                    "$filter": "hasAttachments eq true",
                    "$top": max_items,
                    "$select": "id,subject",
                },
            )
            raise_for_http_status(mail_resp, "Microsoft Outlook List")
            for msg in (mail_resp.json() or {}).get("value") or []:
                msg_id = str(msg.get("id") or "")
                att_resp = client.get(
                    f"{GRAPH_API_BASE}/me/messages/{msg_id}/attachments",
                    headers=headers,
                )
                if att_resp.status_code != 200:
                    errors.append(f"Outlook msg '{msg_id}': HTTP {att_resp.status_code}")
                    continue
                for att in (att_resp.json() or {}).get("value") or []:
                    if att.get("isInline"):
                        continue
                    fname = str(att.get("name") or "")
                    if Path(fname).suffix.lower() not in _SUPPORTED_EXTENSIONS:
                        continue
                    raw_b64 = str(att.get("contentBytes") or "")
                    if not raw_b64:
                        continue
                    content = base64.b64decode(raw_b64)
                    res = ingest_connector_file(
                        db,
                        company_id=company_id,
                        source_connector="microsoft_outlook",
                        filename=fname,
                        content=content,
                        actor=actor,
                        source_ref=f"outlook:{msg_id}:{att.get('id', '')}",
                        background_tasks=background_tasks,
                        pipeline_fn=pipeline_fn,
                    )
                    if res["status"] == "queued":
                        queued.append(res)
                    else:
                        skipped.append(res)

    return {
        "ok": True,
        "queued_count": len(queued),
        "skipped_count": len(skipped),
        "queued": queued,
        "skipped": skipped,
        "errors": errors,
    }


def verify_microsoft_connection(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Verify Microsoft Graph OAuth token from Settings -> Test."""
    enabled, cfg = resolve_microsoft_config(db, company_id)
    if not enabled:
        return {"ok": False, "message": "Microsoft 365 is not enabled yet."}

    try:
        token = _ensure_valid_ms_token(db, company_id, cfg, transport=transport)
        client_kwargs: dict[str, Any] = {"timeout": 10.0}
        if transport is not None:
            client_kwargs["transport"] = transport
        with httpx.Client(**client_kwargs) as client:
            resp = client.get(
                f"{GRAPH_API_BASE}/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            raise_for_http_status(resp, "Microsoft Graph Profile")
            prof = resp.json() or {}
            who = prof.get("mail") or prof.get("userPrincipalName") or "Microsoft 365"
        return {"ok": True, "message": f"Connected to Microsoft 365 ({who})."}
    except Exception as exc:
        return {"ok": False, "message": f"Microsoft 365 check failed: {exc}"}
