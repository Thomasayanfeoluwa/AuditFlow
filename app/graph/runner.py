"""Background pipeline runner. Called by POST /ingest after the response returns."""

from __future__ import annotations

import logging
import uuid

from app.connectors import deliver_approved_record, notify_record_status
from app.db.models import Document, Record
from app.db.session import SessionLocal
from app.graph.build import build_graph_persistent
from app.parsers.router import parse
from app.retrieval.store import index_parsed_document
from app.storage import get_storage

logger = logging.getLogger("app.graph.runner")

_ROUTE_TO_STATUS = {
    "auto_approve": "auto_approved",
    "needs_review": "needs_review",
    "needs_review_note": "needs_review_note",
    "blocked": "blocked",
}


def _get_graph():
    """Indirection so tests can monkeypatch without touching build_graph_persistent."""
    return build_graph_persistent()


def run_pipeline(record_id: str) -> None:
    db = SessionLocal()
    try:
        record = db.get(Record, uuid.UUID(record_id))
        if record is None:
            logger.error("run_pipeline: record %s not found", record_id)
            return
        doc = db.get(Document, record.document_id)
        if doc is None:
            logger.error("run_pipeline: document for %s not found", record_id)
            return

        record.status = "processing"
        db.commit()

        storage = get_storage()
        local_path = storage.path_for(doc.storage_path)
        parsed = parse(local_path, doc.file_type)

        try:
            index_parsed_document(
                db,
                record_id=record.id,
                document_id=doc.id,
                parsed=parsed,
            )
        except Exception as exc:
            logger.warning("chunk indexing skipped for %s: %s", record_id, exc)
            db.rollback()

        img_bytes: bytes | None = None
        text = parsed.text
        if doc.file_type in ("image", "pdf"):
            img_bytes = local_path.read_bytes()
            if doc.file_type == "image":
                text = ""

        state = {
            "record_id": record_id,
            "file_path": str(local_path),
            "text": text,
            "img_bytes": img_bytes,
            "mime": doc.mime_type or "",
            "ocr_text": parsed.text,
        }
        config = {"configurable": {"thread_id": record_id}}
        final = _get_graph().invoke(state, config=config)

        route = final.get("route", "needs_review")
        record.status = _ROUTE_TO_STATUS.get(route, "needs_review")
        record.flags = [
            f.model_dump(mode="json") if hasattr(f, "model_dump") else f
            for f in (final.get("validation_flags") or [])
        ]
        record.reader2_model_id = (final.get("r2_model") or "")[:128] or None
        db.commit()
        logger.info("run_pipeline: %s -> %s", record_id, record.status)

        if record.status == "auto_approved":
            deliver_approved_record(db, record, actor="system")
        elif record.status in ("needs_review", "needs_review_note", "blocked"):
            notify_record_status(
                db, record, event_kind="needs_review", actor="system"
            )
    except Exception:
        logger.exception("run_pipeline failed for %s", record_id)
        try:
            record = db.get(Record, uuid.UUID(record_id))
            if record is not None:
                record.status = "failed"
                db.commit()
        except Exception:
            logger.exception("run_pipeline: could not mark %s as failed", record_id)
    finally:
        db.close()
