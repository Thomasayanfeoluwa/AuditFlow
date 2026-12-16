"""FastAPI router for Composio Managed Auth flows, provider options, cloud syncs, and pushes."""

from __future__ import annotations

import threading
import time
import uuid
from typing import Annotated, Any

import httpx
from composio.exceptions import SDKError
from composio_client import AuthenticationError, ComposioError, PermissionDeniedError
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
)
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import Role, User, require_role
from app.config import settings
from app.connectors import notify_record_status
from app.connectors.airtable import push_record_to_airtable
from app.connectors.box import sync_box_invoices
from app.connectors.composio_client import (
    COMPOSIO_PROVIDERS,
    create_composio_connect_link,
    get_auth_config_id,
    is_composio_ready,
    list_composio_auth_configs,
    save_composio_connection,
    verify_composio_connection,
)
from app.connectors.dropbox import sync_dropbox_invoices
from app.connectors.freshbooks import push_record_to_freshbooks
from app.connectors.gmail import sync_gmail_invoices
from app.connectors.google_drive import sync_google_drive_invoices
from app.connectors.notion import push_record_to_notion
from app.connectors.oauth import (
    OAuthStateError,
    render_oauth_popup_html,
    sign_oauth_state,
    verify_oauth_state,
)
from app.connectors.onedrive import sync_onedrive_invoices
from app.connectors.options import fetch_connector_options
from app.connectors.outlook import sync_outlook_invoices
from app.connectors.quickbooks import push_record_to_quickbooks
from app.connectors.zoho_books import push_record_to_zoho_books
from app.connectors.zoho_mail import sync_zoho_mail_invoices
from app.db.models import Record
from app.db.session import SessionLocal

router = APIRouter()

_OPTIONS_CACHE_TTL_SECONDS = 300.0
_options_cache: dict[tuple[str, str, tuple[tuple[str, str], ...]], tuple[float, dict[str, Any]]] = {}
_options_cache_lock = threading.Lock()


def invalidate_connector_options_cache(
    company_id: uuid.UUID | str,
    provider: str | None = None,
) -> None:
    """Drop cached dropdown options when a connector is linked, updated, or removed."""
    cid = str(company_id)
    with _options_cache_lock:
        keys = [
            k
            for k in _options_cache
            if k[0] == cid and (provider is None or k[1] == provider)
        ]
        for k in keys:
            _options_cache.pop(k, None)


def _require_company_uuid(user: User) -> uuid.UUID:
    if not user.company_id:
        raise HTTPException(status_code=400, detail="User has no company workspace")
    return uuid.UUID(user.company_id)


def _verify_provider_state(state: str | None, provider: str) -> dict[str, Any]:
    if not state:
        raise OAuthStateError("Missing OAuth state")
    return verify_oauth_state(state, expected_provider=provider)


# ── Approved Destination Pushes ─────────────────────────────────────────────


