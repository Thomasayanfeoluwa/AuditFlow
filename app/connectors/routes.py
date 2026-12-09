"""FastAPI router for 1-click OAuth flows, cloud syncs, QuickBooks push, and inbound email."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
)
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth import Role, User, require_role
from app.config import settings
from app.connectors import notify_record_status
from app.connectors.base import PermanentConnectorError
from app.connectors.composio_client import (
    COMPOSIO_PROVIDERS,
    create_composio_connect_link,
    is_composio_ready,
    list_composio_auth_configs,
    save_composio_connection,
)
from app.connectors.dropbox import (
    build_dropbox_authorize_url,
    exchange_dropbox_code,
    resolve_dropbox_config,
    sync_dropbox_invoices,
)
from app.connectors.inbound_email import (
    activate_inbound_email,
    process_inbound_email_event,
    verify_svix_signature,
)
from app.connectors.microsoft import (
    build_microsoft_authorize_url,
    exchange_microsoft_code,
    resolve_microsoft_config,
    sync_microsoft_invoices,
)
from app.connectors.oauth import (
    OAuthStateError,
    build_callback_redirect_uri,
    render_oauth_popup_html,
    save_oauth_connection,
    sign_oauth_state,
    verify_oauth_state,
)
from app.connectors.quickbooks import (
    build_quickbooks_authorize_url,
    exchange_quickbooks_code,
    push_record_to_quickbooks,
    resolve_quickbooks_config,
)
from app.connectors.sheets import (
    build_sheets_authorize_url,
    ensure_auditflow_spreadsheet,
    exchange_sheets_code,
    resolve_sheets_config,
)
from app.connectors.slack import build_slack_authorize_url, exchange_slack_code
from app.db.models import Record
from app.db.session import SessionLocal, get_db

router = APIRouter()


def _require_company_uuid(user: User) -> uuid.UUID:
    if not user.company_id:
        raise HTTPException(status_code=400, detail="User has no company workspace")
    return uuid.UUID(user.company_id)


def _verify_provider_state(state: str | None, provider: str) -> dict[str, Any]:
    if not state:
        raise HTTPException(status_code=400, detail="Missing OAuth state")
    try:
        return verify_oauth_state(state, expected_provider=provider)
    except OAuthStateError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ── Slack 1-Click OAuth ──────────────────────────────────────────────────────


@router.get("/connect/slack")
def start_slack_oauth(
    admin: Annotated[User, Depends(require_role(Role.admin))],
    redirect: bool = False,
):
    _require_company_uuid(admin)
    client_id = settings.slack_client_id.strip()
    if not client_id:
        if is_composio_ready("slack"):
            return _start_composio_flow(admin, "slack", redirect=redirect)
        raise HTTPException(
            status_code=400,
            detail="SLACK_CLIENT_ID is not configured on the server.",
        )
    redirect_uri = build_callback_redirect_uri("slack")
    state = sign_oauth_state(admin.company_id, admin.email, "slack")
    auth_url = build_slack_authorize_url(client_id, redirect_uri, state=state)
    if redirect:
        return RedirectResponse(auth_url)
    return {"authorize_url": auth_url, "redirect_uri": redirect_uri}


@router.get("/connect/slack/callback")
def slack_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error or not code:
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider="slack",
                title="Slack Connection Cancelled",
                subtitle=error or "No authorization code was returned.",
                ok=False,
            )
        )

    state_data = _verify_provider_state(state, "slack")
    company_uuid = uuid.UUID(str(state_data["company_id"]))
    actor = str(state_data.get("actor") or "admin")

    client_id = settings.slack_client_id.strip()
    client_secret = settings.slack_client_secret.strip()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=400, detail="SLACK_CLIENT_ID/SLACK_CLIENT_SECRET not configured"
        )

    tokens = exchange_slack_code(
        client_id=client_id,
        client_secret=client_secret,
        code=code,
        redirect_uri=build_callback_redirect_uri("slack"),
    )
    with SessionLocal() as db:
        save_oauth_connection(
            db,
            company_id=company_uuid,
            connector_type="slack",
            actor=actor,
            updates=tokens,
            event_type="slack.connected",
            audit_payload={
                "team_name": tokens.get("team_name"),
                "channel": tokens.get("channel"),
            },
        )

    team_name = tokens.get("team_name") or "Slack Workspace"
    channel = tokens.get("channel") or "selected channel"
    return HTMLResponse(
        content=render_oauth_popup_html(
            provider="slack",
            title="Slack Connected!",
            subtitle=f"{team_name} ({channel}) is now linked.",
            ok=True,
        )
    )


# ── Google Sheets 1-Click OAuth ──────────────────────────────────────────────


@router.get("/connect/sheets")
def start_sheets_oauth(
    admin: Annotated[User, Depends(require_role(Role.admin))],
    redirect: bool = False,
):
    _require_company_uuid(admin)
    client_id = settings.google_client_id.strip()
    if not client_id:
        if is_composio_ready("sheets"):
            return _start_composio_flow(admin, "sheets", redirect=redirect)
        raise HTTPException(
            status_code=400,
            detail="GOOGLE_CLIENT_ID is not configured on the server.",
        )
    redirect_uri = build_callback_redirect_uri("sheets")
    state = sign_oauth_state(admin.company_id, admin.email, "sheets")
    auth_url = build_sheets_authorize_url(client_id, redirect_uri, state=state)
    if redirect:
        return RedirectResponse(auth_url)
    return {"authorize_url": auth_url, "redirect_uri": redirect_uri}


@router.get("/connect/sheets/callback")
def sheets_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error or not code:
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider="sheets",
                title="Google Sheets Cancelled",
                subtitle=error or "No authorization code was returned.",
                ok=False,
            )
        )

    state_data = _verify_provider_state(state, "sheets")
    company_uuid = uuid.UUID(str(state_data["company_id"]))
    actor = str(state_data.get("actor") or "admin")

    client_id = settings.google_client_id.strip()
    client_secret = settings.google_client_secret.strip()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=400, detail="GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET not configured"
        )

    tokens = exchange_sheets_code(
        client_id=client_id,
        client_secret=client_secret,
        code=code,
        redirect_uri=build_callback_redirect_uri("sheets"),
    )

    with SessionLocal() as db:
        _, existing_cfg = resolve_sheets_config(db, company_uuid)
        updates = dict(tokens)
        if not existing_cfg.get("spreadsheet_id") and tokens.get("access_token"):
            try:
                created = ensure_auditflow_spreadsheet(tokens["access_token"])
                updates.update(created)
            except Exception:
                pass

        save_oauth_connection(
            db,
            company_id=company_uuid,
            connector_type="sheets",
            actor=actor,
            updates=updates,
            event_type="sheets.connected",
            audit_payload={"spreadsheet_id": updates.get("spreadsheet_id")},
        )

    return HTMLResponse(
        content=render_oauth_popup_html(
            provider="sheets",
            title="Google Sheets Connected!",
            subtitle="AuditFlow Ledger spreadsheet is linked and ready.",
            ok=True,
        )
    )


# ── QuickBooks Online 1-Click OAuth & Push ───────────────────────────────────


@router.get("/connect/quickbooks")
def start_quickbooks_oauth(
    admin: Annotated[User, Depends(require_role(Role.admin))],
    redirect: bool = False,
):
    company_uuid = _require_company_uuid(admin)
    with SessionLocal() as db:
        _, cfg = resolve_quickbooks_config(db, company_uuid)
        client_id = str(cfg.get("client_id") or settings.quickbooks_client_id).strip()
        redirect_uri = str(
            cfg.get("redirect_uri") or build_callback_redirect_uri("quickbooks")
        ).strip()

    if not client_id:
        if is_composio_ready("quickbooks"):
            return _start_composio_flow(admin, "quickbooks", redirect=redirect)
        raise HTTPException(
            status_code=400,
            detail="QUICKBOOKS_CLIENT_ID is not configured on the server.",
        )
    state = sign_oauth_state(admin.company_id, admin.email, "quickbooks")
    auth_url = build_quickbooks_authorize_url(client_id, redirect_uri, state=state)
    if redirect:
        return RedirectResponse(auth_url)
    return {"authorize_url": auth_url, "redirect_uri": redirect_uri}


@router.get("/connect/quickbooks/callback")
def quickbooks_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    realm_id: Annotated[str, Query(alias="realmId")] = "",
    error: str | None = None,
):
    if error or not code:
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider="quickbooks",
                title="QuickBooks Connection Cancelled",
                subtitle=error or "No authorization code was returned.",
                ok=False,
            )
        )

    state_data = _verify_provider_state(state, "quickbooks")
    company_uuid = uuid.UUID(str(state_data["company_id"]))
    actor = str(state_data.get("actor") or "admin")

    with SessionLocal() as db:
        _, cfg = resolve_quickbooks_config(db, company_uuid)
        client_id = str(cfg.get("client_id") or settings.quickbooks_client_id).strip()
        client_secret = str(
            cfg.get("client_secret") or settings.quickbooks_client_secret
        ).strip()
        redirect_uri = str(
            cfg.get("redirect_uri") or build_callback_redirect_uri("quickbooks")
        ).strip()
        if not client_id or not client_secret:
            raise HTTPException(
                status_code=400,
                detail="QUICKBOOKS_CLIENT_ID/QUICKBOOKS_CLIENT_SECRET not configured",
            )

        tokens = exchange_quickbooks_code(
            client_id=client_id,
            client_secret=client_secret,
            code=code,
            redirect_uri=redirect_uri,
            realm_id=realm_id,
        )
        save_oauth_connection(
            db,
            company_id=company_uuid,
            connector_type="quickbooks",
            actor=actor,
            updates=tokens,
            event_type="quickbooks.connected",
            audit_payload={"realm_id": tokens.get("realm_id")},
        )

    return HTMLResponse(
        content=render_oauth_popup_html(
            provider="quickbooks",
            title="QuickBooks Connected!",
            subtitle=f"Company Realm ID: {realm_id or 'linked'}",
            ok=True,
        )
    )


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


# ── Microsoft 365 1-Click OAuth & Sync ───────────────────────────────────────


@router.get("/connect/microsoft")
def start_microsoft_oauth(
    admin: Annotated[User, Depends(require_role(Role.admin))],
    redirect: bool = False,
):
    company_uuid = _require_company_uuid(admin)
    with SessionLocal() as db:
        _, cfg = resolve_microsoft_config(db, company_uuid)
        client_id = str(cfg.get("client_id") or settings.microsoft_client_id).strip()
        tenant_id = str(cfg.get("tenant_id") or settings.microsoft_tenant_id or "common")
        redirect_uri = str(
            cfg.get("redirect_uri") or build_callback_redirect_uri("microsoft")
        ).strip()

    if not client_id:
        raise HTTPException(
            status_code=400,
            detail="MICROSOFT_CLIENT_ID is not configured on the server.",
        )
    state = sign_oauth_state(admin.company_id, admin.email, "microsoft")
    auth_url = build_microsoft_authorize_url(
        client_id, redirect_uri, state=state, tenant_id=tenant_id
    )
    if redirect:
        return RedirectResponse(auth_url)
    return {"authorize_url": auth_url, "redirect_uri": redirect_uri}


@router.get("/connect/microsoft/callback")
def microsoft_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
):
    if error or not code:
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider="microsoft",
                title="Microsoft 365 Cancelled",
                subtitle=error_description or error or "No authorization code returned.",
                ok=False,
            )
        )

    state_data = _verify_provider_state(state, "microsoft")
    company_uuid = uuid.UUID(str(state_data["company_id"]))
    actor = str(state_data.get("actor") or "admin")

    with SessionLocal() as db:
        _, cfg = resolve_microsoft_config(db, company_uuid)
        client_id = str(cfg.get("client_id") or settings.microsoft_client_id).strip()
        client_secret = str(
            cfg.get("client_secret") or settings.microsoft_client_secret
        ).strip()
        tenant_id = str(cfg.get("tenant_id") or settings.microsoft_tenant_id or "common")
        redirect_uri = str(
            cfg.get("redirect_uri") or build_callback_redirect_uri("microsoft")
        ).strip()
        if not client_id or not client_secret:
            raise HTTPException(
                status_code=400,
                detail="MICROSOFT_CLIENT_ID/MICROSOFT_CLIENT_SECRET not configured",
            )

        tokens = exchange_microsoft_code(
            client_id=client_id,
            client_secret=client_secret,
            code=code,
            redirect_uri=redirect_uri,
            tenant_id=tenant_id,
        )
        save_oauth_connection(
            db,
            company_id=company_uuid,
            connector_type="microsoft",
            actor=actor,
            updates=tokens,
            event_type="microsoft.connected",
            audit_payload={"account_email": tokens.get("account_email")},
        )

    who = tokens.get("account_email") or tokens.get("account_name") or "Microsoft 365"
    return HTMLResponse(
        content=render_oauth_popup_html(
            provider="microsoft",
            title="Microsoft 365 Connected!",
            subtitle=f"Read-only access active for {who}.",
            ok=True,
        )
    )


@router.post("/connectors/microsoft/sync")
def sync_microsoft_route(
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(require_role(Role.reviewer))],
    source: str = "all",
) -> dict[str, Any]:
    company_uuid = _require_company_uuid(user)
    with SessionLocal() as db:
        include_onedrive = source in ("all", "onedrive", "sharepoint")
        include_outlook = source in ("all", "outlook")
        return sync_microsoft_invoices(
            db,
            company_uuid,
            actor=user.email,
            include_onedrive=include_onedrive,
            include_outlook=include_outlook,
            background_tasks=background_tasks,
        )

# ── Dropbox 1-Click OAuth & Sync ───


@router.get("/connect/dropbox")
def start_dropbox_oauth(
    admin: Annotated[User, Depends(require_role(Role.admin))],
    redirect: bool = False,
):
    company_uuid = _require_company_uuid(admin)
    with SessionLocal() as db:
        _, cfg = resolve_dropbox_config(db, company_uuid)
        app_key = str(cfg.get("client_id") or settings.dropbox_app_key).strip()
        redirect_uri = str(
            cfg.get("redirect_uri") or build_callback_redirect_uri("dropbox")
        ).strip()

    if not app_key:
        if is_composio_ready("dropbox"):
            return _start_composio_flow(admin, "dropbox", redirect=redirect)
        raise HTTPException(
            status_code=400,
            detail="DROPBOX_APP_KEY is not configured on the server.",
        )
    state = sign_oauth_state(admin.company_id, admin.email, "dropbox")
    auth_url = build_dropbox_authorize_url(app_key, redirect_uri, state=state)
    if redirect:
        return RedirectResponse(auth_url)
    return {"authorize_url": auth_url, "redirect_uri": redirect_uri}


@router.get("/connect/dropbox/callback")
def dropbox_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error or not code:
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider="dropbox",
                title="Dropbox Cancelled",
                subtitle=error or "No authorization code was returned.",
                ok=False,
            )
        )

    state_data = _verify_provider_state(state, "dropbox")
    company_uuid = uuid.UUID(str(state_data["company_id"]))
    actor = str(state_data.get("actor") or "admin")

    with SessionLocal() as db:
        _, cfg = resolve_dropbox_config(db, company_uuid)
        app_key = str(cfg.get("client_id") or settings.dropbox_app_key).strip()
        app_secret = str(cfg.get("client_secret") or settings.dropbox_app_secret).strip()
        redirect_uri = str(
            cfg.get("redirect_uri") or build_callback_redirect_uri("dropbox")
        ).strip()
        if not app_key or not app_secret:
            raise HTTPException(
                status_code=400,
                detail="DROPBOX_APP_KEY/DROPBOX_APP_SECRET not configured",
            )

        tokens = exchange_dropbox_code(
            app_key=app_key,
            app_secret=app_secret,
            code=code,
            redirect_uri=redirect_uri,
        )
        save_oauth_connection(
            db,
            company_id=company_uuid,
            connector_type="dropbox",
            actor=actor,
            updates=tokens,
            event_type="dropbox.connected",
            audit_payload={"account_email": tokens.get("account_email")},
        )

    who = tokens.get("account_email") or tokens.get("account_name") or "Dropbox"
    return HTMLResponse(
        content=render_oauth_popup_html(
            provider="dropbox",
            title="Dropbox Connected!",
            subtitle=f"Read-only folder intake active for {who}.",
            ok=True,
        )
    )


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


# ── Inbound Email (Gmail/Yahoo/Zoho via Resend) ────────


@router.post("/connectors/inbound_email/activate")
def activate_inbound_email_route(
    admin: Annotated[User, Depends(require_role(Role.admin))],
    regenerate: bool = False,
) -> dict[str, Any]:
    company_uuid = _require_company_uuid(admin)
    with SessionLocal() as db:
        return activate_inbound_email(
            db,
            company_id=company_uuid,
            actor=admin.email,
            regenerate=regenerate,
        )


@router.post("/webhooks/inbound-email")
async def resend_inbound_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    raw_body = await request.body()
    svix_id = request.headers.get("svix-id", "")
    svix_ts = request.headers.get("svix-timestamp", "")
    svix_sig = request.headers.get("svix-signature", "")

    try:
        verify_svix_signature(
            raw_body=raw_body,
            svix_id=svix_id,
            svix_timestamp=svix_ts,
            svix_signature=svix_sig,
            webhook_secret=settings.resend_webhook_secret,
        )
    except PermanentConnectorError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    payload = await request.json()
    return process_inbound_email_event(
        db,
        payload,
        background_tasks=background_tasks,
    )


# ── Composio Managed Auth (All Connectors) ──────────────────────────────────


def _start_composio_flow(
    admin: User,
    provider: str,
    *,
    redirect: bool = False,
):
    company_id = str(_require_company_uuid(admin))
    state = sign_oauth_state(company_id, admin.email, provider)
    base = settings.oauth_redirect_base_url.rstrip("/")
    callback_url = f"{base}/connect/composio/{provider}/callback?state={state}"
    try:
        auth_url, req_id = create_composio_connect_link(
            company_id, provider, callback_url=callback_url
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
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
    return _start_composio_flow(admin, provider, redirect=redirect)


@router.get("/connect/composio/{provider}/callback")
def composio_oauth_callback(
    provider: str,
    state: str | None = None,
    status: str | None = None,
    error: str | None = None,
    connected_account_id: str | None = None,
    connected_account_id_camel: Annotated[
        str | None, Query(alias="connectedAccountId")
    ] = None,
):
    if provider not in COMPOSIO_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Unknown Composio provider: {provider}")
    label = COMPOSIO_PROVIDERS[provider][1]

    if error or (status and status.upper() == "FAILED"):
        return HTMLResponse(
            content=render_oauth_popup_html(
                provider=provider,
                title=f"{label} Connection Cancelled",
                subtitle=error or "Authorization was cancelled or failed.",
                ok=False,
            )
        )

    state_data = _verify_provider_state(state, provider)
    company_uuid = uuid.UUID(str(state_data["company_id"]))
    actor = str(state_data.get("actor") or "admin")
    acct_id = (connected_account_id_camel or connected_account_id or "").strip() or None

    with SessionLocal() as db:
        save_composio_connection(
            db,
            company_id=company_uuid,
            provider=provider,
            actor=actor,
            connected_account_id=acct_id,
            status=(status or "ACTIVE").upper(),
        )

    return HTMLResponse(
        content=render_oauth_popup_html(
            provider=provider,
            title=f"{label} Connected!",
            subtitle=f"{label} is now linked via Composio.",
            ok=True,
        )
    )
