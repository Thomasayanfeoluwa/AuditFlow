"""Background pipeline runner. Called by POST /ingest after the response returns."""

from __future__ import annotations

import logging
import os
import subprocess
import uuid
from functools import lru_cache
from typing import Any

from app.config import settings
from app.connectors import deliver_approved_record, notify_record_status
from app.db.models import Document, Record
from app.db.session import SessionLocal
from app.graph.build import build_graph_persistent
from app.graph.nodes.extract import PROMPT_VERSION as R1_PROMPT_VERSION
from app.graph.nodes.second_read import PROMPT_VERSION as R2_PROMPT_VERSION
from app.graph.persist import sync_record_from_state
from app.observability.logging import bind_log_context, log_event
from app.observability.tracing import (
    flush_langfuse,
    get_langgraph_callback,
    observe_trace_attributes,
)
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


@lru_cache(maxsize=1)
def _resolve_git_sha() -> str:
    env_sha = (settings.git_sha or os.environ.get("GIT_SHA") or "").strip()
    if env_sha:
        return env_sha[:40]
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
        if out:
            return out[:40]
    except Exception:
        pass
    return "unknown"


def _get_graph():
    """Indirection so tests can monkeypatch without touching build_graph_persistent."""
    return build_graph_persistent()


def run_pipeline(record_id: str) -> None:
    db = SessionLocal()
    with bind_log_context(record_id=record_id):
        try:
            record = db.get(Record, uuid.UUID(record_id))
            if record is None:
                logger.error("run_pipeline: record %s not found", record_id)
                return
            doc = db.get(Document, record.document_id)
            if doc is None:
                logger.error("run_pipeline: document for %s not found", record_id)
                return

            log_event(
                logger,
                logging.INFO,
                "pipeline.started",
                f"Starting pipeline for {doc.filename}",
                file_type=doc.file_type,
                uploaded_by=doc.uploaded_by,
            )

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
            config: dict[str, Any] = {"configurable": {"thread_id": record_id}}
            cb, _ = get_langgraph_callback(record_id=record_id)
            if cb is not None:
                config["callbacks"] = [cb]

            with observe_trace_attributes(
                trace_name="invoice.pipeline",
                session_id=record_id,
                user_id=doc.uploaded_by,
                metadata={"file_type": doc.file_type, "filename": doc.filename},
                tags=["pipeline", doc.file_type],
            ):
                final = _get_graph().invoke(state, config=config)

            sync_record_from_state(
                db, record, final, r2_prompt_version=R2_PROMPT_VERSION
            )
            route = final.get("route", "needs_review")
            record.status = _ROUTE_TO_STATUS.get(route, "needs_review")
            record.flags = [
                f.model_dump(mode="json") if hasattr(f, "model_dump") else f
                for f in (final.get("validation_flags") or [])
            ]
            inv_source = final.get("inv_source") or "failed"
            record.reader1_model_id = (
                settings.gemini_model if inv_source == "gemini" else inv_source
            )[:128]
            record.reader1_prompt_version = R1_PROMPT_VERSION[:32]
            record.reader2_model_id = (final.get("r2_model") or "")[:128] or None
            record.reader2_prompt_version = R2_PROMPT_VERSION[:32]
            record.git_sha = _resolve_git_sha()
            db.commit()
            log_event(
                logger,
                logging.INFO,
                "pipeline.finished",
                f"Pipeline finished with status {record.status}",
                status=record.status,
                flag_count=len(record.flags),
                reader2_model=record.reader2_model_id,
            )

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
            flush_langfuse()
            db.close()