@router.post("/records/{record_id}/push/quickbooks")
def push_record_quickbooks_route(
    record_id: str,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    try:
        record_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    with SessionLocal() as db:
        rec = db.get(Record, record_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="record not found")
        if admin.company_id and rec.company_id != uuid.UUID(admin.company_id):
            raise HTTPException(status_code=403, detail="Access denied")
        if rec.status not in ("approved", "auto_approved"):
            raise HTTPException(
                status_code=409,
                detail=(
                    "Record must be approved before pushing to QuickBooks "
                    f"(status: {rec.status})"
                ),
            )

        res = push_record_to_quickbooks(db, rec, actor=admin.email)
        if res.status == "failed":
            notify_record_status(
                db,
                rec,
                event_kind="delivery_failed",
                detail=f"quickbooks: {res.error_message}",
                actor=admin.email,
            )
        elif res.response_payload.get("needs_attention"):
            notify_record_status(
                db,
                rec,
                event_kind="delivery_failed",
                detail=(
                    "quickbooks total mismatch "
                    f"(ours={res.response_payload.get('our_total')}, "
                    f"quickbooks={res.response_payload.get('quickbooks_total')})"
                ),
                actor=admin.email,
            )

        return {
            "ok": res.ok,
            "status": res.status,
            "external_id": res.external_id,
            "detail": res.response_payload,
            "error_message": res.error_message,
        }


def _push_approved_destination(
    record_id: str,
    admin: User,
    provider: str,
    push_fn,
) -> dict[str, Any]:
    try:
        record_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    with SessionLocal() as db:
        record = db.get(Record, record_uuid)
        if record is None:
            raise HTTPException(status_code=404, detail="record not found")
        if admin.company_id and record.company_id != uuid.UUID(admin.company_id):
            raise HTTPException(status_code=403, detail="Access denied")
        if record.status not in ("approved", "auto_approved"):
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Record must be approved before pushing to {provider} "
                    f"(status: {record.status})"
                ),
            )

        result = push_fn(db, record, actor=admin.email)
        if result.status == "failed":
            notify_record_status(
                db,
                record,
                event_kind="delivery_failed",
                detail=f"{provider}: {result.error_message}",
                actor=admin.email,
            )
        return {
            "ok": result.ok,
            "status": result.status,
            "external_id": result.external_id,
            "detail": result.response_payload,
            "error_message": result.error_message,
        }


