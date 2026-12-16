"""Composio Managed Auth & tool execution adapter for Ledgewise connectors."""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from typing import Any

import httpx
from composio import Composio
from composio.exceptions import SDKError
from composio_client import ComposioError
from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.base import PermanentConnectorError, TransientConnectorError
from app.connectors.oauth import save_oauth_connection
from app.db.models import CompanyConnector

logger = logging.getLogger("app.connectors.composio")

# Maps Ledgewise connector keys -> (settings attribute, display label, toolkit slug)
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
    "zoho_mail": ("composio_auth_config_zoho_mail", "Zoho Mail", "zoho_mail"),
}

COMPOSIO_PROVIDER_HOSTS: dict[str, frozenset[str]] = {
    "gmail": frozenset({"gmail.googleapis.com"}),
    "notion": frozenset({"api.notion.com"}),
    "slack": frozenset({"slack.com"}),
    "sheets": frozenset({"sheets.googleapis.com", "www.googleapis.com"}),
    "dropbox": frozenset({"api.dropboxapi.com", "content.dropboxapi.com"}),
    "quickbooks": frozenset(
        {"quickbooks.api.intuit.com", "sandbox-quickbooks.api.intuit.com"}
    ),
    "outlook": frozenset({"graph.microsoft.com"}),
    "onedrive": frozenset({"graph.microsoft.com"}),
    "zoho_books": frozenset(
        {
            "www.zohoapis.com",
            "www.zohoapis.eu",
            "www.zohoapis.in",
            "www.zohoapis.com.au",
            "www.zohoapis.jp",
            "www.zohoapis.ca",
            "www.zohoapis.sa",
        }
    ),
    "google_drive": frozenset({"www.googleapis.com", "drive.googleapis.com"}),
    "box": frozenset({"api.box.com", "upload.box.com", "dl.boxcloud.com"}),
    "freshbooks": frozenset({"api.freshbooks.com"}),
    "teams": frozenset({"graph.microsoft.com"}),
    "airtable": frozenset({"api.airtable.com"}),
    "xero": frozenset({"api.xero.com"}),
    "zoho_mail": frozenset(
        {
            "mail.zoho.com",
            "mail.zoho.eu",
            "mail.zoho.in",
            "mail.zoho.com.au",
            "mail.zoho.jp",
            "mail.zoho.ca",
            "mail.zoho.sa",
        }
    ),
}


COMPOSIO_DEFAULT_TIMEOUT_SECONDS = 10
COMPOSIO_DEFAULT_MAX_RETRIES = 1
COMPOSIO_VERIFY_CACHE_TTL_SECONDS = 300

_composio_client_cache: dict[tuple[str, int, int], Composio] = {}
_composio_client_lock = threading.Lock()


def reset_composio_client_cache() -> None:
    """Clear cached Composio SDK clients (used in unit tests)."""
    with _composio_client_lock:
        _composio_client_cache.clear()


def get_composio_client(
    *,
    timeout: int = COMPOSIO_DEFAULT_TIMEOUT_SECONDS,
    max_retries: int = COMPOSIO_DEFAULT_MAX_RETRIES,
) -> Composio:
    """Return a cached, timeout-bounded Composio SDK client from COMPOSIO_API_KEY."""
    api_key = (settings.composio_api_key or "").strip()
    if not api_key:
        raise ValueError("COMPOSIO_API_KEY is not configured on the server.")
    key = (api_key, int(timeout), int(max_retries))
    cached = _composio_client_cache.get(key)
    if cached is not None:
        return cached
    with _composio_client_lock:
        cached = _composio_client_cache.get(key)
        if cached is None:
            cached = Composio(
                api_key=api_key,
                timeout=int(timeout),
                max_retries=int(max_retries),
            )
            _composio_client_cache[key] = cached
        return cached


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
    return auth_cfg.startswith("ac_")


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
    realm_id: str | None = None,
) -> CompanyConnector:
    """Persist a Composio-backed connection in CompanyConnector."""
    if provider not in COMPOSIO_PROVIDERS:
        raise ValueError(f"Unknown Composio provider '{provider}'.")
    if not connected_account_id or not connected_account_id.startswith("ca_"):
        raise ValueError("Composio did not return a valid connected account ID.")
    if status.upper() != "ACTIVE":
        raise ValueError(f"Composio connection is not active (status: {status}).")

    auth_config_id = get_auth_config_id(provider)
    if not auth_config_id.startswith("ac_"):
        raise ValueError(f"Composio Auth Config ID for '{provider}' is invalid.")
    updates: dict[str, Any] = {
        "auth_method": "composio",
        "composio_provider": provider,
        "composio_user_id": f"company:{company_id}",
        "auth_config_id": auth_config_id,
        "composio_status": status,
        "composio_last_verified_at": int(time.time()),
    }
    if connected_account_id:
        updates["connected_account_id"] = connected_account_id
    if provider == "quickbooks" and realm_id and realm_id.strip():
        updates["realm_id"] = realm_id.strip()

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
        "successful": bool(getattr(res, "successful", False)),
        "data": getattr(res, "data", None),
        "error": getattr(res, "error", None),
    }


