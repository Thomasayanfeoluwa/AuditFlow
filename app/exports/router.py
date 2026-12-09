"""FastAPI router for Phase 11B PDF, Excel, CSV, JSON, Batch, and background exports."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.analytics.charts import generate_all_eligible_charts
from app.auth import Role, User, require_role
from app.config import settings
from app.db.models import AuditEvent, Batch, Document, Export, Record
from app.db.session import SessionLocal
from app.exports.excel import (
    build_records_csv_bytes,
    build_records_excel_bytes,
    build_records_json_bytes,
)
from app.exports.pdf import build_record_pdf_bytes, build_report_pdf_bytes
from app.exports.safe_cells import build_export_stamp, format_stamp_line
from app.storage import get_storage

router = APIRouter(tags=["exports"])


class CreateExportJobRequest(BaseModel):
    export_type: str  # "xlsx" | "csv" | "json" | "report_pdf"
    status_filter: str | None = None
    vendor: str | None = None
    currency: str | None = None
    search: str | None = None


def _company_uuid(user: User) -> uuid.UUID | None:
    if not user.company_id:
        return None
    try:
        return uuid.UUID(user.company_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid company_id") from exc


def _query_filtered_records(
    db: Session,
    *,
    company_id: uuid.UUID | None,
    status_filter: str | None = None,
    vendor: str | None = None,
    currency: str | None = None,
    search: str | None = None,
    batch_id: uuid.UUID | None = None,
    approved_only: bool = False,
) -> list[Record]:
    stmt = (
        select(Record)
        .outerjoin(Document, Record.document_id == Document.id)
        .options(
            selectinload(Record.document),
            selectinload(Record.line_items),
            selectinload(Record.decisions),
        )
    )
    if company_id is not None:
        stmt = stmt.where(Record.company_id == company_id)
    if batch_id is not None:
        stmt = stmt.where(Document.batch_id == batch_id)
    if approved_only:
        stmt = stmt.where(Record.status.in_(["approved", "auto_approved"]))
    elif status_filter:
        stmt = stmt.where(Record.status == status_filter.strip())
    if vendor:
        stmt = stmt.where(Record.vendor.ilike(f"%{vendor.strip()}%"))
    if currency:
        stmt = stmt.where(Record.currency == currency.strip().upper())
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Record.vendor.ilike(pattern),
                Record.invoice_number.ilike(pattern),
                Document.filename.ilike(pattern),
            )
        )

    return list(
        db.scalars(
            stmt.order_by(Record.created_at.desc()).limit(settings.export_max_rows)
        ).all()
    )


def _log_export_download(
    db: Session,
    *,
    user: User,
    company_id: uuid.UUID | None,
    export_type: str,
    record_count: int,
    filters: dict[str, Any] | None = None,
    record_id: uuid.UUID | None = None,
    file_path: str | None = None,
) -> Export:
    clean_filters = {
        k: v for k, v in (filters or {}).items() if v not in (None, "", [])
    }
    if company_id is not None:
        clean_filters["_company_id"] = str(company_id)

    now = datetime.now(UTC)
    exp_row = Export(
        user_id=user.email,
        export_type=export_type,
        filters=clean_filters,
        record_count=record_count,
        file_path=file_path,
        status="completed",
        completed_at=now,
    )
    db.add(exp_row)
    db.add(
        AuditEvent(
            company_id=company_id,
            record_id=record_id,
            event_type="export.downloaded",
            actor=user.email,
            payload={
                "export_type": export_type,
                "record_count": record_count,
                "filters": {k: v for k, v in clean_filters.items() if k != "_company_id"},
            },
        )
    )
    db.commit()
    db.refresh(exp_row)
    return exp_row


def _sign_export_token(export_id: str, company_id: str | None, ttl_minutes: int) -> str:
    exp_ts = int(time.time()) + max(1, ttl_minutes) * 60
    payload = json.dumps(
        {"export_id": export_id, "company_id": company_id, "exp": exp_ts},
        separators=(",", ":"),
    ).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(
        settings.auth_secret.encode("utf-8"),
        b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{b64}.{sig}"


def _verify_export_token(token: str, expected_export_id: str) -> dict[str, Any]:
    if not token or "." not in token:
        raise HTTPException(status_code=403, detail="Invalid export download token")
    b64, sig = token.rsplit(".", 1)
    expected = hmac.new(
        settings.auth_secret.encode("utf-8"),
        b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=403, detail="Invalid export token signature")
    pad = "=" * (-len(b64) % 4)
    data = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
    if str(data.get("export_id")) != expected_export_id:
        raise HTTPException(status_code=403, detail="Export token mismatch")
    if int(data.get("exp", 0)) < int(time.time()):
        raise HTTPException(status_code=410, detail="Export download link expired")
    return data


# ── Single Record Evidence Pack PDF ──────────────────────────────────────────


@router.get("/records/{record_id}/export.pdf")
def export_record_pdf(
    record_id: str,
    user: Annotated[User, Depends(require_role(Role.reviewer))],
) -> Response:
    try:
        rec_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    company_uuid = _company_uuid(user)
    with SessionLocal() as db:
        rec = db.scalar(
            select(Record)
            .where(Record.id == rec_uuid)
            .options(
                selectinload(Record.document),
                selectinload(Record.line_items),
            )
        )
        if rec is None:
            raise HTTPException(status_code=404, detail="record not found")
        if company_uuid is not None and rec.company_id != company_uuid:
            raise HTTPException(status_code=403, detail="Access denied")

        pdf_bytes = build_record_pdf_bytes(db, rec)
        _log_export_download(
            db,
            user=user,
            company_id=company_uuid,
            export_type="record_pdf",
            record_count=1,
            filters={"record_id": str(rec.id)},
            record_id=rec.id,
        )

    inv_label = (rec.invoice_number or str(rec.id)[:8]).replace(" ", "_")
    stamp = format_stamp_line(
        build_export_stamp(record_count=1, filters={"record_id": str(rec.id)})
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="evidence_{inv_label}.pdf"',
            "X-AuditFlow-Export-Stamp": stamp,
        },
    )


# ── Filtered List Exports (Excel, CSV, JSON) ─────────────────────────────────


@router.get("/records/export.xlsx")
def export_records_excel(
    user: Annotated[User, Depends(require_role(Role.reviewer))],
    status_filter: str | None = None,
    vendor: str | None = None,
    currency: str | None = None,
    search: str | None = None,
) -> Response:
    company_uuid = _company_uuid(user)
    filters = {
        "status_filter": status_filter,
        "vendor": vendor,
        "currency": currency,
        "search": search,
    }
    with SessionLocal() as db:
        records = _query_filtered_records(db, company_id=company_uuid, **filters)
        xlsx_bytes = build_records_excel_bytes(records, filters=filters)
        _log_export_download(
            db,
            user=user,
            company_id=company_uuid,
            export_type="records_xlsx",
            record_count=len(records),
            filters=filters,
        )

    ts = datetime.now(UTC).strftime("%Y%m%d")
    stamp = format_stamp_line(
        build_export_stamp(record_count=len(records), filters=filters)
    )
    return Response(
        content=xlsx_bytes,
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={
            "Content-Disposition": f'attachment; filename="auditflow_records_{ts}.xlsx"',
            "X-AuditFlow-Export-Stamp": stamp,
        },
    )


@router.get("/records/export.csv")
def export_records_csv(
    user: Annotated[User, Depends(require_role(Role.reviewer))],
    status_filter: str | None = None,
    vendor: str | None = None,
    currency: str | None = None,
    search: str | None = None,
) -> Response:
    company_uuid = _company_uuid(user)
    filters = {
        "status_filter": status_filter,
        "vendor": vendor,
        "currency": currency,
        "search": search,
    }
    with SessionLocal() as db:
        records = _query_filtered_records(db, company_id=company_uuid, **filters)
        csv_bytes = build_records_csv_bytes(records)
        _log_export_download(
            db,
            user=user,
            company_id=company_uuid,
            export_type="records_csv",
            record_count=len(records),
            filters=filters,
        )

    ts = datetime.now(UTC).strftime("%Y%m%d")
    stamp = format_stamp_line(
        build_export_stamp(record_count=len(records), filters=filters)
    )
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="auditflow_records_{ts}.csv"',
            "X-AuditFlow-Export-Stamp": stamp,
        },
    )


@router.get("/records/export.json")
def export_records_json(
    user: Annotated[User, Depends(require_role(Role.reviewer))],
    status_filter: str | None = None,
    vendor: str | None = None,
    currency: str | None = None,
    search: str | None = None,
) -> Response:
    company_uuid = _company_uuid(user)
    filters = {
        "status_filter": status_filter,
        "vendor": vendor,
        "currency": currency,
        "search": search,
    }
    with SessionLocal() as db:
        records = _query_filtered_records(db, company_id=company_uuid, **filters)
        json_bytes = build_records_json_bytes(records, filters=filters)
        _log_export_download(
            db,
            user=user,
            company_id=company_uuid,
            export_type="records_json",
            record_count=len(records),
            filters=filters,
        )

    ts = datetime.now(UTC).strftime("%Y%m%d")
    return Response(
        content=json_bytes,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="auditflow_records_{ts}.json"'
        },
    )


# ── Batch Exports (Approved Records Only) ────────────────────────────────────


@router.get("/batches/{batch_id}/export.{fmt}")
def export_batch_records(
    batch_id: str,
    fmt: str,
    user: Annotated[User, Depends(require_role(Role.reviewer))],
) -> Response:
    clean_fmt = fmt.strip().lower()
    if clean_fmt not in ("csv", "xlsx", "json"):
        raise HTTPException(
            status_code=400, detail="Batch export supports csv, xlsx, or json."
        )
    try:
        batch_uuid = uuid.UUID(batch_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid batch_id") from exc

    company_uuid = _company_uuid(user)
    with SessionLocal() as db:
        batch = db.get(Batch, batch_uuid)
        if batch is None:
            raise HTTPException(status_code=404, detail="batch not found")
        if company_uuid is not None and batch.company_id != company_uuid:
            raise HTTPException(status_code=403, detail="Access denied")

        filters = {"batch_id": batch_id, "approved_only": True}
        records = _query_filtered_records(
            db,
            company_id=company_uuid,
            batch_id=batch_uuid,
            approved_only=True,
        )
        _log_export_download(
            db,
            user=user,
            company_id=company_uuid,
            export_type=f"batch_{clean_fmt}",
            record_count=len(records),
            filters=filters,
        )

    short_id = batch_id[:8]
    stamp = format_stamp_line(
        build_export_stamp(record_count=len(records), filters=filters)
    )
    if clean_fmt == "csv":
        return Response(
            content=build_records_csv_bytes(records),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="batch_{short_id}.csv"',
                "X-AuditFlow-Export-Stamp": stamp,
            },
        )
    if clean_fmt == "json":
        return Response(
            content=build_records_json_bytes(records, filters=filters),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="batch_{short_id}.json"'
            },
        )
    return Response(
        content=build_records_excel_bytes(
            records, filters=filters, include_line_items=True
        ),
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={
            "Content-Disposition": f'attachment; filename="batch_{short_id}.xlsx"',
            "X-AuditFlow-Export-Stamp": stamp,
        },
    )


# ── Executive Report PDF ─────────────────────────────────────────────────────


@router.get("/report.pdf")
def export_executive_report_pdf(
    user: Annotated[User, Depends(require_role(Role.reviewer))],
    status_filter: str | None = None,
) -> Response:
    company_uuid = _company_uuid(user)
    filters = {"status_filter": status_filter}
    with SessionLocal() as db:
        records = _query_filtered_records(
            db, company_id=company_uuid, status_filter=status_filter
        )
        plots_res = generate_all_eligible_charts(db, company_uuid)
        chart_paths = [
            g["file_path"]
            for g in plots_res.get("generated", [])
            if g.get("file_path")
        ]
        pdf_bytes = build_report_pdf_bytes(
            records, chart_paths=chart_paths, filters=filters
        )
        _log_export_download(
            db,
            user=user,
            company_id=company_uuid,
            export_type="report_pdf",
            record_count=len(records),
            filters=filters,
        )

    ts = datetime.now(UTC).strftime("%Y%m%d")
    stamp = format_stamp_line(
        build_export_stamp(record_count=len(records), filters=filters)
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="auditflow_executive_{ts}.pdf"',
            "X-AuditFlow-Export-Stamp": stamp,
        },
    )


# ── Background Export Jobs & Expiring Download Links ─────────────────────────


def _run_background_export_job(
    export_id: str,
    company_id_str: str | None,
    body_dict: dict[str, Any],
) -> None:
    export_uuid = uuid.UUID(export_id)
    comp_uuid = uuid.UUID(company_id_str) if company_id_str else None
    etype = body_dict["export_type"]
    filters = {
        k: body_dict.get(k)
        for k in ("status_filter", "vendor", "currency", "search")
        if body_dict.get(k)
    }

    with SessionLocal() as db:
        job = db.get(Export, export_uuid)
        if job is None:
            return
        try:
            records = _query_filtered_records(db, company_id=comp_uuid, **filters)
            if etype == "xlsx":
                raw = build_records_excel_bytes(records, filters=filters)
                fname = f"export_{export_id[:8]}.xlsx"
            elif etype == "csv":
                raw = build_records_csv_bytes(records)
                fname = f"export_{export_id[:8]}.csv"
            elif etype == "json":
                raw = build_records_json_bytes(records, filters=filters)
                fname = f"export_{export_id[:8]}.json"
            else:
                plots = generate_all_eligible_charts(db, comp_uuid)
                cpaths = [
                    g["file_path"] for g in plots.get("generated", []) if g.get("file_path")
                ]
                raw = build_report_pdf_bytes(records, chart_paths=cpaths, filters=filters)
                fname = f"report_{export_id[:8]}.pdf"

            storage_key = get_storage().save(fname, raw)
            job.file_path = storage_key
            job.record_count = len(records)
            job.status = "completed"
            job.completed_at = datetime.now(UTC)
            db.commit()
        except Exception:
            job.status = "failed"
            job.completed_at = datetime.now(UTC)
            db.commit()


@router.post("/exports")
def create_background_export(
    body: CreateExportJobRequest,
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(require_role(Role.reviewer))],
) -> dict[str, Any]:
    etype = body.export_type.strip().lower()
    if etype not in ("xlsx", "csv", "json", "report_pdf"):
        raise HTTPException(
            status_code=400,
            detail="export_type must be one of: xlsx, csv, json, report_pdf",
        )
    company_uuid = _company_uuid(user)
    filters = {
        k: v
        for k, v in {
            "status_filter": body.status_filter,
            "vendor": body.vendor,
            "currency": body.currency,
            "search": body.search,
        }.items()
        if v
    }
    if company_uuid is not None:
        filters["_company_id"] = str(company_uuid)

    with SessionLocal() as db:
        job = Export(
            user_id=user.email,
            export_type=etype,
            filters=filters,
            status="pending",
        )
        db.add(job)
        db.add(
            AuditEvent(
                company_id=company_uuid,
                event_type="export.requested",
                actor=user.email,
                payload={"export_type": etype},
            )
        )
        db.commit()
        db.refresh(job)
        export_id = str(job.id)

    background_tasks.add_task(
        _run_background_export_job,
        export_id,
        user.company_id,
        body.model_dump(),
    )

    token = _sign_export_token(
        export_id, user.company_id, settings.export_link_ttl_minutes
    )
    expires_at = datetime.now(UTC) + timedelta(
        minutes=settings.export_link_ttl_minutes
    )
    return {
        "export_id": export_id,
        "export_type": etype,
        "status": "pending",
        "download_url": f"/exports/{export_id}/download?token={token}",
        "expires_at": expires_at.isoformat(),
    }


@router.get("/exports")
def list_exports_history(
    user: Annotated[User, Depends(require_role(Role.reviewer))],
    limit: int = 30,
) -> list[dict[str, Any]]:
    safe_limit = max(1, min(limit, 100))
    company_uuid = _company_uuid(user)
    with SessionLocal() as db:
        stmt = select(Export).order_by(Export.created_at.desc()).limit(safe_limit)
        if company_uuid is not None:
            stmt = stmt.where(
                Export.filters["_company_id"].astext == str(company_uuid)
            )
        rows = db.scalars(stmt).all()
        out = []
        for r in rows:
            dl_url = None
            if r.status == "completed" and r.file_path:
                tok = _sign_export_token(
                    str(r.id), user.company_id, settings.export_link_ttl_minutes
                )
                dl_url = f"/exports/{r.id}/download?token={tok}"
            out.append(
                {
                    "id": str(r.id),
                    "user_id": r.user_id,
                    "export_type": r.export_type,
                    "record_count": r.record_count,
                    "status": r.status,
                    "download_url": dl_url,
                    "created_at": r.created_at.isoformat(),
                    "completed_at": r.completed_at.isoformat()
                    if r.completed_at
                    else None,
                }
            )
        return out


@router.get("/exports/{export_id}/download")
def download_background_export(
    export_id: str,
    token: Annotated[str, Query()],
):
    token_data = _verify_export_token(token, export_id)
    try:
        export_uuid = uuid.UUID(export_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid export_id") from exc

    with SessionLocal() as db:
        job = db.get(Export, export_uuid)
        if job is None:
            raise HTTPException(status_code=404, detail="Export job not found")
        if job.status != "completed" or not job.file_path:
            raise HTTPException(status_code=409, detail=f"Export is {job.status}")

        job_comp = (job.filters or {}).get("_company_id")
        if job_comp and str(token_data.get("company_id") or "") != str(job_comp):
            raise HTTPException(status_code=403, detail="Access denied")

        disk_path = get_storage().path_for(job.file_path)
        if not disk_path.exists():
            disk_path = Path(job.file_path)
        if not disk_path.exists():
            raise HTTPException(status_code=404, detail="Export file missing")

        media_map = {
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "csv": "text/csv; charset=utf-8",
            "json": "application/json",
            "report_pdf": "application/pdf",
        }
        return FileResponse(
            path=disk_path,
            media_type=media_map.get(job.export_type, "application/octet-stream"),
            filename=disk_path.name,
        )
