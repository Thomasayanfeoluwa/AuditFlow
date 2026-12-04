"""HTTP endpoints for document and batch ingestion."""

import logging
import tempfile
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import (
    Role,
    User,
    check_and_increment_usage,
    get_optional_user,
    require_role,
)
from app.db.models import AuditEvent, Batch, Document, Record
from app.db.session import SessionLocal, get_db
from app.graph.runner import run_pipeline
from app.intake.checks import MAX_SIZE_BYTES, check_file
from app.storage import get_storage

logger = logging.getLogger("app.intake.router")
router = APIRouter()


def _save_single_upload(
    db: Session,
    filename: str,
    content: bytes,
    uploaded_by: str,
    company_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
) -> tuple[Document, Record]:
    """Validate, store, and create Document + Record + AuditEvent rows."""
    if len(content) > MAX_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File '{filename}' exceeds {MAX_SIZE_BYTES:,} bytes",
        )

    suffix = Path(filename or "upload").suffix
    tmp_path: Path
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        existing_hashes = set(db.scalars(select(Document.sha256_hash)).all())
        result = check_file(tmp_path, existing_hashes)
        if not result.accepted:
            raise HTTPException(status_code=400, detail=result.reason or "File rejected")
        if result.file_type is None:
            raise HTTPException(status_code=400, detail="Could not determine file type")
    finally:
        tmp_path.unlink(missing_ok=True)

    storage = get_storage()
    storage_path = storage.save(filename or "upload", content)

    doc = Document(
        company_id=company_id,
        sha256_hash=result.sha256,
        filename=filename or "upload",
        file_type=result.file_type,
        mime_type=result.mime_type,
        size_bytes=result.size_bytes,
        storage_path=storage_path,
        uploaded_by=uploaded_by,
        batch_id=batch_id,
    )
    db.add(doc)
    db.flush()

    record = Record(
        company_id=company_id,
        document_id=doc.id,
        status="pending",
        flags=[],
    )
    db.add(record)
    db.flush()

    audit = AuditEvent(
        company_id=company_id,
        record_id=record.id,
        event_type="document.uploaded",
        actor=uploaded_by,
        payload={
            "filename": doc.filename,
            "file_type": doc.file_type,
            "size_bytes": doc.size_bytes,
            "batch_id": str(batch_id) if batch_id else None,
        },
    )
    db.add(audit)
    return doc, record


@router.post("/ingest")
async def ingest(
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User | None, Depends(get_optional_user)] = None,
) -> dict[str, str]:
    company_uuid = (
        uuid.UUID(user.company_id) if user and user.company_id else None
    )
    if user and user.company_id:
        check_and_increment_usage(db, user.company_id)

    content = await file.read()
    uploader = user.email if user else "system"
    _, record = _save_single_upload(
        db=db,
        filename=file.filename or "upload",
        content=content,
        uploaded_by=uploader,
        company_id=company_uuid,
    )
    db.commit()
    db.refresh(record)

    record_id = str(record.id)
    background_tasks.add_task(run_pipeline, record_id)
    return {"record_id": record_id}


@router.post("/batches")
async def create_batch(
    background_tasks: BackgroundTasks,
    files: Annotated[list[UploadFile], File()],
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required")

    company_uuid = uuid.UUID(user.company_id) if user.company_id else None
    if user.company_id:
        check_and_increment_usage(db, user.company_id)

    batch = Batch(
        company_id=company_uuid,
        uploaded_by=user.email,
        file_count=len(files),
        status="processing",
    )
    db.add(batch)
    db.flush()

    accepted_records: list[dict[str, str]] = []
    rejected_files: list[dict[str, str]] = []

    for upload in files:
        fname = upload.filename or "upload"
        content = await upload.read()
        try:
            doc, record = _save_single_upload(
                db=db,
                filename=fname,
                content=content,
                uploaded_by=user.email,
                company_id=company_uuid,
                batch_id=batch.id,
            )
            accepted_records.append(
                {"record_id": str(record.id), "filename": doc.filename}
            )
        except HTTPException as exc:
            rejected_files.append({"filename": fname, "reason": str(exc.detail)})

    if not accepted_records:
        batch.status = "failed"

    db.commit()

    for item in accepted_records:
        background_tasks.add_task(run_pipeline, item["record_id"])

    return {
        "batch_id": str(batch.id),
        "file_count": len(files),
        "accepted_count": len(accepted_records),
        "rejected_count": len(rejected_files),
        "accepted": accepted_records,
        "rejected": rejected_files,
        "status": batch.status,
    }


@router.get("/batches")
def list_batches(
    user: Annotated[User, Depends(require_role(Role.uploader))],
    limit: int = 20,
) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        stmt = select(Batch).order_by(Batch.created_at.desc()).limit(limit)
        if user.company_id:
            stmt = stmt.where(Batch.company_id == uuid.UUID(user.company_id))
        if user.role == Role.uploader:
            stmt = stmt.where(Batch.uploaded_by == user.email)
        batches = db.scalars(stmt).all()
        return [
            {
                "id": str(b.id),
                "uploaded_by": b.uploaded_by,
                "file_count": b.file_count,
                "status": b.status,
                "created_at": b.created_at.isoformat(),
            }
            for b in batches
        ]


@router.get("/batches/{batch_id}")
def get_batch(
    batch_id: str,
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> dict[str, Any]:
    try:
        batch_uuid = uuid.UUID(batch_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid batch_id") from exc

    with SessionLocal() as db:
        batch = db.get(Batch, batch_uuid)
        if batch is None:
            raise HTTPException(status_code=404, detail="batch not found")
        if user.company_id and batch.company_id != uuid.UUID(user.company_id):
            raise HTTPException(status_code=403, detail="Access denied")
        if user.role == Role.uploader and batch.uploaded_by != user.email:
            raise HTTPException(status_code=403, detail="Access denied")

        docs = db.scalars(select(Document).where(Document.batch_id == batch_uuid)).all()
        doc_ids = [d.id for d in docs]
        records = (
            db.scalars(select(Record).where(Record.document_id.in_(doc_ids))).all()
            if doc_ids
            else []
        )
        doc_by_id = {d.id: d for d in docs}

        counts = {
            "pending": 0,
            "processing": 0,
            "auto_approved": 0,
            "approved": 0,
            "needs_review": 0,
            "needs_review_note": 0,
            "blocked": 0,
            "rejected": 0,
            "failed": 0,
        }
        items = []
        for r in records:
            counts[r.status] = counts.get(r.status, 0) + 1
            d = doc_by_id.get(r.document_id)
            items.append(
                {
                    "record_id": str(r.id),
                    "filename": d.filename if d else "unknown",
                    "file_type": d.file_type if d else "unknown",
                    "size_bytes": d.size_bytes if d else 0,
                    "status": r.status,
                    "vendor": r.vendor,
                    "total": str(r.total) if r.total is not None else None,
                    "currency": r.currency,
                }
            )

        terminal = {"auto_approved", "approved", "rejected", "failed"}
        done_count = sum(1 for r in records if r.status in terminal)
        computed_status = (
            "completed" if records and done_count == len(records) else batch.status
        )

        return {
            "id": str(batch.id),
            "uploaded_by": batch.uploaded_by,
            "file_count": batch.file_count,
            "status": computed_status,
            "created_at": batch.created_at.isoformat(),
            "counts": counts,
            "items": items,
        }
