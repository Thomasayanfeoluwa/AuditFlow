"""Commit node: saves the human's final decision."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from app.db.models import Record
from app.db.session import SessionLocal
from app.graph.persist import sync_record_from_state
from app.graph.state import GraphState

logger = logging.getLogger("app.graph.commit")


def node_commit(state: GraphState) -> dict[str, Any]:
    decision = state.get("decision")
    record_id_str = state.get("record_id")
    if not record_id_str:
        logger.warning("node_commit called without record_id")
        return {}

    if not decision:
        if state.get("route") == "auto_approve":
            action = "approve"
            edits = {}
        else:
            logger.warning("node_commit called without decision for record %s", record_id_str)
            return {}
    else:
        action = decision.get("action")
        edits = decision.get("edits") or {}

    if action not in ("approve", "reject"):
        logger.warning("node_commit received unknown action %r for record %s", action, record_id_str)
        return {}

    try:
        record_id = uuid.UUID(record_id_str)
    except (ValueError, TypeError):
        logger.warning("node_commit received invalid record_id %r", record_id_str)
        return {}

    db = SessionLocal()
    try:
        record = db.get(Record, record_id)
        if record is None:
            logger.warning("node_commit could not find record %s", record_id_str)
            return {}

        if action == "approve":
            sync_record_from_state(db, record, state)
            from datetime import date as _date
            from decimal import Decimal

            for key, value in edits.items():
                if hasattr(record, key):
                    if isinstance(value, str):
                        s = value.strip()
                        if not s:
                            value = None
                        elif key in ("subtotal", "tax", "total"):
                            value = Decimal(s.replace(",", ""))
                        elif key == "invoice_date":
                            value = _date.fromisoformat(s)
                        elif key == "currency":
                            value = s.upper()
                        else:
                            value = s
                    elif key in ("subtotal", "tax", "total") and value is not None:
                        value = Decimal(str(value))
                    setattr(record, key, value)
            record.status = "approved"
        else:  # reject
            record.status = "rejected"

        db.commit()
        return {"route": record.status}
    finally:
        db.close()
