"""Shared bridge feeding files fetched by intake connectors into AuditFlow's pipeline."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from typing import Any

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.orm import Session

from app.db.models import AuditEvent
from app.graph.runner import run_pipeline
from app.intake.router import _save_single_upload

logger = logging.getLogger("app.connectors.intake_bridge")


def ingest_connector_file(
    db: Session,
    *,
    company_id: uuid.UUID | None,
    source_connector: str,
    filename: str,
    content: bytes,
    actor: str,
    source_ref: str = "",
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Callable[[str], Any] = run_pipeline,
) -> dict[str, Any]:
    """Validate, deduplicate, save, and queue one connector-fetched file.

    Returns `{status: "queued" | "skipped", record_id?, filename, reason?}`.
    """
    clean_name = (filename or "document.pdf").strip()
    try:
        doc, record = _save_single_upload(
            db=db,
            filename=clean_name,
            content=content,
            uploaded_by=actor,
            company_id=company_id,
        )
        db.add(
            AuditEvent(
                company_id=company_id,
                record_id=record.id,
                event_type=f"{source_connector}.ingested",
                actor=actor,
                payload={
                    "filename": doc.filename,
                    "source": source_connector,
                    "source_ref": source_ref[:256] if source_ref else None,
                },
            )
        )
        db.commit()
        db.refresh(record)
    except HTTPException as exc:
        detail = str(exc.detail)
        logger.info(
            "Skipped file '%s' from %s (%s)",
            clean_name,
            source_connector,
            detail,
        )
        return {
            "status": "skipped",
            "filename": clean_name,
            "reason": detail,
        }

    record_id = str(record.id)
    if background_tasks is not None:
        background_tasks.add_task(pipeline_fn, record_id)
    else:
        pipeline_fn(record_id)

    return {
        "status": "queued",
        "record_id": record_id,
        "filename": clean_name,
    }
