"""Optimistic locking and idempotency for decisions."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Decision, Record


class VersionConflictError(Exception):
    """Record version changed since the reviewer loaded the page."""


class DuplicateDecisionError(Exception):
    """Same decision_key was already used — idempotent no-op."""


def find_existing_decision(db: Session, decision_key: str) -> Decision | None:
    return db.scalar(select(Decision).where(Decision.decision_key == decision_key))


def check_version(record: Record, expected: int) -> None:
    if record.version != expected:
        raise VersionConflictError(
            f"record version {record.version} != expected {expected}"
        )
