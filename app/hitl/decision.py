"""Decision payload, insertion, and audit writes."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditEvent, Decision, Record

logger = logging.getLogger("app.hitl.decision")

ALLOWED_ACTIONS = {"approve", "reject", "modify"}
ALLOWED_INSTRUCTION_MODES = {"note", "research"}
REJECT_REASONS = {
    "wrong_company", "suspected_fake", "duplicate",
    "wrong_amount", "other",
}


def validate_payload(payload: dict[str, Any]) -> dict[str, Any]:
    action = payload.get("action")
    if action not in ALLOWED_ACTIONS:
        raise ValueError(f"action must be one of {ALLOWED_ACTIONS}")
    key = payload.get("decision_key") or uuid.uuid4().hex
    if not isinstance(key, str) or not key:
        raise ValueError("decision_key must be a non-empty string")
    version = payload.get("record_version")
    if not isinstance(version, int):
        raise ValueError("record_version must be an integer")
    reason = payload.get("reason")
    if action == "reject" and reason not in REJECT_REASONS:
        raise ValueError(f"reject requires reason from {REJECT_REASONS}")
    edits = payload.get("edits")
    if edits is not None and not isinstance(edits, dict):
        raise ValueError("edits must be an object")
    if edits is not None:
        from datetime import date as _date
        from decimal import Decimal, InvalidOperation

        cleaned_edits: dict[str, Any] = {}
        for k, v in edits.items():
            if isinstance(v, str):
                s = v.strip()
                if not s:
                    cleaned_edits[k] = None
                elif k in ("subtotal", "tax", "total"):
                    normalized = s.replace(",", "")
                    try:
                        Decimal(normalized)
                    except InvalidOperation as exc:
                        raise ValueError(f"{k} must be a valid number") from exc
                    cleaned_edits[k] = normalized
                elif k == "invoice_date":
                    try:
                        _date.fromisoformat(s)
                    except ValueError as exc:
                        raise ValueError("invoice_date must be YYYY-MM-DD") from exc
                    cleaned_edits[k] = s
                elif k == "currency":
                    if len(s) != 3:
                        raise ValueError("currency must be a 3-letter code")
                    cleaned_edits[k] = s.upper()
                else:
                    cleaned_edits[k] = s
            else:
                cleaned_edits[k] = v
        edits = cleaned_edits
    instruction = payload.get("instruction")
    if instruction is not None and not isinstance(instruction, str):
        raise ValueError("instruction must be a string")
    raw_mode = payload.get("instruction_mode")
    if raw_mode is None or (isinstance(raw_mode, str) and not raw_mode.strip()):
        instruction_mode = "note"
    elif (
        isinstance(raw_mode, str)
        and raw_mode.strip().lower() in ALLOWED_INSTRUCTION_MODES
    ):
        instruction_mode = raw_mode.strip().lower()
    else:
        raise ValueError(
            f"instruction_mode must be one of {sorted(ALLOWED_INSTRUCTION_MODES)}"
        )
    return {
        "action": action,
        "decision_key": key,
        "record_version": version,
        "reason": reason,
        "edits": edits,
        "instruction": instruction,
        "instruction_mode": instruction_mode,
        "user_id": payload.get("user_id") or "unknown",
        "user_role": payload.get("user_role") or "reviewer",
    }


def insert_decision(
    db: Session, record: Record, payload: dict[str, Any]
) -> Decision:
    row = Decision(
        record_id=record.id,
        decision_key=payload["decision_key"],
        action=payload["action"],
        edits=payload["edits"],
        instruction=payload["instruction"],
        reason=payload["reason"],
        user_id=payload["user_id"],
        user_role=payload["user_role"],
        record_version=payload["record_version"],
    )
    db.add(row)
    record.version += 1
    db.commit()
    db.refresh(row)
    return row


def write_audit(
    db: Session, record: Record, action: str, actor: str, extra: dict[str, Any]
) -> None:
    db.add(AuditEvent(
        company_id=record.company_id,
        record_id=record.id,
        event_type=f"decision.{action}",
        actor=actor,
        payload=extra,
    ))
    db.commit()
