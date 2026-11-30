"""HTTP routes only. Business logic lives in the modules under app/."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException
from langgraph.types import Command
from pydantic import BaseModel

import app.hitl.decision as decision_mod
from app.config import settings
from app.db.models import Record
from app.db.session import SessionLocal
from app.graph.build import build_graph_persistent
from app.hitl.decision import (
    validate_payload,
    write_audit,
)
from app.hitl.locking import (
    VersionConflictError,
    check_version,
    find_existing_decision,
)
from app.intake.router import router as ingest_router

logger = logging.getLogger("app.main")

app = FastAPI(title=settings.app_name, version=settings.app_version)
app.include_router(ingest_router)


class DecisionRequest(BaseModel):
    action: str
    decision_key: str | None = None
    record_version: int
    reason: str | None = None
    edits: dict[str, Any] | None = None
    instruction: str | None = None
    user_id: str | None = None
    user_role: str | None = None


class InvestigatorAnswerRequest(BaseModel):
    answer: str
    user_id: str | None = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": settings.app_version}


@app.post("/records/{record_id}/decision")
def submit_decision(record_id: str, body: DecisionRequest) -> dict[str, Any]:
    try:
        record_uuid = uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    try:
        payload = validate_payload(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    graph = build_graph_persistent()
    config = {"configurable": {"thread_id": record_id}}

    # 1. Pre-flight checks before graph execution
    db = SessionLocal()
    try:
        existing = find_existing_decision(db, payload["decision_key"])
        if existing is not None:
            raise HTTPException(status_code=200, detail="duplicate decision (no-op)")

        record = db.get(Record, record_uuid)
        if record is None:
            raise HTTPException(status_code=404, detail="record not found")

        try:
            check_version(record, payload["record_version"])
        except VersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        snapshot = graph.get_state(config)
        if (
            not snapshot.interrupts
            or str(snapshot.values.get("record_id")) != record_id
        ):
            raise HTTPException(
                status_code=409, detail="record is not awaiting review"
            )
    finally:
        db.close()

    # 2. Resume graph first — if this fails, DB is not updated
    try:
        graph.invoke(Command(resume=payload), config=config)
    except Exception as exc:
        logger.exception("resume failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"resume failed: {exc}") from exc

    # 3. Decision and audit recorded only for committed graph executions
    db = SessionLocal()
    try:
        record = db.get(Record, record_uuid)
        if record is not None:
            decision_mod.insert_decision(db, record, payload)
            write_audit(
                db,
                record,
                payload["action"],
                payload["user_id"],
                {
                    "decision_key": payload["decision_key"],
                    "reason": payload.get("reason"),
                    "instruction": payload.get("instruction"),
                    "edits": payload.get("edits"),
                },
            )
    finally:
        db.close()

    return {"status": "accepted", "action": payload["action"]}


@app.post("/records/{record_id}/investigator-answer")
def submit_investigator_answer(
    record_id: str, body: InvestigatorAnswerRequest
) -> dict[str, Any]:
    try:
        uuid.UUID(record_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid record_id") from exc

    if not body.answer or not body.answer.strip():
        raise HTTPException(status_code=400, detail="answer cannot be empty")

    graph = build_graph_persistent()
    config = {"configurable": {"thread_id": record_id}}

    snapshot = graph.get_state(config)
    if (
        not snapshot.interrupts
        or str(snapshot.values.get("record_id")) != record_id
    ):
        raise HTTPException(
            status_code=409, detail="record is not awaiting an investigator answer"
        )

    try:
        graph.invoke(Command(resume=body.answer.strip()), config=config)
    except Exception as exc:
        logger.exception("investigator answer resume failed: %s", exc)
        raise HTTPException(
            status_code=500, detail=f"resume failed: {exc}"
        ) from exc

    return {"status": "accepted", "record_id": record_id}
