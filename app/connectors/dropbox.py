"""Dropbox connector: 1-Click OAuth 2.0 + read-only folder invoice intake.

Scopes (strictly read-only):
  files.metadata.read files.content.read (with token_access_type="offline")
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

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
from app.connectors.composio_client import transport_for_composio_connector
from app.connectors.intake_bridge import ingest_connector_file
from app.connectors.oauth import build_callback_redirect_uri
from app.db.models import Company
from app.graph.runner import run_pipeline

DROPBOX_AUTH_URL = "https://www.dropbox.com/oauth2/authorize"
DROPBOX_TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"
DROPBOX_RPC_BASE = "https://api.dropboxapi.com/2"
DROPBOX_CONTENT_BASE = "https://content.dropboxapi.com/2"
DROPBOX_SCOPES = "files.metadata.read files.content.read"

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


def _normalize_dropbox_path(folder_path: str) -> str:
    cleaned = (folder_path or "").strip()
    if not cleaned or cleaned == "/":
        return ""
    return "/" + cleaned.strip("/")


def resolve_dropbox_config(
    db: Session,
    company_id: uuid.UUID | None,
) -> tuple[bool, dict[str, Any]]:
    """Return `(enabled, config_dict)` for Dropbox respecting company isolation."""
    env_defaults = {
        "client_id": settings.dropbox_app_key.strip(),
        "client_secret": settings.dropbox_app_secret.strip(),
        "redirect_uri": build_callback_redirect_uri("dropbox"),
        "folder_path": "",
    }

    if company_id is not None:
        enabled, cfg = get_company_connector(db, company_id, "dropbox")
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


def build_dropbox_authorize_url(
    app_key: str,
    redirect_uri: str,
    *,
    state: str,
) -> str:
    """Build Dropbox OAuth 2.0 read-only consent URL with offline refresh token."""
    params = urlencode(
        {
            "client_id": app_key.strip(),
            "response_type": "code",
            "redirect_uri": redirect_uri.strip(),
            "scope": DROPBOX_SCOPES,
            "token_access_type": "offline",
            "state": state,
        }
    )
    return f"{DROPBOX_AUTH_URL}?{params}"


def exchange_dropbox_code(
    *,
    app_key: str,
    app_secret: str,
    code: str,
    redirect_uri: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Exchange Dropbox OAuth code for tokens and account email/name."""
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        tok_resp = client.post(
            DROPBOX_TOKEN_URL,
            data={
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri.strip(),
                "client_id": app_key.strip(),
                "client_secret": app_secret.strip(),
            },
        )
        raise_for_http_status(tok_resp, "Dropbox OAuth")
        tok_data = tok_resp.json() or {}
        access_token = str(tok_data.get("access_token") or "").strip()

        account_email = ""
        account_name = ""
        if access_token:
            acc_resp = client.post(
                f"{DROPBOX_RPC_BASE}/users/get_current_account",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if acc_resp.status_code == 200:
                acc = acc_resp.json() or {}
                account_email = str(acc.get("email") or "").strip()
                account_name = str(
                    (acc.get("name") or {}).get("display_name") or ""
                ).strip()

    expires_in = int(tok_data.get("expires_in") or 14400)
    return {
        "access_token": access_token,
        "refresh_token": str(tok_data.get("refresh_token") or "").strip(),
        "token_expires_at": int(time.time()) + expires_in - 60,
        "account_email": account_email,
        "account_name": account_name,
        "auth_mode": "oauth",
    }


def refresh_dropbox_tokens(
    *,
    app_key: str,
    app_secret: str,
    refresh_token: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Refresh an expired Dropbox access token."""
    if not refresh_token:
        raise PermanentConnectorError(
            "Dropbox refresh_token is missing. Please reconnect Dropbox."
        )

    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            DROPBOX_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": app_key.strip(),
                "client_secret": app_secret.strip(),
            },
        )
    raise_for_http_status(resp, "Dropbox Token Refresh")
    data = resp.json() or {}
    expires_in = int(data.get("expires_in") or 14400)
    return {
        "access_token": str(data.get("access_token") or "").strip(),
        "refresh_token": refresh_token,
        "token_expires_at": int(time.time()) + expires_in - 60,
    }


def _ensure_valid_dropbox_token(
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
        app_key = str(cfg.get("client_id") or settings.dropbox_app_key).strip()
        app_secret = str(cfg.get("client_secret") or settings.dropbox_app_secret).strip()
        if not app_key or not app_secret:
            raise PermanentConnectorError(
                "DROPBOX_APP_KEY and DROPBOX_APP_SECRET are required."
            )
        new_tokens = refresh_dropbox_tokens(
            app_key=app_key,
            app_secret=app_secret,
            refresh_token=refresh_token,
            transport=transport,
        )
        persist_connector_updates(db, company_id, "dropbox", new_tokens)
        access_token = new_tokens["access_token"]

    if not access_token:
        raise PermanentConnectorError(
            "Dropbox is not authorized yet. Click Connect on Dropbox."
        )
    return access_token


def list_dropbox_files(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    folder_path: str = "",
    max_items: int = 15,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Read-only listing of eligible invoice files in the configured Dropbox folder."""
    enabled, cfg = resolve_dropbox_config(db, company_id)
    if not enabled:
        return {
            "status": "not_available",
            "reason": "not_connected",
            "note": "Dropbox is not connected for this workspace.",
        }

    transport = transport_for_composio_connector(
        company_id=company_id,
        provider="dropbox",
        connector_config=cfg,
        transport=transport,
    )

    try:
        token = _ensure_valid_dropbox_token(db, company_id, cfg, transport=transport)
    except PermanentConnectorError as exc:
        return {"status": "not_available", "reason": "not_authorized", "note": str(exc)}

    target = _normalize_dropbox_path(folder_path or str(cfg.get("folder_path") or ""))
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    files: list[dict[str, Any]] = []
    with httpx.Client(**client_kwargs) as client:
        resp = client.post(
            f"{DROPBOX_RPC_BASE}/files/list_folder",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json={"path": target, "recursive": False, "limit": max_items},
        )
        raise_for_http_status(resp, "Dropbox List Folder")
        for entry in (resp.json() or {}).get("entries") or []:
            if entry.get(".tag") != "file":
                continue
            name = str(entry.get("name") or "")
            if Path(name).suffix.lower() not in _SUPPORTED_EXTENSIONS:
                continue
            files.append(
                {
                    "id": entry.get("id"),
                    "name": name,
                    "path": entry.get("path_lower") or entry.get("path_display"),
                    "size": entry.get("size"),
                    "modified": entry.get("server_modified"),
                }
            )

    return {"status": "ok", "folder": target or "/", "files": files[:max_items]}


def sync_dropbox_invoices(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    actor: str = "system",
    folder_path: str = "",
    max_items: int = 15,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any = run_pipeline,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Download eligible invoice files from Dropbox and queue into Ledgewise."""
    enabled, cfg = resolve_dropbox_config(db, company_id)
    if not enabled:
        return {
            "ok": False,
            "message": "Dropbox is not connected for this workspace.",
            "queued": [],
            "skipped": [],
            "errors": [],
        }

    transport = transport_for_composio_connector(
        company_id=company_id,
        provider="dropbox",
        connector_config=cfg,
        transport=transport,
    )
    token = _ensure_valid_dropbox_token(db, company_id, cfg, transport=transport)
    listing = list_dropbox_files(
        db,
        company_id,
        folder_path=folder_path,
        max_items=max_items,
        transport=transport,
    )
    if listing.get("status") != "ok":
        return {
            "ok": False,
            "message": listing.get("note") or "Could not list Dropbox folder.",
            "queued": [],
            "skipped": [],
            "errors": [],
        }

    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[str] = []

    client_kwargs: dict[str, Any] = {"timeout": 20.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        for f in listing.get("files") or []:
            fpath = str(f.get("path") or "")
            fname = str(f.get("name") or "invoice.pdf")
            dl = client.post(
                f"{DROPBOX_CONTENT_BASE}/files/download",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Dropbox-API-Arg": json.dumps({"path": fpath}),
                },
            )
            if dl.status_code != 200:
                errors.append(f"Dropbox '{fname}': HTTP {dl.status_code}")
                continue

            res = ingest_connector_file(
                db,
                company_id=company_id,
                source_connector="dropbox",
                filename=fname,
                content=dl.content,
                actor=actor,
                source_ref=f"dropbox:{f.get('id') or fpath}",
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


def verify_dropbox_connection(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Verify Dropbox OAuth token from Settings -> Test."""
    enabled, cfg = resolve_dropbox_config(db, company_id)
    if not enabled:
        return {"ok": False, "message": "Dropbox is not enabled yet."}

    try:
        transport = transport_for_composio_connector(
            company_id=company_id,
            provider="dropbox",
            connector_config=cfg,
            transport=transport,
        )
        token = _ensure_valid_dropbox_token(db, company_id, cfg, transport=transport)
        client_kwargs: dict[str, Any] = {"timeout": 10.0}
        if transport is not None:
            client_kwargs["transport"] = transport
        with httpx.Client(**client_kwargs) as client:
            resp = client.post(
                f"{DROPBOX_RPC_BASE}/users/get_current_account",
                headers={"Authorization": f"Bearer {token}"},
            )
            raise_for_http_status(resp, "Dropbox Account Check")
            acc = resp.json() or {}
            who = acc.get("email") or (acc.get("name") or {}).get("display_name") or "Dropbox"
        return {"ok": True, "message": f"Connected to Dropbox ({who})."}
    except Exception as exc:
        return {"ok": False, "message": f"Dropbox connection check failed: {exc}"}
