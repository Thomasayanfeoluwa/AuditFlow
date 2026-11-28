"""Commit node: saves the human's final decision."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from app.db.models import Record
from app.db.session import SessionLocal
from app.graph.state import GraphState

logger = logging.getLogger("app.graph.commit")


def node_commit(state: GraphState) -> dict[str, Any]:
    decision = state.get("decision")
    record_id_str = state.get("record_id")
    if not decision or not record_id_str:
        return {}

    try:
        record_id = uuid.UUID(record_id_str)
    except (ValueError, TypeError):
        return {}

    action = decision.get("action")
    if action not in ("approve", "reject"):
        return {}

    db = SessionLocal()
    try:
        record = db.get(Record, record_id)
        if record is None:
            return {}

        if action == "approve":
            edits = decision.get("edits") or {}
            for key, value in edits.items():
                if hasattr(record, key):
                    setattr(record, key, value)
            record.status = "approved"
        else:  # reject
            record.status = "rejected"

        db.commit()
        return {"route": record.status}
    finally:
        db.close()