def create_composio_proxy_transport(
    *,
    company_id: uuid.UUID,
    provider: str,
    connector_config: dict[str, Any],
) -> httpx.BaseTransport:
    """Route provider HTTP requests through Composio without exposing OAuth tokens."""
    if provider not in COMPOSIO_PROVIDERS:
        raise PermanentConnectorError(
            f"Composio is not mapped for connector '{provider}'."
        )

    account_id = str(connector_config.get("connected_account_id") or "").strip()
    expected_user_id = f"company:{company_id}"
    user_id = str(connector_config.get("composio_user_id") or "").strip()
    status = str(connector_config.get("composio_status") or "").upper()
    auth_method = str(connector_config.get("auth_method") or "").lower()
    if auth_method != "composio":
        raise PermanentConnectorError(
            f"{provider} is not configured for Composio-managed authentication."
        )
    if not account_id or not account_id.startswith("ca_"):
        raise PermanentConnectorError(
            f"{provider} has no Composio connected account. Reconnect it."
        )
    if user_id != expected_user_id:
        raise PermanentConnectorError(
            f"{provider} Composio account is not associated with this workspace."
        )
    if status != "ACTIVE":
        raise PermanentConnectorError(
            f"{provider} Composio connection is {status or 'unknown'}. Reconnect it."
        )
    if str(connector_config.get("composio_provider") or "") != provider:
        raise PermanentConnectorError(
            f"{provider} is linked to a different Composio provider. Reconnect it."
        )
    if str(connector_config.get("auth_config_id") or "") != get_auth_config_id(
        provider
    ):
        raise PermanentConnectorError(
            f"{provider} is linked to a different Composio Auth Config. Reconnect it."
        )

    composio = get_composio_client()

    class ComposioProxyTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            method = request.method.upper()
            if method not in {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"}:
                raise PermanentConnectorError(
                    f"Composio proxy does not support HTTP {method}."
                )
            if request.url.host not in COMPOSIO_PROVIDER_HOSTS[provider]:
                raise PermanentConnectorError(
                    f"Composio proxy blocked an unapproved {provider} API host."
                )

            body: object | None = None
            content = request.read()
            if content:
                content_type = request.headers.get("content-type", "")
                if "json" in content_type.lower():
                    try:
                        body = json.loads(content)
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise PermanentConnectorError(
                            "Composio proxy received an invalid JSON request body."
                        ) from exc
                else:
                    try:
                        body = content.decode("utf-8")
                    except UnicodeDecodeError as exc:
                        raise PermanentConnectorError(
                            "Composio proxy cannot forward this binary request body."
                        ) from exc

            excluded_headers = {
                "authorization",
                "connection",
                "content-length",
                "cookie",
                "host",
                "proxy-authorization",
                "transfer-encoding",
                "accept-encoding",
                "user-agent",
            }
            parameters = [
                {"name": name, "type": "header", "value": value}
                for name, value in request.headers.items()
                if name.lower() not in excluded_headers
            ]
            try:
                proxied = composio.tools.proxy(
                    endpoint=str(request.url),
                    method=method,
                    body=body,
                    connected_account_id=account_id,
                    user_id=user_id,
                    parameters=parameters,
                )
            except httpx.TimeoutException as exc:
                raise TransientConnectorError(
                    f"Composio proxy timed out for {provider}."
                ) from exc
            except (SDKError, ComposioError) as exc:
                status_code = getattr(exc, "status_code", None)
                if status_code == 429 or (
                    isinstance(status_code, int) and 500 <= status_code < 600
                ):
                    raise TransientConnectorError(
                        f"Composio proxy temporary error for {provider}: {type(exc).__name__}"
                    ) from exc
                raise PermanentConnectorError(
                    f"Composio proxy request failed for {provider}: {type(exc).__name__}"
                ) from exc

            response_headers = dict(proxied.headers or {})
            binary_data = getattr(proxied, "binary_data", None)
            binary_url = str(getattr(binary_data, "url", "") or "").strip()
            if binary_url:
                with httpx.Client(timeout=30.0, follow_redirects=True) as downloader:
                    downloaded = downloader.get(binary_url)
                    downloaded.raise_for_status()
                    response_body = downloaded.content
                if getattr(binary_data, "content_type", None):
                    response_headers.setdefault(
                        "content-type", str(binary_data.content_type)
                    )
            elif proxied.data is None:
                response_body = b""
            elif isinstance(proxied.data, bytes):
                response_body = proxied.data
            elif isinstance(proxied.data, str):
                response_body = proxied.data.encode("utf-8")
            else:
                response_body = json.dumps(proxied.data).encode("utf-8")
                response_headers.setdefault("content-type", "application/json")

            # Strip encoding headers: response_body is already uncompressed by Composio SDK
            clean_headers = {
                k: v
                for k, v in response_headers.items()
                if k.lower()
                not in {
                    "content-encoding",
                    "content-length",
                    "transfer-encoding",
                    "connection",
                }
            }
            return httpx.Response(
                status_code=int(proxied.status),
                headers=clean_headers,
                content=response_body,
                request=request,
            )

    return ComposioProxyTransport()


def transport_for_composio_connector(
    *,
    company_id: uuid.UUID | None,
    provider: str,
    connector_config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> httpx.BaseTransport | None:
    if str(connector_config.get("auth_method") or "").lower() != "composio":
        return transport
    if transport is not None:
        return transport
    if company_id is None:
        raise PermanentConnectorError(
            f"{provider} Composio connection has no workspace identity."
        )
    return create_composio_proxy_transport(
        company_id=company_id,
        provider=provider,
        connector_config=connector_config,
    )


def verify_composio_connection(
    *,
    company_id: uuid.UUID,
    provider: str,
    connector_config: dict[str, Any],
    include_provider_metadata: bool = False,
) -> dict[str, Any]:
    """Verify stored connection ownership and current Composio account metadata."""
    if provider not in COMPOSIO_PROVIDERS:
        return {"ok": False, "message": f"Unknown Composio provider '{provider}'."}

    account_id = str(connector_config.get("connected_account_id") or "").strip()
    expected_user_id = f"company:{company_id}"
    if (
        str(connector_config.get("auth_method") or "").lower() != "composio"
        or not account_id.startswith("ca_")
        or str(connector_config.get("composio_user_id") or "") != expected_user_id
        or str(connector_config.get("composio_provider") or "") != provider
        or str(connector_config.get("auth_config_id") or "")
        != get_auth_config_id(provider)
    ):
        return {
            "ok": False,
            "message": f"{COMPOSIO_PROVIDERS[provider][1]} must be reconnected through Composio.",
        }

    try:
        account = get_composio_client().connected_accounts.get(nanoid=account_id)
    except (SDKError, ComposioError, httpx.HTTPError, ValueError) as exc:
        logger.warning(
            "Composio connection check failed for %s (%s)",
            provider,
            type(exc).__name__,
        )
        return {
            "ok": False,
            "message": f"Could not verify {COMPOSIO_PROVIDERS[provider][1]} with Composio.",
        }

    expected_auth_config = get_auth_config_id(provider)
    account_auth_config = str(
        getattr(getattr(account, "auth_config", None), "id", "") or ""
    )
    account_toolkit = str(getattr(getattr(account, "toolkit", None), "slug", "") or "")
    account_user_id = str(getattr(account, "user_id", "") or "")
    if str(getattr(account, "status", "")).upper() != "ACTIVE":
        return {
            "ok": False,
            "message": f"{COMPOSIO_PROVIDERS[provider][1]} is not active in Composio.",
        }
    if account_auth_config != expected_auth_config:
        return {
            "ok": False,
            "message": f"{COMPOSIO_PROVIDERS[provider][1]} is linked to a different Composio Auth Config.",
        }
    if account_toolkit.lower() != COMPOSIO_PROVIDERS[provider][2].lower():
        return {
            "ok": False,
            "message": f"Composio returned an unexpected toolkit for {COMPOSIO_PROVIDERS[provider][1]}.",
        }
    if account_user_id and account_user_id != expected_user_id:
        return {
            "ok": False,
            "message": f"{COMPOSIO_PROVIDERS[provider][1]} is associated with a different workspace.",
        }

    provider_metadata: dict[str, str] = {}
    if provider == "quickbooks":
        for source_name in ("state", "data", "params"):
            source = getattr(account, source_name, None)
            for key in ("realm_id", "realmId", "realmID"):
                value = (
                    source.get(key)
                    if isinstance(source, dict)
                    else getattr(source, key, None)
                )
                if value:
                    provider_metadata["realm_id"] = str(value).strip()
                    break
            if provider_metadata:
                break
        if not provider_metadata.get("realm_id"):
            provider_metadata["realm_id"] = str(
                connector_config.get("realm_id") or ""
            ).strip()
    if provider == "quickbooks" and not provider_metadata.get("realm_id"):
        return {
            "ok": False,
            "message": "QuickBooks did not provide a company realm ID. Reconnect QuickBooks.",
        }

    result: dict[str, Any] = {
        "ok": True,
        "message": f"{COMPOSIO_PROVIDERS[provider][1]} is connected through Composio.",
    }
    if include_provider_metadata:
        result["provider_metadata"] = provider_metadata
    return result


def verify_composio_connection_cached(
    *,
    company_id: uuid.UUID,
    provider: str,
    connector_config: dict[str, Any],
    live: bool = False,
    ttl_seconds: int = COMPOSIO_VERIFY_CACHE_TTL_SECONDS,
    verify_fn: Any = None,
) -> dict[str, Any]:
    """Verify a Composio connection, using recent cached status unless live=True."""
    if not live and provider in COMPOSIO_PROVIDERS:
        account_id = str(connector_config.get("connected_account_id") or "").strip()
        expected_user_id = f"company:{company_id}"
        last_verified = int(connector_config.get("composio_last_verified_at") or 0)
        is_fresh = last_verified > 0 and (time.time() - last_verified) < ttl_seconds
        if (
            is_fresh
            and str(connector_config.get("auth_method") or "").lower() == "composio"
            and account_id.startswith("ca_")
            and str(connector_config.get("composio_user_id") or "") == expected_user_id
            and str(connector_config.get("composio_provider") or "") == provider
            and str(connector_config.get("auth_config_id") or "")
            == get_auth_config_id(provider)
            and str(connector_config.get("composio_status") or "").upper() == "ACTIVE"
        ):
            return {
                "ok": True,
                "message": f"{COMPOSIO_PROVIDERS[provider][1]} is connected through Composio.",
                "cached": True,
            }
    fn = verify_fn or verify_composio_connection
    return fn(
        company_id=company_id,
        provider=provider,
        connector_config=connector_config,
    )


def list_composio_auth_configs() -> dict[str, bool]:
    """Return a map of provider -> whether Composio Auth Config is ready."""
    return {provider: is_composio_ready(provider) for provider in COMPOSIO_PROVIDERS}