@router.post("/records/{record_id}/push/notion")
def push_record_notion_route(
    record_id: str,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    return _push_approved_destination(
        record_id, admin, "Notion", push_record_to_notion
    )


@router.post("/records/{record_id}/push/airtable")
def push_record_airtable_route(
    record_id: str,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    return _push_approved_destination(
        record_id, admin, "Airtable", push_record_to_airtable
    )


@router.post("/records/{record_id}/push/zoho_books")
def push_record_zoho_books_route(
    record_id: str,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    return _push_approved_destination(
        record_id, admin, "Zoho Books", push_record_to_zoho_books
    )


@router.post("/records/{record_id}/push/freshbooks")
def push_record_freshbooks_route(
    record_id: str,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    return _push_approved_destination(
        record_id, admin, "FreshBooks", push_record_to_freshbooks
    )


# ── Source Syncs (Composio Intake Providers) ─────────────────────────────────


@router.post("/connectors/dropbox/sync")
def sync_dropbox_route(
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(require_role(Role.reviewer))],
) -> dict[str, Any]:
    company_uuid = _require_company_uuid(user)
    with SessionLocal() as db:
        return sync_dropbox_invoices(
            db,
            company_uuid,
            actor=user.email,
            background_tasks=background_tasks,
        )


@router.post("/connectors/{provider}/sync")
def sync_composio_provider_route(
    provider: str,
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(require_role(Role.reviewer))],
) -> dict[str, Any]:
    """Run a provider-specific Composio intake workflow."""
    company_uuid = _require_company_uuid(user)
    syncers = {
        "box": sync_box_invoices,
        "dropbox": sync_dropbox_invoices,
        "gmail": sync_gmail_invoices,
        "google_drive": sync_google_drive_invoices,
        "onedrive": sync_onedrive_invoices,
        "outlook": sync_outlook_invoices,
        "zoho_mail": sync_zoho_mail_invoices,
    }
    syncer = syncers.get(provider)
    if syncer is None:
        raise HTTPException(
            status_code=400,
            detail=f"Composio sync is not supported for '{provider}'.",
        )
    with SessionLocal() as db:
        return syncer(
            db,
            company_uuid,
            actor=user.email,
            background_tasks=background_tasks,
        )


# ── Provider Friendly Options (Dropdown Choices) ─────────────────────────────


@router.get("/connectors/{provider}/options")
def get_connector_options_route(
    provider: str,
    admin: Annotated[User, Depends(require_role(Role.admin))],
    team_id: str | None = None,
    base_id: str | None = None,
    organization_id: str | None = None,
    account_id: str | None = None,
    api_domain: str | None = None,
    tenant_id: str | None = None,
    environment: str | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    company_uuid = _require_company_uuid(admin)
    selection = {
        k: v
        for k, v in {
            "team_id": team_id,
            "base_id": base_id,
            "organization_id": organization_id,
            "account_id": account_id,
            "api_domain": api_domain,
            "tenant_id": tenant_id,
            "environment": environment,
        }.items()
        if v is not None
    }
    clean_provider = (provider or "").strip().lower()
    cache_key = (
        str(company_uuid),
        clean_provider,
        tuple(sorted((k, str(v).strip()) for k, v in selection.items() if str(v).strip())),
    )
    if not refresh:
        with _options_cache_lock:
            entry = _options_cache.get(cache_key)
            if entry is not None and (time.monotonic() - entry[0]) < _OPTIONS_CACHE_TTL_SECONDS:
                return entry[1]

    with SessionLocal() as db:
        res = fetch_connector_options(
            db,
            company_uuid,
            provider,
            selection=selection,
        )

    if res.get("ok"):
        with _options_cache_lock:
            _options_cache[cache_key] = (time.monotonic(), res)
    return res


# ── Composio Managed Auth (All 16 Cloud Connectors) ──────────────────────────

def _resolve_oauth_base_url(request: Request | None) -> str:
    configured = (settings.oauth_redirect_base_url or "").strip().rstrip("/")
    if configured and configured != "http://localhost:8000":
        return configured
    if request is not None:
        proto = (
            request.headers.get("x-forwarded-proto")
            or request.url.scheme
            or "http"
        ).split(",")[0].strip()
        host = (
            request.headers.get("x-forwarded-host")
            or request.headers.get("host")
            or request.url.netloc
        ).split(",")[0].strip()
        if host:
            return f"{proto}://{host}".rstrip("/")
    return configured or "http://localhost:8000"


def _start_composio_flow(
    admin: User,
    provider: str,
    *,
    redirect: bool = False,
    request: Request | None = None,
):
    company_id = str(_require_company_uuid(admin))
    state = sign_oauth_state(company_id, admin.email, provider)
    base = _resolve_oauth_base_url(request)
    callback_url = f"{base}/connect/composio/{provider}/callback?state={state}"
    label = COMPOSIO_PROVIDERS.get(provider, ("", provider, ""))[1]
    try:
        auth_url, req_id = create_composio_connect_link(
            company_id, provider, callback_url=callback_url
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (PermissionDeniedError, AuthenticationError) as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                f"Composio rejected the server API key while starting {label} authorization. "
                "Update COMPOSIO_API_KEY with a Project API key that has connected_accounts access."
            ),
        ) from exc
    except (SDKError, ComposioError, httpx.HTTPError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not start Composio authorization for {label}: {type(exc).__name__}.",
        ) from exc
    if redirect:
        return RedirectResponse(auth_url)
    return {
        "authorize_url": auth_url,
        "redirect_uri": callback_url,
        "connection_request_id": req_id,
    }


@router.get("/connectors/composio/status")
def composio_status_route(
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    """Report which Composio Auth Configs are configured on the server."""
    _require_company_uuid(admin)
    return {
        "configured": bool((settings.composio_api_key or "").strip()),
        "providers": list_composio_auth_configs(),
    }


@router.get("/connect/composio/{provider}")
def start_composio_oauth(
    provider: str,
    request: Request,
    admin: Annotated[User, Depends(require_role(Role.admin))],
    redirect: bool = False,
):
    if provider not in COMPOSIO_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unknown Composio provider: {provider}")
    if not is_composio_ready(provider):
        raise HTTPException(
            status_code=400,
            detail=f"Composio is not configured for '{provider}'. Check COMPOSIO_API_KEY and Auth Config ID.",
        )
    return _start_composio_flow(admin, provider, redirect=redirect, request=request)


@router.get("/connect/{provider}")
def start_provider_composio_alias(
    provider: str,
    request: Request,
    admin: Annotated[User, Depends(require_role(Role.admin))],
    redirect: bool = False,
):
    """Route legacy /connect/{provider} calls exclusively through Composio."""
    if provider not in COMPOSIO_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unknown Composio provider: {provider}")
    if not is_composio_ready(provider):
        label = COMPOSIO_PROVIDERS[provider][1]
        raise HTTPException(
            status_code=400,
            detail=f"Composio is not configured for {label}. Check COMPOSIO_API_KEY and the Auth Config ID.",
        )
    return _start_composio_flow(admin, provider, redirect=redirect, request=request)


@router.get("/connect/composio/{provider}/callback")
def composio_oauth_callback(
    provider: str,
    state: str | None = None,
    status: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
    connected_account_id: str | None = None,
    connected_account_id_camel: Annotated[
        str | None, Query(alias="connectedAccountId")
    ] = None,
    realm_id: Annotated[str | None, Query(alias="realmId")] = None,
):
    if provider not in COMPOSIO_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unknown Composio provider: {provider}")
    label = COMPOSIO_PROVIDERS[provider][1]

    if error or (status and status.upper() in {"FAILED", "CANCELLED", "EXPIRED"}):
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider=provider,
                title=f"{label} Connection Cancelled",
                subtitle=error_description or error or "Authorization was cancelled or failed.",
                ok=False,
            )
        )

    try:
        state_data = _verify_provider_state(state, provider)
    except OAuthStateError as exc:
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider=provider,
                title=f"{label} Connection Failed",
                subtitle=str(exc),
                ok=False,
            )
        )

    company_uuid = uuid.UUID(str(state_data["company_id"]))
    actor = str(state_data.get("actor") or "admin")
    acct_id = (connected_account_id_camel or connected_account_id or "").strip() or None
    if not acct_id or not acct_id.startswith("ca_"):
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider=provider,
                title=f"{label} Connection Failed",
                subtitle="Composio did not return a valid connected account. Please reconnect.",
                ok=False,
            )
        )
    if (status or "ACTIVE").upper() not in {"ACTIVE", "SUCCESS"}:
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider=provider,
                title=f"{label} Connection Failed",
                subtitle=f"Composio reported connection status: {status}. Please reconnect.",
                ok=False,
            )
        )

    verification = verify_composio_connection(
        company_id=company_uuid,
        provider=provider,
        connector_config={
            "auth_method": "composio",
            "composio_provider": provider,
            "auth_config_id": get_auth_config_id(provider),
            "connected_account_id": acct_id,
            "composio_user_id": f"company:{company_uuid}",
            "realm_id": realm_id,
        },
        include_provider_metadata=True,
    )
    if not verification["ok"]:
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider=provider,
                title=f"{label} Connection Failed",
                subtitle=str(verification["message"]),
                ok=False,
            )
        )

    with SessionLocal() as db:
        try:
            save_composio_connection(
                db,
                company_id=company_uuid,
                provider=provider,
                actor=actor,
                connected_account_id=acct_id,
                status="ACTIVE",
                realm_id=(
                    realm_id
                    or str(
                        verification.get("provider_metadata", {}).get("realm_id") or ""
                    )
                ),
            )
            invalidate_connector_options_cache(company_uuid, provider)
        except ValueError as exc:
            return HTMLResponse(
                content=render_oauth_popup_html(
                    provider=provider,
                    title=f"{label} Connection Failed",
                    subtitle=str(exc),
                    ok=False,
                )
            )

    return HTMLResponse(
        content=render_oauth_popup_html(
            provider=provider,
            title=f"{label} Connected!",
            subtitle=f"{label} is now linked via Composio.",
            ok=True,
        )
    )
