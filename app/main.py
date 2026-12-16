"""HTTP routes only. Business logic lives in the modules under app/."""

import asyncio
import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    StreamingResponse,
)
from langgraph.types import Command
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import OperationalError, SQLAlchemyError

import app.hitl.decision as decision_mod
from app.analytics.charts import generate_all_eligible_charts
from app.analytics.router import router as analytics_router
from app.auth import (
    Role,
    User,
    authenticate_user,
    create_access_token,
    create_sandbox_workspace,
    create_team_user,
    get_company_usage,
    get_current_user,
    get_optional_user,
    list_company_users,
    register_company,
    require_role,
)
from app.chat.agent import (
    check_daily_chat_limit,
    record_message_feedback,
    run_chat_turn,
)
from app.chat.pending_actions import (
    cancel_pending_action,
    confirm_pending_action,
    format_action_card,
)
from app.chat.streaming import stream_chat_turn
from app.config import settings
from app.connectors import (
    deliver_approved_record,
    notify_record_status,
    retry_connector_log,
)
from app.connectors.composio_client import (
    COMPOSIO_PROVIDERS,
    verify_composio_connection,
    verify_composio_connection_cached,
)
from app.connectors.crypto import decrypt_config, encrypt_config, mask_config
from app.connectors.excel import verify_excel_workbook
from app.connectors.oauth import disconnect_company_connector
from app.connectors.routes import router as connectors_router
from app.connectors.word import export_word_report, verify_word_template
from app.connectors.xero import push_record_to_xero
from app.db.models import (
    AgentStep,
    AuditEvent,
    ChatMessage,
    ChatThread,
    Company,
    CompanyConnector,
    ConnectorLog,
    Decision,
    Document,
    LineItem,
    PendingAction,
    Record,
    Review,
    RunEvent,
    UserAccount,
)
from app.db.session import SessionLocal
from app.exports.router import router as exports_router
from app.graph.build import build_graph_persistent
from app.hitl.decision import validate_payload, write_audit
from app.hitl.locking import (
    VersionConflictError,
    check_version,
    find_existing_decision,
)
from app.intake.router import _save_single_upload
from app.intake.router import router as ingest_router
from app.observability.logging import (
    bind_log_context,
    configure_logging,
    log_event,
)
from app.observability.metrics import compute_system_metrics
from app.observability.tracing import (
    flush_langfuse,
    get_langgraph_callback,
    observe_trace_attributes,
    score_human_decision,
)
from app.retrieval.qa import answer_question
from app.storage import get_storage

