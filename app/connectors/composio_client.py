"""Composio Managed Auth & tool execution adapter for AuditFlow connectors."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from composio import Composio
from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.oauth import save_oauth_connection
from app.db.models import CompanyConnector

logger = logging.getLogger("app.connectors.composio")

# Maps AuditFlow connector keys -> (settings attribute, display label, toolkit slug)
COMPOSIO_PROVIDERS: dict[str, tuple[str, str, str]] = {
    "gmail": ("composio_auth_config_gmail", "Gmail", "gmail"),
    "notion": ("composio_auth_config_notion", "Notion", "notion"),
    "slack": ("composio_auth_config_slack", "Slack", "slack"),
    "sheets": ("composio_auth_config_sheets", "Google Sheets", "googlesheets"),
    "dropbox": ("composio_auth_config_dropbox", "Dropbox", "dropbox"),
    "quickbooks": ("composio_auth_config_quickbooks", "QuickBooks Online", "quickbooks"),
    "outlook": ("composio_auth_config_outlook", "Microsoft Outlook", "outlook"),
    "onedrive": ("composio_auth_config_onedrive", "OneDrive", "onedrive"),
    "zoho_books": ("composio_auth_config_zoho_books", "Zoho Books", "zoho_books"),
    "google_drive": ("composio_auth_config_google_drive", "Google Drive", "googledrive"),
    "box": ("composio_auth_config_box", "Box", "box"),
    "freshbooks": ("composio_auth_config_freshbooks", "FreshBooks", "freshbooks"),
    "teams": ("composio_auth_config_teams", "Microsoft Teams", "microsoft_teams"),
    "airtable": ("composio_auth_config_airtable", "Airtable", "airtable"),
    "xero": ("composio_auth_config_xero", "Xero Accounting", "xero"),
}


def get_composio_client() -> Composio:
    """Return an initialized Composio SDK client from COMPOSIO_API_KEY."""
    api_key = (settings.composio_api_key or "").strip()
    if not api_key:
        raise ValueError("COMPOSIO_API_KEY is not configured on the server.")
    return Composio(api_key=api_key)


def get_auth_config_id(provider: str) -> str:
    """Return the configured Composio Auth Config ID for a provider, or ''."""
    spec = COMPOSIO_PROVIDERS.get(provider)
    if not spec:
        return ""
    attr = spec[0]
    return str(getattr(settings, attr, "") or "").strip()


def is_composio_ready(provider: str) -> bool:
    """Return True if COMPOSIO_API_KEY and a valid Auth Config ID (ac_*) are set."""
    if not (settings.composio_api_key or "").strip():
        return False
    auth_cfg = get_auth_config_id(provider)
    if not auth_cfg:
        return False
    # Auth Config IDs in Composio start with ac_; ca_ is a connected account ID.
    return not (provider == "xero" and not auth_cfg.startswith("ac_"))


def create_composio_connect_link(
    company_id: str,
    provider: str,
    *,
    callback_url: str,
) -> tuple[str, str]:
    """Create a hosted Composio Connect Link for a company workspace.

    Returns ``(redirect_url, connection_request_id)``.
    """
    auth_config_id = get_auth_config_id(provider)
    if not auth_config_id:
        raise ValueError(
            f"Composio Auth Config ID for '{provider}' is not configured in .env."
        )

    client = get_composio_client()
    user_id = f"company:{company_id}"
    req = client.connected_accounts.link(
        user_id=user_id,
        auth_config_id=auth_config_id,
        callback_url=callback_url,
        allow_multiple=True,
    )
    redirect_url = str(getattr(req, "redirect_url", "") or "").strip()
    req_id = str(getattr(req, "id", "") or "").strip()
    if not redirect_url:
        raise ValueError("Composio did not return a redirect_url for Connect Link.")
    return redirect_url, req_id


def save_composio_connection(
    db: Session,
    *,
    company_id: uuid.UUID,
    provider: str,
    actor: str,
    connected_account_id: str | None = None,
    status: str = "ACTIVE",
) -> CompanyConnector:
    """Persist a Composio-backed connection in CompanyConnector."""
    auth_config_id = get_auth_config_id(provider)
    updates: dict[str, Any] = {
        "auth_method": "composio",
        "composio_provider": provider,
        "composio_user_id": f"company:{company_id}",
        "auth_config_id": auth_config_id,
        "composio_status": status,
    }
    if connected_account_id:
        updates["connected_account_id"] = connected_account_id

    return save_oauth_connection(
        db,
        company_id=company_id,
        connector_type=provider,
        actor=actor,
        updates=updates,
        event_type=f"{provider}.connected",
        audit_payload={
            "auth_method": "composio",
            "connected_account_id": connected_account_id,
        },
    )


def execute_composio_tool(
    company_id: str,
    slug: str,
    arguments: dict[str, Any],
    *,
    connected_account_id: str | None = None,
) -> dict[str, Any]:
    """Execute a Composio tool action scoped to a company's user_id."""
    client = get_composio_client()
    res = client.tools.execute(
        slug=slug,
        arguments=arguments,
        user_id=f"company:{company_id}",
        connected_account_id=connected_account_id or None,
        dangerously_skip_version_check=True,
    )
    return {
        "successful": bool(getattr(res, "successful", True)),
        "data": getattr(res, "data", None),
        "error": getattr(res, "error", None),
    }


def list_composio_auth_configs() -> dict[str, bool]:
    """Return a map of provider -> whether Composio Auth Config is ready."""
    return {provider: is_composio_ready(provider) for provider in COMPOSIO_PROVIDERS}
