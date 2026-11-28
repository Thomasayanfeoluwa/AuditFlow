"""HTTP endpoints for ingestion. POST /ingest."""

import logging
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, Record
from app.db.session import get_db
from app.graph.runner import run_pipeline
from app.intake.checks import MAX_SIZE_BYTES, check_file
from app.storage import get_storage

logger = logging.getLogger("app.intake.router")
router = APIRouter()


@router.post("/ingest")
async def ingest(
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, str]:
    content = await file.read()
    if len(content) > MAX_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds {MAX_SIZE_BYTES:,} bytes",
        )

    suffix = Path(file.filename or "upload").suffix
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
    storage_path = storage.save(file.filename or "upload", content)

    doc = Document(
        sha256_hash=result.sha256,
        filename=file.filename or "upload",
        file_type=result.file_type,
        mime_type=result.mime_type,
        size_bytes=result.size_bytes,
        storage_path=storage_path,
    )
    db.add(doc)
    db.flush()

    record = Record(document_id=doc.id, status="pending", flags=[])
    db.add(record)
    db.commit()
    db.refresh(record)

    record_id = str(record.id)
    background_tasks.add_task(run_pipeline, record_id)
    return {"record_id": record_id}