logger = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Server lifecycle manager: recovers abandoned mid-run records on startup."""

    def _recover_abandoned_records() -> None:
        try:
            from datetime import datetime, timedelta

            stale_cutoff = datetime.now(UTC) - timedelta(hours=1)
            requeue_ids: list[str] = []
            stale_ids: list[str] = []

            with SessionLocal() as db:
                stuck = db.scalars(
                    select(Record).where(Record.status.in_(("processing", "queued")))
                ).all()
                if not stuck:
                    return
                for r in stuck:
                    updated = r.updated_at or r.created_at
                    if updated is not None and updated.tzinfo is None:
                        updated = updated.replace(tzinfo=UTC)
                    if updated is not None and updated < stale_cutoff:
                        r.status = "failed"
                        stale_ids.append(str(r.id))
                    else:
                        requeue_ids.append(str(r.id))
                if stale_ids:
                    db.commit()
                    log_event(
                        logger,
                        logging.WARNING,
                        "startup.recovery_stale",
                        f"Startup recovery: marked {len(stale_ids)} stale records (>1h) as failed",
                        count=len(stale_ids),
                        record_ids=stale_ids,
                    )
                if requeue_ids:
                    log_event(
                        logger,
                        logging.INFO,
                        "startup.recovery",
                        f"Startup recovery: re-queuing {len(requeue_ids)} abandoned records from previous run",
                        count=len(requeue_ids),
                        record_ids=requeue_ids,
                    )

            from app.graph.runner import run_pipeline

            for rid in requeue_ids:
                try:
                    run_pipeline(rid)
                except Exception as exc:
                    logger.exception("Startup recovery failed for record %s: %s", rid, exc)
        except Exception as exc:
            logger.warning("Startup recovery scan skipped: %s", exc)

    recovery_task = asyncio.create_task(asyncio.to_thread(_recover_abandoned_records))
    yield
    recovery_task.cancel()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)

configure_logging()


@app.middleware("http")
async def structured_request_logging(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    with bind_log_context(request_id=request_id):
        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            log_event(
                logger,
                logging.ERROR,
                "http.request.error",
                f"{request.method} {request.url.path} raised unhandled error",
                method=request.method,
                path=request.url.path,
                duration_ms=duration_ms,
            )
            logger.exception(
                "Unhandled error on %s %s (request_id=%s)",
                request.method,
                request.url.path,
                request_id,
            )
            if isinstance(exc, OperationalError):
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    headers={"X-Request-ID": request_id},
                    content={
                        "detail": (
                            "Database is temporarily unreachable. Ensure PostgreSQL is running "
                            "and DATABASE_URL is reachable, then try again."
                        ),
                        "request_id": request_id,
                    },
                )
            if isinstance(exc, SQLAlchemyError):
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    headers={"X-Request-ID": request_id},
                    content={
                        "detail": "A database error occurred while processing your request. Please try again.",
                        "request_id": request_id,
                    },
                )
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                headers={"X-Request-ID": request_id},
                content={
                    "detail": f"An unexpected server error occurred (reference: {request_id}). Please try again.",
                    "request_id": request_id,
                },
            )
        duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        response.headers["X-Request-ID"] = request_id
        log_event(
            logger,
            logging.INFO,
            "http.request",
            f"{request.method} {request.url.path} -> {response.status_code}",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        return response


def _parse_cors_origins(raw: str) -> tuple[list[str], str | None]:
    """Split CORS_ORIGINS into exact origins and an anchored regex for '*' wildcards."""
    exact: list[str] = []
    regex_parts: list[str] = []
    for item in raw.split(","):
        origin = item.strip().rstrip("/")
        if not origin or origin == "*":
            continue
        if "*" in origin:
            escaped = re.escape(origin).replace(r"\*", r"[A-Za-z0-9-]+")
            regex_parts.append(f"(?:{escaped})")
        else:
            exact.append(origin)
    origin_regex = f"^(?:{'|'.join(regex_parts)})$" if regex_parts else None
    return exact, origin_regex


_exact_origins, _origin_regex = _parse_cors_origins(settings.cors_origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_exact_origins,
    allow_origin_regex=_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(ingest_router)
app.include_router(connectors_router)
app.include_router(analytics_router)
app.include_router(exports_router)

_ALLOWED_CONNECTORS = (
    "slack",
    "sheets",
    "excel",
    "word",
    "xero",
    "quickbooks",
    "dropbox",
    "gmail",
    "notion",
    "outlook",
    "onedrive",
    "zoho_books",
    "google_drive",
    "box",
    "freshbooks",
    "teams",
    "airtable",
    "zoho_mail",
)
_SECRET_CONFIG_KEYS = {
    "webhook_url",
    "shared_token",
    "client_secret",
    "api_key",
    "access_token",
    "refresh_token",
}


# Request schemas


class SignInRequest(BaseModel):
    email: str
    password: str


class SignUpRequest(BaseModel):
    company_name: str
    name: str
    email: str
    password: str


class CreateUserRequest(BaseModel):
    name: str
    email: str
    password: str
    role: Role


class AskRequest(BaseModel):
    question: str
    record_id: str | None = None
    vendor: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    top_k: int = 5


class UpdateUserRequest(BaseModel):
    role: Role | None = None
    is_active: bool | None = None


class ConnectorUpdateRequest(BaseModel):
    enabled: bool
    config: dict[str, Any] = {}


class DecisionRequest(BaseModel):
    action: str
    decision_key: str | None = None
    record_version: int
    reason: str | None = None
    edits: dict[str, Any] | None = None
    instruction: str | None = None
    instruction_mode: str | None = None
    user_id: str | None = None
    user_role: str | None = None


class InvestigatorAnswerRequest(BaseModel):
    answer: str
    user_id: str | None = None


class CreateChatThreadRequest(BaseModel):
    title: str | None = None
    record_id: str | None = None


class ChatFeedbackRequest(BaseModel):
    vote: str


# Internal helpers


def _to_json_dict(val: Any) -> dict[str, Any] | None:
    if val is None:
        return None
    if hasattr(val, "model_dump"):
        return val.model_dump(mode="json")
    if isinstance(val, dict):
        return val
    return None


def _assert_record_access(user: User, doc: Document | None, rec: Record | None = None) -> None:
    """Enforce company boundary and uploader file ownership."""
    if user.company_id and rec is not None and rec.company_id != uuid.UUID(user.company_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this record",
        )
    if user.role == Role.uploader and (doc is None or doc.uploaded_by != user.email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this record",
        )


_HIDDEN_COMPOSIO_KEYS = frozenset(
    {
        "auth_config_id",
        "connected_account_id",
        "composio_user_id",
        "composio_provider",
    }
)
_FORBIDDEN_CLOUD_CONFIG_KEYS = frozenset(
    {
        "webhook_url",
        "shared_token",
        "client_id",
        "client_secret",
        "api_key",
        "access_token",
        "refresh_token",
        "token_expires_at",
        "auth_method",
        "auth_mode",
        "composio_status",
        *_HIDDEN_COMPOSIO_KEYS,
    }
)


def _mask_connector_config(config: dict[str, Any]) -> dict[str, Any]:
    masked = mask_config(config)
    return {
        k: v
        for k, v in masked.items()
        if k not in _HIDDEN_COMPOSIO_KEYS and k != "composio_last_verified_at"
    }


def _serialize_record_summary(rec: Record, doc: Document | None) -> dict[str, Any]:
    return {
        "id": str(rec.id),
        "document_id": str(rec.document_id),
        "filename": doc.filename if doc else "unknown",
        "file_type": doc.file_type if doc else "unknown",
        "mime_type": doc.mime_type if doc else None,
        "size_bytes": doc.size_bytes if doc else 0,
        "uploaded_by": doc.uploaded_by if doc else None,
        "batch_id": str(doc.batch_id) if doc and doc.batch_id else None,
        "vendor": rec.vendor,
        "invoice_number": rec.invoice_number,
        "invoice_date": rec.invoice_date.isoformat() if rec.invoice_date else None,
        "currency": rec.currency,
        "subtotal": str(rec.subtotal) if rec.subtotal is not None else None,
        "tax": str(rec.tax) if rec.tax is not None else None,
        "total": str(rec.total) if rec.total is not None else None,
        "status": rec.status,
        "flags": rec.flags or [],
        "version": rec.version,
        "created_at": rec.created_at.isoformat(),
        "updated_at": rec.updated_at.isoformat(),
    }


def _load_checkpoint_values(record_id: str) -> dict[str, Any]:
    try:
        graph = build_graph_persistent()
        snap = graph.get_state({"configurable": {"thread_id": record_id}})
        return dict(snap.values) if snap and snap.values else {}
    except Exception:
        return {}


# Health, Sign Up, Sandbox, Sign In & Team Management routes


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": settings.app_version}


@app.post("/signup")
def sign_up(body: SignUpRequest) -> dict[str, Any]:
    with SessionLocal() as db:
        try:
            user, usage = register_company(
                db,
                company_name=body.company_name,
                name=body.name,
                email=body.email,
                password=body.password,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        db.add(
            AuditEvent(
                company_id=uuid.UUID(user.company_id) if user.company_id else None,
                event_type="company.registered",
                actor=user.email,
                payload={"company_name": usage["company_name"], "role": user.role.value},
            )
        )
        db.commit()

    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user.model_dump(mode="json"),
        "usage": usage,
    }


@app.post("/sandbox")
def start_sandbox() -> dict[str, Any]:
    with SessionLocal() as db:
        user, usage = create_sandbox_workspace(db)
        db.add(
            AuditEvent(
                company_id=uuid.UUID(user.company_id) if user.company_id else None,
                event_type="sandbox.created",
                actor=user.email,
                payload={"company_name": usage["company_name"]},
            )
        )
        db.commit()

    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user.model_dump(mode="json"),
        "usage": usage,
    }


@app.post("/signin")
def sign_in(body: SignInRequest) -> dict[str, Any]:
    with SessionLocal() as db:
        user = authenticate_user(db, body.email, body.password)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )
        usage = get_company_usage(db, user.company_id)

    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user.model_dump(mode="json"),
        "usage": usage,
    }


@app.get("/me")
def get_me(user: Annotated[User, Depends(get_current_user)]) -> dict[str, Any]:
    with SessionLocal() as db:
        usage = get_company_usage(db, user.company_id)
    return {
        **user.model_dump(mode="json"),
        "usage": usage,
    }


@app.get("/users")
def list_users(
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> list[dict[str, Any]]:
    if not admin.company_id:
        return []
    with SessionLocal() as db:
        return list_company_users(db, admin.company_id)


@app.post("/users")
def create_user(
    body: CreateUserRequest,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    if not admin.company_id:
        raise HTTPException(status_code=400, detail="Admin has no company workspace")

    with SessionLocal() as db:
        try:
            created = create_team_user(
                db,
                company_id=admin.company_id,
                name=body.name,
                email=body.email,
                password=body.password,
                role=body.role,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        db.add(
            AuditEvent(
                company_id=uuid.UUID(admin.company_id),
                event_type="user.created",
                actor=admin.email,
                payload={"target_email": created["email"], "role": created["role"]},
            )
        )
        db.commit()
        return created


@app.patch("/users/{target_user_id}")
def update_user(
    target_user_id: str,
    body: UpdateUserRequest,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    try:
        target_uuid = uuid.UUID(target_user_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid user_id") from exc

    with SessionLocal() as db:
        row = db.get(UserAccount, target_uuid)
        if row is None or (admin.company_id and row.company_id != uuid.UUID(admin.company_id)):
            raise HTTPException(status_code=404, detail="user not found")
        if row.is_creator:
            raise HTTPException(status_code=403, detail="Creator account cannot be modified here")
        if str(row.id) == admin.id and body.is_active is False:
            raise HTTPException(status_code=400, detail="You cannot deactivate your own account")

        if body.role is not None:
            row.role = body.role.value
        if body.is_active is not None:
            row.is_active = body.is_active

        db.add(
            AuditEvent(
                company_id=row.company_id,
                event_type="user.updated",
                actor=admin.email,
                payload={
                    "target_email": row.email,
                    "role": row.role,
                    "is_active": row.is_active,
                },
            )
        )
        db.commit()
        db.refresh(row)
        return {
            "id": str(row.id),
            "email": row.email,
            "name": row.name,
            "role": row.role,
            "is_active": row.is_active,
            "is_creator": row.is_creator,
            "created_at": row.created_at.isoformat(),
        }


# Self-Service Plugins & Connectors (per company)


@app.get("/connectors")
def list_connectors(
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> list[dict[str, Any]]:
    if not admin.company_id:
        return []
    company_uuid = uuid.UUID(admin.company_id)
    with SessionLocal() as db:
        rows = db.scalars(
            select(CompanyConnector).where(CompanyConnector.company_id == company_uuid)
        ).all()
        by_type = {r.connector_type: r for r in rows}

        out = []
        for ctype in _ALLOWED_CONNECTORS:
            row = by_type.get(ctype)
            raw_cfg = row.config if row else {}
            out.append(
                {
                    "connector_type": ctype,
                    "enabled": row.enabled if row else False,
                    "configured": bool(row and row.config),
                    "config": _mask_connector_config(raw_cfg),
                    "updated_at": row.updated_at.isoformat() if row else None,
                }
            )
        return out


@app.put("/connectors/{connector_type}")
def update_connector(
    connector_type: str,
    body: ConnectorUpdateRequest,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    if connector_type not in _ALLOWED_CONNECTORS:
        raise HTTPException(status_code=400, detail="Unsupported connector type")
    if not admin.company_id:
        raise HTTPException(status_code=400, detail="Admin has no company workspace")
    if connector_type in COMPOSIO_PROVIDERS:
        disallowed = sorted(set(body.config) & _FORBIDDEN_CLOUD_CONFIG_KEYS)
        if disallowed:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Cloud connector authorization must use Composio Connect, not raw "
                    f"credentials or internal IDs ({', '.join(disallowed)})."
                ),
            )

    company_uuid = uuid.UUID(admin.company_id)
    with SessionLocal() as db:
        row = db.scalar(
            select(CompanyConnector).where(
                CompanyConnector.company_id == company_uuid,
                CompanyConnector.connector_type == connector_type,
            )
        )
        if row is None:
            row = CompanyConnector(
                company_id=company_uuid,
                connector_type=connector_type,
                enabled=body.enabled,
                config=encrypt_config(body.config),
            )
            db.add(row)
        else:
            # Decrypt existing config, keep secrets if masked placeholder sent, then re-encrypt
            merged = decrypt_config(row.config)
            for k, v in body.config.items():
                if isinstance(v, str) and v.startswith("••••"):
                    continue
                merged[k] = v
            row.enabled = body.enabled
            row.config = encrypt_config(merged)

        db.add(
            AuditEvent(
                company_id=company_uuid,
                event_type="connector.updated",
                actor=admin.email,
                payload={"connector": connector_type, "enabled": row.enabled},
            )
        )
        db.commit()
        db.refresh(row)
        from app.connectors.routes import invalidate_connector_options_cache

        invalidate_connector_options_cache(company_uuid, connector_type)
        return {
            "connector_type": row.connector_type,
            "enabled": row.enabled,
            "configured": bool(row.config),
            "config": _mask_connector_config(row.config),
            "updated_at": row.updated_at.isoformat(),
        }


@app.delete("/connectors/{connector_type}")
def disconnect_connector(
    connector_type: str,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    if connector_type not in _ALLOWED_CONNECTORS:
        raise HTTPException(status_code=400, detail="Unsupported connector type")
    if not admin.company_id:
        raise HTTPException(status_code=400, detail="Admin has no company workspace")

    company_uuid = uuid.UUID(admin.company_id)
    with SessionLocal() as db:
        disconnect_company_connector(
            db,
            company_id=company_uuid,
            connector_type=connector_type,
            actor=admin.email,
        )
        from app.connectors.routes import invalidate_connector_options_cache

        invalidate_connector_options_cache(company_uuid, connector_type)
        return {
            "connector_type": connector_type,
            "enabled": False,
            "configured": False,
            "config": {},
            "updated_at": None,
        }


@app.post("/connectors/{connector_type}/test")
def test_connector(
    connector_type: str,
    admin: Annotated[User, Depends(require_role(Role.admin))],
    live: bool = False,
) -> dict[str, Any]:
    if connector_type not in _ALLOWED_CONNECTORS:
        raise HTTPException(status_code=400, detail="Unsupported connector type")
    if not admin.company_id:
        raise HTTPException(status_code=400, detail="Admin has no company workspace")

    company_uuid = uuid.UUID(admin.company_id)
    with SessionLocal() as db:
        row = db.scalar(
            select(CompanyConnector).where(
                CompanyConnector.company_id == company_uuid,
                CompanyConnector.connector_type == connector_type,
            )
        )
        if row is None or not row.enabled:
            return {
                "ok": False,
                "message": (
                    f"{connector_type.replace('_', ' ').title()} is not enabled yet. "
                    "Connect or enable it first."
                ),
            }

        cfg = decrypt_config(row.config)
        result: dict[str, Any]
        if connector_type in COMPOSIO_PROVIDERS:
            from app.connectors.base import persist_connector_updates

            result = verify_composio_connection_cached(
                company_id=company_uuid,
                provider=connector_type,
                connector_config=cfg,
                live=live,
                verify_fn=verify_composio_connection,
            )
            if result.get("ok") and not result.get("cached"):
                persist_connector_updates(
                    db,
                    company_uuid,
                    connector_type,
                    {"composio_last_verified_at": int(time.time())},
                )
        elif connector_type == "excel":
            wb_path = str(cfg.get("workbook_path") or settings.excel_path).strip()
            result = verify_excel_workbook(wb_path)
        elif connector_type == "word":
            tpl = str(cfg.get("template_path") or "").strip()
            result = verify_word_template(tpl)
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Connection testing is not available for '{connector_type}'.",
            )

        db.add(
            AuditEvent(
                company_id=company_uuid,
                event_type="connector.tested",
                actor=admin.email,
                payload={
                    "connector": connector_type,
                    "live": live,
                    "ok": bool(result.get("ok")),
                },
            )
        )
        db.commit()
        return result


@app.get("/connectors/log")
def list_connector_logs(
    admin: Annotated[User, Depends(require_role(Role.admin))],
    connector_name: str | None = None,
    status_filter: str | None = None,
    record_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    safe_limit = max(1, min(limit, 200))
    with SessionLocal() as db:
        stmt = select(ConnectorLog).outerjoin(Record, ConnectorLog.record_id == Record.id)
        count_stmt = select(func.count(ConnectorLog.id)).outerjoin(
            Record, ConnectorLog.record_id == Record.id
        )

        if admin.company_id:
            comp_uuid = uuid.UUID(admin.company_id)
            scope = or_(
                Record.company_id == comp_uuid,
                ConnectorLog.request_payload["company_id"].astext == str(comp_uuid),
            )
            stmt = stmt.where(scope)
            count_stmt = count_stmt.where(scope)

        if connector_name:
            stmt = stmt.where(ConnectorLog.connector_name == connector_name.strip())
            count_stmt = count_stmt.where(ConnectorLog.connector_name == connector_name.strip())
        if status_filter:
            stmt = stmt.where(ConnectorLog.status == status_filter.strip())
            count_stmt = count_stmt.where(ConnectorLog.status == status_filter.strip())
        if record_id:
            try:
                rec_uuid = uuid.UUID(record_id)
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=400, detail="invalid record_id") from exc
            stmt = stmt.where(ConnectorLog.record_id == rec_uuid)
            count_stmt = count_stmt.where(ConnectorLog.record_id == rec_uuid)

        total = db.scalar(count_stmt) or 0
        rows = db.scalars(
            stmt.order_by(ConnectorLog.created_at.desc()).offset(offset).limit(safe_limit)
        ).all()

        return {
            "total": total,
            "items": [
                {
                    "id": str(row.id),
                    "record_id": str(row.record_id) if row.record_id else None,
                    "connector_name": row.connector_name,
                    "status": row.status,
                    "attempt": row.attempt,
                    "response_payload": row.response_payload,
                    "error_message": row.error_message,
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ],
        }


@app.post("/connectors/log/{log_id}/retry")
def retry_failed_connector(
    log_id: str,
    admin: Annotated[User, Depends(require_role(Role.admin))],
) -> dict[str, Any]:
    try:
        log_uuid = uuid.UUID(log_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid log_id") from exc

    with SessionLocal() as db:
        log_row = db.get(ConnectorLog, log_uuid)
        if log_row is None:
            raise HTTPException(status_code=404, detail="Connector log entry not found")
        if log_row.record_id is not None:
            rec = db.get(Record, log_row.record_id)
            if (
                rec is not None
                and admin.company_id
                and rec.company_id != uuid.UUID(admin.company_id)
            ):
                raise HTTPException(status_code=403, detail="Access denied")

        res = retry_connector_log(db, log_row, actor=admin.email)
        return {
            "ok": res.ok,
            "status": res.status,
            "connector_name": res.connector_name,
            "external_id": res.external_id,
            "detail": res.response_payload,
            "error_message": res.error_message,
        }


@app.post("/records/{record_id}/push/xero")
def push_record_xero_route(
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
                detail=f"Record must be approved before pushing to Xero (status: {rec.status})",
            )

        res = push_record_to_xero(db, rec, actor=admin.email)
        if res.status == "failed":
            notify_record_status(
                db,
                rec,
                event_kind="delivery_failed",
                detail=f"xero: {res.error_message}",
                actor=admin.email,
            )
        elif res.response_payload.get("needs_attention"):
            notify_record_status(
                db,
                rec,
                event_kind="delivery_failed",
                detail=(
                    f"xero total mismatch (ours={res.response_payload.get('our_total')}, "
                    f"xero={res.response_payload.get('xero_total')})"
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


@app.post("/export/docx")
def export_docx_report(
    user: Annotated[User, Depends(require_role(Role.reviewer))],
    status_filter: str | None = None,
):
    company_uuid = uuid.UUID(user.company_id) if user.company_id else None
    with SessionLocal() as db:
        stmt = select(Record)
        if company_uuid is not None:
            stmt = stmt.where(Record.company_id == company_uuid)
        if status_filter:
            stmt = stmt.where(Record.status == status_filter.strip())
        else:
            stmt = stmt.where(Record.status.in_(["approved", "auto_approved"]))

        records = list(db.scalars(stmt.order_by(Record.created_at.desc())).all())
        ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        tag = str(company_uuid)[:8] if company_uuid else "all"
        out_path = Path("output") / f"ledgewise_report_{tag}_{ts}.docx"

        # Generate eligible charts to embed in the Word report
        plots_result = generate_all_eligible_charts(db, company_uuid)
        chart_paths = [
            g["file_path"] for g in plots_result.get("generated", []) if g.get("file_path")
        ]

        res = export_word_report(
            db,
            company_id=company_uuid,
            output_path=out_path,
            records=records,
            chart_paths=chart_paths,
            actor=user.email,
        )
        if not res.ok:
            raise HTTPException(
                status_code=500,
                detail=res.error_message or "Could not generate Word report.",
            )

    return FileResponse(
        path=out_path,
        media_type=("application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        filename=out_path.name,
    )


# Records & Review routes (company-scoped)


@app.get("/records")
def list_records(
    user: Annotated[User, Depends(require_role(Role.uploader))],
    status_filter: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    with SessionLocal() as db:
        stmt = select(Record, Document).join(Document, Record.document_id == Document.id)
        count_stmt = select(func.count(Record.id)).join(Document, Record.document_id == Document.id)

        if user.company_id:
            comp_uuid = uuid.UUID(user.company_id)
            stmt = stmt.where(Record.company_id == comp_uuid)
            count_stmt = count_stmt.where(Record.company_id == comp_uuid)

        if user.role == Role.uploader:
            stmt = stmt.where(Document.uploaded_by == user.email)
            count_stmt = count_stmt.where(Document.uploaded_by == user.email)

        if status_filter:
            stmt = stmt.where(Record.status == status_filter)
            count_stmt = count_stmt.where(Record.status == status_filter)

        if search:
            like = f"%{search.strip()}%"
            cond = (
                Record.vendor.ilike(like)
                | Record.invoice_number.ilike(like)
                | Document.filename.ilike(like)
            )
            stmt = stmt.where(cond)
            count_stmt = count_stmt.where(cond)

        total = db.scalar(count_stmt) or 0
        rows = db.execute(stmt.order_by(Record.created_at.desc()).offset(offset).limit(limit)).all()

        items = [_serialize_record_summary(rec, doc) for rec, doc in rows]
        return {"items": items, "total": total}


@app.get("/records/{record_id}")
def get_record_detail(
    record_id: str,
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> dict[str, Any]:
    try:
        record_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    with SessionLocal() as db:
        rec = db.get(Record, record_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="record not found")
        doc = db.get(Document, rec.document_id)
        _assert_record_access(user, doc, rec)

        line_items = db.scalars(
            select(LineItem)
            .where(LineItem.record_id == record_uuid)
            .order_by(LineItem.position.asc())
        ).all()
        review = db.scalar(select(Review).where(Review.record_id == record_uuid))
        decisions = db.scalars(
            select(Decision)
            .where(Decision.record_id == record_uuid)
            .order_by(Decision.created_at.desc())
        ).all()
        agent_steps = db.scalars(
            select(AgentStep)
            .where(AgentStep.record_id == record_uuid)
            .order_by(AgentStep.step_number.asc())
        ).all()
        audits = db.scalars(
            select(AuditEvent)
            .where(AuditEvent.record_id == record_uuid)
            .order_by(AuditEvent.created_at.desc())
        ).all()

        cp_vals = _load_checkpoint_values(record_id)
        r1_vals = _to_json_dict(cp_vals.get("inv"))
        r2_vals = _to_json_dict(cp_vals.get("inv2"))
        raw_quotes = cp_vals.get("quotes2") or {}
        quotes2 = (
            {k: (_to_json_dict(v) or v) for k, v in raw_quotes.items()}
            if isinstance(raw_quotes, dict)
            else {}
        )

        summary = _serialize_record_summary(rec, doc)
        is_in_review = rec.status in ("needs_review", "needs_review_note", "blocked")
        if r1_vals:
            for fld in (
                "vendor",
                "invoice_number",
                "invoice_date",
                "currency",
                "subtotal",
                "tax",
                "total",
            ):
                if (is_in_review or summary.get(fld) is None) and r1_vals.get(fld) is not None:
                    summary[fld] = (
                        str(r1_vals[fld]) if fld in ("subtotal", "tax", "total") else r1_vals[fld]
                    )
        cp_flags = cp_vals.get("validation_flags")
        if is_in_review and isinstance(cp_flags, list):
            summary["flags"] = [
                f.model_dump(mode="json") if hasattr(f, "model_dump") else f
                for f in cp_flags
            ]

        db_lines = [
            {
                "position": li.position,
                "description": li.description,
                "quantity": str(li.quantity) if li.quantity is not None else None,
                "unit_price": str(li.unit_price) if li.unit_price is not None else None,
                "amount": str(li.amount) if li.amount is not None else None,
            }
            for li in line_items
        ]
        if not db_lines and r1_vals and isinstance(r1_vals.get("line_items"), list):
            db_lines = r1_vals["line_items"]

        return {
            **summary,
            "reader1_model_id": rec.reader1_model_id,
            "reader2_model_id": rec.reader2_model_id or cp_vals.get("r2_model"),
            "line_items": db_lines,
            "reader1_values": r1_vals,
            "reader2_values": r2_vals or (review.fields if review else None),
            "reader2_quotes": quotes2,
            "investigation_summary": cp_vals.get("investigation_summary"),
            "investigator_actions": cp_vals.get("investigator_actions") or [],
            "decision_rounds": cp_vals.get("decision_rounds") or 0,
            "agent_steps": [
                {
                    "id": str(s.id),
                    "step_number": s.step_number,
                    "tool_name": s.tool_name,
                    "arguments": s.arguments,
                    "result_summary": s.result_summary,
                    "duration_ms": s.duration_ms,
                    "created_at": s.created_at.isoformat(),
                }
                for s in agent_steps
            ],
            "decisions": [
                {
                    "id": str(d.id),
                    "action": d.action,
                    "edits": d.edits,
                    "instruction": d.instruction,
                    "reason": d.reason,
                    "user_id": d.user_id,
                    "user_role": d.user_role,
                    "record_version": d.record_version,
                    "created_at": d.created_at.isoformat(),
                }
                for d in decisions
            ],
            "audit_events": [
                {
                    "id": str(a.id),
                    "event_type": a.event_type,
                    "actor": a.actor,
                    "payload": a.payload,
                    "created_at": a.created_at.isoformat(),
                }
                for a in audits
            ],
        }


@app.get("/records/{record_id}/document")
def get_record_document(
    record_id: str,
    user: Annotated[User, Depends(require_role(Role.uploader))],
):
    try:
        record_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    with SessionLocal() as db:
        rec = db.get(Record, record_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="record not found")
        doc = db.get(Document, rec.document_id)
        _assert_record_access(user, doc, rec)
        if doc is None:
            raise HTTPException(status_code=404, detail="document not found")
        storage_path = doc.storage_path
        filename = doc.filename
        mime_type = doc.mime_type or "application/octet-stream"

    local_path = get_storage().path_for(storage_path)
    if not local_path.exists():
        raise HTTPException(status_code=404, detail="document file missing from storage")

    return FileResponse(
        path=local_path,
        media_type=mime_type,
        filename=filename,
    )


@app.get("/records/{record_id}/pending")
def get_record_pending(
    record_id: str,
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> dict[str, Any]:
    try:
        record_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    with SessionLocal() as db:
        rec = db.get(Record, record_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="record not found")
        doc = db.get(Document, rec.document_id)
        _assert_record_access(user, doc, rec)
        current_version = rec.version

    try:
        graph = build_graph_persistent()
        snap = graph.get_state({"configurable": {"thread_id": record_id}})
    except Exception as exc:
        logger.warning("Failed to read graph state for %s: %s", record_id, exc)
        return {
            "is_pending": False,
            "pending_type": None,
            "record_version": current_version,
        }

    if not snap or not snap.interrupts:
        return {
            "is_pending": False,
            "pending_type": None,
            "record_version": current_version,
        }

    val = snap.interrupts[0].value
    if isinstance(val, dict):
        val = {**val, "record_version": current_version}
        return {
            "is_pending": True,
            "pending_type": "review",
            "record_version": current_version,
            "packet": val,
        }
    return {
        "is_pending": True,
        "pending_type": "investigator_question",
        "record_version": current_version,
        "question": str(val),
    }


def _serialize_run_event(ev: RunEvent) -> dict[str, Any]:
    duration_ms = None
    if ev.started_at and ev.finished_at:
        duration_ms = int((ev.finished_at - ev.started_at).total_seconds() * 1000)
    return {
        "id": str(ev.id),
        "record_id": str(ev.record_id),
        "step": ev.step,
        "status": ev.status,
        "model_id": ev.model_id,
        "started_at": ev.started_at.isoformat(),
        "finished_at": ev.finished_at.isoformat() if ev.finished_at else None,
        "duration_ms": duration_ms,
    }


@app.get("/records/{record_id}/events")
async def get_record_events(
    record_id: str,
    request: Request,
    user: Annotated[User, Depends(require_role(Role.uploader))],
    stream: bool = False,
):
    try:
        record_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    with SessionLocal() as db:
        rec = db.get(Record, record_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="record not found")
        doc = db.get(Document, rec.document_id)
        _assert_record_access(user, doc, rec)

    accept = request.headers.get("accept", "")
    wants_sse = stream or ("text/event-stream" in accept)

    if not wants_sse:
        with SessionLocal() as db:
            events = db.scalars(
                select(RunEvent)
                .where(RunEvent.record_id == record_uuid)
                .order_by(RunEvent.started_at.asc())
            ).all()
            return [_serialize_run_event(ev) for ev in events]

    async def _event_generator():
        sent_signatures: set[str] = set()
        heartbeat_ticks = 0
        terminal = {
            "auto_approved",
            "approved",
            "rejected",
            "failed",
            "needs_review",
            "needs_review_note",
            "blocked",
        }
        while True:
            if await request.is_disconnected():
                break
            with SessionLocal() as db:
                rec_row = db.get(Record, record_uuid)
                events = db.scalars(
                    select(RunEvent)
                    .where(RunEvent.record_id == record_uuid)
                    .order_by(RunEvent.started_at.asc())
                ).all()
                for ev in events:
                    sig = f"{ev.id}:{ev.status}"
                    if sig not in sent_signatures:
                        sent_signatures.add(sig)
                        payload = json.dumps(_serialize_run_event(ev))
                        yield f"data: {payload}\n\n"
                done = rec_row is not None and rec_row.status in terminal
            if done:
                yield "event: done\ndata: {}\n\n"
                break
            await asyncio.sleep(0.5)
            heartbeat_ticks += 1
            if heartbeat_ticks >= 30:
                heartbeat_ticks = 0
                yield ": heartbeat\n\n"

    return StreamingResponse(_event_generator(), media_type="text/event-stream")


# Pipeline Overview & Audit Trail routes (company-scoped)


@app.get("/pipeline/overview")
def get_pipeline_overview(
    user: Annotated[User, Depends(require_role(Role.reviewer))],
) -> dict[str, Any]:
    with SessionLocal() as db:
        stmt = select(Record.status, func.count(Record.id)).group_by(Record.status)
        ev_stmt = select(RunEvent).join(Record, RunEvent.record_id == Record.id)

        if user.company_id:
            comp_uuid = uuid.UUID(user.company_id)
            stmt = stmt.where(Record.company_id == comp_uuid)
            ev_stmt = ev_stmt.where(Record.company_id == comp_uuid)

        by_status = dict(db.execute(stmt).all())
        total_records = sum(by_status.values())

        events = db.scalars(ev_stmt).all()
        step_stats: dict[str, dict[str, Any]] = {}
        for ev in events:
            entry = step_stats.setdefault(
                ev.step,
                {
                    "step": ev.step,
                    "started": 0,
                    "finished": 0,
                    "failed": 0,
                    "durations": [],
                },
            )
            if ev.status == "started":
                entry["started"] += 1
            elif ev.status == "finished":
                entry["finished"] += 1
            elif ev.status == "failed":
                entry["failed"] += 1
            if ev.started_at and ev.finished_at:
                ms = int((ev.finished_at - ev.started_at).total_seconds() * 1000)
                entry["durations"].append(ms)

        steps_summary = []
        for entry in step_stats.values():
            durs = entry.pop("durations")
            entry["avg_duration_ms"] = int(sum(durs) / len(durs)) if durs else None
            steps_summary.append(entry)

        return {
            "total_records": total_records,
            "by_status": by_status,
            "steps": steps_summary,
        }


@app.get("/audit")
def list_audit_events(
    admin: Annotated[User, Depends(require_role(Role.admin))],
    record_id: str | None = None,
    actor: str | None = None,
    event_type: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    with SessionLocal() as db:
        stmt = select(AuditEvent)
        count_stmt = select(func.count(AuditEvent.id))

        # Company admins are scoped strictly to their own company; creator sees all
        if admin.company_id and not getattr(admin, "is_creator", False):
            comp_uuid = uuid.UUID(admin.company_id)
            stmt = stmt.where(AuditEvent.company_id == comp_uuid)
            count_stmt = count_stmt.where(AuditEvent.company_id == comp_uuid)

        # Chat feedback is strictly private to the platform creator
        if not getattr(admin, "is_creator", False):
            stmt = stmt.where(AuditEvent.event_type != "chat.feedback")
            count_stmt = count_stmt.where(AuditEvent.event_type != "chat.feedback")

        if record_id:
            try:
                rec_uuid = uuid.UUID(record_id)
                stmt = stmt.where(AuditEvent.record_id == rec_uuid)
                count_stmt = count_stmt.where(AuditEvent.record_id == rec_uuid)
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=400, detail="invalid record_id") from exc

        if actor:
            like = f"%{actor.strip()}%"
            stmt = stmt.where(AuditEvent.actor.ilike(like))
            count_stmt = count_stmt.where(AuditEvent.actor.ilike(like))

        if event_type:
            stmt = stmt.where(AuditEvent.event_type == event_type.strip())
            count_stmt = count_stmt.where(AuditEvent.event_type == event_type.strip())

        total = db.scalar(count_stmt) or 0
        rows = db.scalars(
            stmt.order_by(AuditEvent.created_at.desc()).offset(offset).limit(limit)
        ).all()

        return {
            "total": total,
            "items": [
                {
                    "id": str(a.id),
                    "record_id": str(a.record_id) if a.record_id else None,
                    "event_type": a.event_type,
                    "actor": a.actor,
                    "payload": a.payload,
                    "created_at": a.created_at.isoformat(),
                }
                for a in rows
            ],
        }


# Human Decision & Investigator Resume routes


@app.post("/records/{record_id}/decision")
def submit_decision(
    record_id: str,
    body: DecisionRequest,
    background_tasks: BackgroundTasks,
    user: Annotated[User | None, Depends(get_optional_user)] = None,
) -> dict[str, Any]:
    if user is not None and user.role == Role.uploader:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires reviewer role or higher",
        )

    try:
        record_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    try:
        payload = validate_payload(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if user is not None:
        payload["user_id"] = user.email
        payload["user_role"] = user.role.value
    payload["role"] = payload["user_role"]

    graph = build_graph_persistent()
    config = {"configurable": {"thread_id": record_id}}

    # 1. Pre-flight checks before graph execution
    db = SessionLocal()
    try:
        existing = find_existing_decision(db, payload["decision_key"])
        if existing is not None:
            raise HTTPException(status_code=200, detail="duplicate decision (no-op)")

        record = db.get(Record, record_uuid)
        if record is None:
            raise HTTPException(status_code=404, detail="record not found")
        if user is not None and user.company_id and record.company_id != uuid.UUID(user.company_id):
            raise HTTPException(status_code=403, detail="Access denied")

        try:
            check_version(record, payload["record_version"])
        except VersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        snapshot = graph.get_state(config)
        if not snapshot.interrupts or str(snapshot.values.get("record_id")) != record_id:
            raise HTTPException(status_code=409, detail="record is not awaiting review")
    finally:
        db.close()

    # 2. Resume graph first — if this fails, DB is not updated
    cb, _ = get_langgraph_callback(record_id=record_id)
    run_config: dict[str, Any] = {**config, "callbacks": [cb]} if cb is not None else config
    try:
        with (
            bind_log_context(record_id=record_id, user_id=payload["user_id"]),
            observe_trace_attributes(
                trace_name="invoice.decision_resume",
                session_id=record_id,
                user_id=payload["user_id"],
                metadata={"action": payload["action"]},
                tags=["hitl", payload["action"]],
            ),
        ):
            graph.invoke(Command(resume=payload), config=run_config)
    except Exception as exc:
        logger.exception("resume failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"resume failed: {exc}") from exc
    finally:
        background_tasks.add_task(flush_langfuse)

    # 3. Decision and audit recorded only for committed graph executions
    db = SessionLocal()
    try:
        record = db.get(Record, record_uuid)
        if record is not None:
            if payload["action"] == "modify":
                from app.graph.persist import sync_record_from_state

                snap_after = graph.get_state(config)
                vals_after = snap_after.values if snap_after and isinstance(snap_after.values, dict) else {}
                if vals_after:
                    sync_record_from_state(db, record, vals_after)
                    if isinstance(vals_after.get("validation_flags"), list):
                        record.flags = [
                            f.model_dump(mode="json") if hasattr(f, "model_dump") else f
                            for f in vals_after["validation_flags"]
                        ]
                    route_map = {
                        "auto_approve": "auto_approved",
                        "needs_review": "needs_review",
                        "needs_review_note": "needs_review_note",
                        "blocked": "blocked",
                    }
                    new_route = vals_after.get("route")
                    if new_route in route_map:
                        record.status = route_map[new_route]
            decision_mod.insert_decision(db, record, payload)
            write_audit(
                db,
                record,
                payload["action"],
                payload["user_id"],
                {
                    "decision_key": payload["decision_key"],
                    "reason": payload.get("reason"),
                    "instruction": payload.get("instruction"),
                    "edits": payload.get("edits"),
                },
            )
            db.refresh(record)
            if record.status == "approved":
                snap_committed = graph.get_state(config)
                committed_vals = (
                    snap_committed.values
                    if snap_committed and isinstance(snap_committed.values, dict)
                    else {}
                )
                committed_flags = committed_vals.get("validation_flags") or []
                reason_text = (payload.get("reason") or "").strip()
                wrote_override = False
                for fl in committed_flags:
                    rid_code = getattr(fl, "rule_id", None) or (
                        fl.get("rule_id") if isinstance(fl, dict) else None
                    )
                    fld_name = getattr(fl, "field", None) or (
                        fl.get("field") if isinstance(fl, dict) else None
                    )
                    sev = getattr(fl, "severity", None) or (
                        fl.get("severity") if isinstance(fl, dict) else None
                    )
                    sev_str = sev.value if hasattr(sev, "value") else str(sev or "")
                    is_override = (
                        (rid_code == "R7" and payload.get("role") == "admin")
                        or (
                            sev_str == "hard"
                            and rid_code in ("R11", "R14")
                            and fld_name == "invoice_date"
                            and payload.get("role") in ("reviewer", "admin")
                        )
                    )
                    if is_override and reason_text:
                        db.add(
                            AuditEvent(
                                company_id=record.company_id,
                                record_id=record.id,
                                event_type="rule_override",
                                actor=payload["user_id"],
                                payload={
                                    "rule_id": rid_code,
                                    "field": fld_name,
                                    "reason": reason_text,
                                    "actor": payload["user_id"],
                                    "decision_key": payload["decision_key"],
                                },
                            )
                        )
                        wrote_override = True
                if wrote_override:
                    db.commit()
                deliver_approved_record(db, record, actor=payload["user_id"])
            elif record.status == "rejected":
                notify_record_status(
                    db,
                    record,
                    event_kind="rejected",
                    detail=payload.get("reason"),
                    actor=payload["user_id"],
                )
            score_human_decision(
                record_id=record_id,
                action=payload["action"],
                edits=payload.get("edits"),
                reason=payload.get("reason"),
                actor=payload["user_id"],
                flush=False,
            )
            background_tasks.add_task(flush_langfuse)
    finally:
        db.close()

    return {"status": "accepted", "action": payload["action"]}


@app.post("/records/{record_id}/investigator-answer")
def submit_investigator_answer(
    record_id: str,
    body: InvestigatorAnswerRequest,
    user: Annotated[User | None, Depends(get_optional_user)] = None,
) -> dict[str, Any]:
    if user is not None and user.role == Role.uploader:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires reviewer role or higher",
        )

    try:
        record_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    if not body.answer or not body.answer.strip():
        raise HTTPException(status_code=400, detail="answer cannot be empty")

    if user is not None and user.company_id:
        with SessionLocal() as db:
            record = db.get(Record, record_uuid)
            if record is not None and record.company_id != uuid.UUID(user.company_id):
                raise HTTPException(status_code=403, detail="Access denied")

    graph = build_graph_persistent()
    config = {"configurable": {"thread_id": record_id}}

    snapshot = graph.get_state(config)
    if not snapshot.interrupts or str(snapshot.values.get("record_id")) != record_id:
        raise HTTPException(status_code=409, detail="record is not awaiting an investigator answer")

    cb, _ = get_langgraph_callback(record_id=record_id)
    run_config: dict[str, Any] = {**config, "callbacks": [cb]} if cb is not None else config
    try:
        with (
            bind_log_context(
                record_id=record_id,
                user_id=user.email if user else None,
            ),
            observe_trace_attributes(
                trace_name="invoice.investigator_resume",
                session_id=record_id,
                user_id=user.email if user else None,
                tags=["investigator", "resume"],
            ),
        ):
            graph.invoke(Command(resume=body.answer.strip()), config=run_config)
    except Exception as exc:
        logger.exception("investigator answer resume failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"resume failed: {exc}") from exc
    finally:
        flush_langfuse()

    return {"status": "accepted", "record_id": record_id}


@app.post("/ask")
def ask_documents(
    body: AskRequest,
    user: Annotated[User, Depends(require_role(Role.reviewer))],
) -> dict[str, Any]:
    if not body.question or not body.question.strip():
        raise HTTPException(status_code=400, detail="question cannot be empty")

    record_uuid: uuid.UUID | None = None
    if body.record_id:
        try:
            record_uuid = uuid.UUID(body.record_id)
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail="invalid record_id") from exc

    parsed_from: date | None = None
    parsed_to: date | None = None
    try:
        if body.date_from:
            parsed_from = date.fromisoformat(body.date_from)
        if body.date_to:
            parsed_to = date.fromisoformat(body.date_to)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="dates must use YYYY-MM-DD format") from exc

    company_uuid = uuid.UUID(user.company_id) if user.company_id else None
    if company_uuid is None and not getattr(user, "is_creator", False):
        raise HTTPException(status_code=403, detail="Company workspace required")

    safe_top_k = max(1, min(int(body.top_k or 5), 20))

    with SessionLocal() as db:
        if record_uuid is not None and company_uuid is not None:
            rec = db.get(Record, record_uuid)
            if rec is None:
                raise HTTPException(status_code=404, detail="record not found")
            if rec.company_id != company_uuid:
                raise HTTPException(status_code=403, detail="Access denied")

        result = answer_question(
            db,
            body.question.strip(),
            company_id=company_uuid,
            allow_all_companies=(company_uuid is None),
            record_id=record_uuid,
            vendor=body.vendor,
            date_from=parsed_from,
            date_to=parsed_to,
            top_k=safe_top_k,
        )

    return {
        "answer": result.answer,
        "mode": result.mode,
        "refused": result.refused,
        "citations": [
            {
                "record_id": str(c.record_id),
                "document_id": str(c.document_id),
                "filename": c.filename,
                "page_number": c.page_number,
                "snippet": c.snippet,
                "score": round(c.score, 4),
            }
            for c in result.citations
        ],
        "used_hybrid": result.used_hybrid,
        "used_reranker": result.used_reranker,
        "used_keyword_fallback": result.used_keyword_fallback,
    }


# Chat Assistant routes


def _load_owned_thread(db: Any, thread_id: str, user: User) -> ChatThread:
    try:
        tid = uuid.UUID(thread_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid thread_id") from exc

    thread = db.get(ChatThread, tid)
    if thread is None:
        raise HTTPException(status_code=404, detail="Chat thread not found")
    if user.company_id and thread.company_id != uuid.UUID(user.company_id):
        raise HTTPException(status_code=403, detail="Access denied")
    if thread.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return thread


@app.post("/chat/threads")
def create_chat_thread(
    body: CreateChatThreadRequest,
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> dict[str, Any]:
    company_uuid = uuid.UUID(user.company_id) if user.company_id else None
    record_uuid: uuid.UUID | None = None

    with SessionLocal() as db:
        if body.record_id:
            try:
                record_uuid = uuid.UUID(body.record_id)
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=400, detail="invalid record_id") from exc
            rec = db.get(Record, record_uuid)
            if rec is None:
                raise HTTPException(status_code=404, detail="Record not found")
            doc = db.get(Document, rec.document_id)
            _assert_record_access(user, doc, rec)

        thread = ChatThread(
            company_id=company_uuid,
            user_id=user.id,
            title=body.title.strip()[:256] if body.title else None,
            record_id=record_uuid,
        )
        db.add(thread)
        db.commit()
        db.refresh(thread)
        return {
            "id": str(thread.id),
            "title": thread.title,
            "record_id": str(thread.record_id) if thread.record_id else None,
            "created_at": thread.created_at.isoformat(),
            "updated_at": thread.updated_at.isoformat(),
        }


@app.get("/chat/threads")
def list_chat_threads(
    user: Annotated[User, Depends(require_role(Role.uploader))],
    limit: int = 30,
) -> list[dict[str, Any]]:
    safe_limit = max(1, min(limit, 100))
    with SessionLocal() as db:
        stmt = (
            select(ChatThread)
            .where(ChatThread.user_id == user.id)
            .order_by(ChatThread.updated_at.desc())
            .limit(safe_limit)
        )
        if user.company_id:
            stmt = stmt.where(ChatThread.company_id == uuid.UUID(user.company_id))
        rows = db.scalars(stmt).all()
        return [
            {
                "id": str(t.id),
                "title": t.title or "New conversation",
                "record_id": str(t.record_id) if t.record_id else None,
                "created_at": t.created_at.isoformat(),
                "updated_at": t.updated_at.isoformat(),
            }
            for t in rows
        ]


@app.get("/chat/threads/{thread_id}")
def get_chat_thread(
    thread_id: str,
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> dict[str, Any]:
    with SessionLocal() as db:
        thread = _load_owned_thread(db, thread_id, user)
        msgs = db.scalars(
            select(ChatMessage)
            .where(ChatMessage.thread_id == thread.id)
            .order_by(ChatMessage.created_at.asc())
        ).all()
        actions = db.scalars(
            select(PendingAction)
            .where(PendingAction.thread_id == thread.id)
            .order_by(PendingAction.created_at.asc())
        ).all()
        actions_by_id = {str(a.id): format_action_card(a) for a in actions}

        serialized_msgs = []
        for m in msgs:
            linked_action = None
            for tc in m.tool_calls or []:
                aid = tc.get("action_id") if isinstance(tc, dict) else None
                if aid and aid in actions_by_id:
                    linked_action = actions_by_id[aid]
                    break
            serialized_msgs.append(
                {
                    "id": str(m.id),
                    "role": m.role,
                    "content": m.content,
                    "citations": m.citations or [],
                    "tool_calls": m.tool_calls or [],
                    "proposed_action": linked_action,
                    "feedback": m.feedback,
                    "created_at": m.created_at.isoformat(),
                }
            )

        return {
            "id": str(thread.id),
            "title": thread.title or "New conversation",
            "record_id": str(thread.record_id) if thread.record_id else None,
            "created_at": thread.created_at.isoformat(),
            "updated_at": thread.updated_at.isoformat(),
            "messages": serialized_msgs,
            "pending_actions": list(actions_by_id.values()),
        }


@app.post("/chat/threads/{thread_id}/messages")
async def post_chat_message(
    thread_id: str,
    request: Request,
    user: Annotated[User, Depends(require_role(Role.uploader))],
):
    content_type = request.headers.get("content-type", "").lower()
    message_text = ""
    wants_stream = True
    attached_record_id: str | None = None
    attached_filename: str | None = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        message_text = str(form.get("message") or "")
        wants_stream = str(form.get("stream") or "true").lower() != "false"
        upload = form.get("file")
        if upload is not None and hasattr(upload, "read"):
            raw_bytes = await upload.read()
            if raw_bytes:
                fname = getattr(upload, "filename", None) or "upload"
                company_uuid = uuid.UUID(user.company_id) if user.company_id else None
                with SessionLocal() as db:
                    _load_owned_thread(db, thread_id, user)
                    _, staged_rec = _save_single_upload(
                        db=db,
                        filename=fname,
                        content=raw_bytes,
                        uploaded_by=user.email,
                        company_id=company_uuid,
                    )
                    db.commit()
                    db.refresh(staged_rec)
                    attached_record_id = str(staged_rec.id)
                    attached_filename = fname
    else:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="JSON object expected")
        message_text = str(body.get("message") or "")
        wants_stream = bool(body.get("stream", True))

    if not message_text.strip() and not attached_record_id:
        raise HTTPException(status_code=400, detail="message cannot be empty")

    # Pre-flight validation before opening SSE stream
    with SessionLocal() as db:
        _load_owned_thread(db, thread_id, user)
        check_daily_chat_limit(db, user)

    if not wants_stream:

        def _run_sync() -> dict[str, Any]:
            with SessionLocal() as db:
                return run_chat_turn(
                    db,
                    thread_id=thread_id,
                    user=user,
                    user_message=message_text,
                    attached_record_id=attached_record_id,
                    attached_filename=attached_filename,
                )

        return await asyncio.to_thread(_run_sync)

    return StreamingResponse(
        stream_chat_turn(
            thread_id=thread_id,
            user=user,
            user_message=message_text,
            attached_record_id=attached_record_id,
            attached_filename=attached_filename,
            request=request,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/chat/actions/{action_id}/confirm")
def confirm_chat_action(
    action_id: str,
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> dict[str, Any]:
    with SessionLocal() as db:
        return confirm_pending_action(
            db,
            action_id=action_id,
            user=user,
            background_tasks=background_tasks,
        )


@app.post("/chat/actions/{action_id}/cancel")
def cancel_chat_action(
    action_id: str,
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> dict[str, Any]:
    with SessionLocal() as db:
        return cancel_pending_action(db, action_id=action_id, user=user)


@app.post("/chat/messages/{message_id}/feedback")
def submit_chat_feedback(
    message_id: str,
    body: ChatFeedbackRequest,
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> dict[str, Any]:
    with SessionLocal() as db:
        return record_message_feedback(db, message_id=message_id, vote=body.vote, user=user)


@app.get("/metrics")
def get_system_metrics(
    user: Annotated[User, Depends(require_role(Role.reviewer))],
) -> dict[str, Any]:
    with SessionLocal() as db:
        return compute_system_metrics(db, company_id=user.company_id)


# Creator-Only Platform Overview (metadata & aggregate counts only — zero invoice data)


@app.get("/creator/overview")
def get_creator_overview(
    user: Annotated[User, Depends(get_current_user)],
) -> dict[str, Any]:
    if not user.is_creator:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Creator access required",
        )

    with SessionLocal() as db:
        db_user = db.get(UserAccount, uuid.UUID(user.id))
        if db_user is None or not db_user.is_creator:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Creator access required",
            )

        companies = db.scalars(select(Company).order_by(Company.created_at.desc())).all()
        users = db.scalars(select(UserAccount).order_by(UserAccount.created_at.asc())).all()

        rec_counts = {
            cid: int(cnt)
            for cid, cnt in db.execute(
                select(Record.company_id, func.count(Record.id)).group_by(Record.company_id)
            ).all()
            if cid is not None
        }
        thread_counts = {
            cid: int(cnt)
            for cid, cnt in db.execute(
                select(ChatThread.company_id, func.count(ChatThread.id)).group_by(
                    ChatThread.company_id
                )
            ).all()
            if cid is not None
        }
        msg_counts = {
            cid: int(cnt)
            for cid, cnt in db.execute(
                select(ChatThread.company_id, func.count(ChatMessage.id))
                .join(ChatMessage, ChatMessage.thread_id == ChatThread.id)
                .group_by(ChatThread.company_id)
            ).all()
            if cid is not None
        }

        users_by_company: dict[uuid.UUID, list[dict[str, Any]]] = {}
        for u in users:
            users_by_company.setdefault(u.company_id, []).append(
                {
                    "id": str(u.id),
                    "name": u.name,
                    "email": u.email,
                    "role": u.role,
                    "is_active": u.is_active,
                    "is_creator": u.is_creator,
                    "created_at": u.created_at.isoformat(),
                }
            )

        workspaces: list[dict[str, Any]] = []
        registered_count = 0
        sandbox_count = 0
        total_uploads_used = 0
        total_records_count = 0
        total_chat_messages = 0

        for comp in companies:
            if comp.is_creator:
                wtype = "creator"
            elif comp.name.startswith("Sandbox-"):
                wtype = "sandbox"
                sandbox_count += 1
            else:
                wtype = "registered"
                registered_count += 1

            comp_users = users_by_company.get(comp.id, [])
            r_cnt = rec_counts.get(comp.id, 0)
            t_cnt = thread_counts.get(comp.id, 0)
            m_cnt = msg_counts.get(comp.id, 0)

            if not comp.is_creator:
                total_uploads_used += comp.usage_count
            total_records_count += r_cnt
            total_chat_messages += m_cnt

            workspaces.append(
                {
                    "id": str(comp.id),
                    "name": comp.name,
                    "workspace_type": wtype,
                    "usage_count": comp.usage_count,
                    "usage_limit": None if comp.is_creator else comp.usage_limit,
                    "remaining": (
                        None if comp.is_creator else max(0, comp.usage_limit - comp.usage_count)
                    ),
                    "user_count": len(comp_users),
                    "record_count": r_cnt,
                    "chat_thread_count": t_cnt,
                    "chat_message_count": m_cnt,
                    "created_at": comp.created_at.isoformat(),
                    "users": comp_users,
                }
            )

        return {
            "summary": {
                "total_workspaces": len(companies),
                "registered_companies": registered_count,
                "sandbox_workspaces": sandbox_count,
                "total_users": len(users),
                "total_uploads_used": total_uploads_used,
                "total_records_count": total_records_count,
                "total_chat_messages": total_chat_messages,
            },
            "workspaces": workspaces,
        }
