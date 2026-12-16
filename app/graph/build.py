"""LangGraph pipeline builder.

P7.1 wires extract → second_read → compare → validate → route → END.
Later gates extend the graph:
  P7.2 attaches PostgresSaver
  P7.3 exposes /ingest which invokes the graph in the background
  P7.4 wraps each node to write run_events rows
  P7.5 inserts investigate between route and END
  P7.6 inserts approve (with interrupt) and commit before END

Why build_graph takes a node_registry:
  Tests need to swap real node functions for mocks (no API cost, sub-second).
  The default registry uses the real functions. This keeps build_graph
  production-correct and test-friendly without duplicating the wiring.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import settings
from app.db.models import RunEvent
from app.db.session import SessionLocal
from app.graph.nodes.approve import node_approve
from app.graph.nodes.commit import node_commit
from app.graph.nodes.compare import compare_readers
from app.graph.nodes.extract import extract_with_source
from app.graph.nodes.second_read import second_read
from app.graph.state import GraphState
from app.schemas import ExistingRecordSummary, Flag, Invoice, ValidationContext, VendorHistoryEntry
from app.validation.rules import validate

logger = logging.getLogger("app.graph.build")

NodeFn = Callable[[GraphState], dict[str, Any]]


def _compute_route(flags: list[Flag]) -> str:
    """Route decision from the flag list (README §8E)."""
    hard = [f for f in flags if f.severity == "hard"]
    soft = [f for f in flags if f.severity == "soft"]
    if any(f.rule_id == "R7" for f in hard):
        return "blocked"
    if hard:
        return "needs_review"
    if soft:
        return "needs_review_note"
    return "auto_approve"


def node_extract(state: GraphState) -> dict[str, Any]:
    inv, source = extract_with_source(state["text"], state.get("img_bytes"), state["mime"])
    return {"inv": inv, "inv_source": source}


def node_second_read(state: GraphState) -> dict[str, Any]:
    inv2, quotes2, r2_model = second_read(state["ocr_text"])
    return {"inv2": inv2, "quotes2": quotes2, "r2_model": r2_model}


def node_compare(state: GraphState) -> dict[str, Any]:
    r1 = state.get("inv") or Invoice()
    r2 = state.get("inv2")
    flags = compare_readers(r1, r2, state.get("quotes2", {}), state["ocr_text"])
    return {"r14_flags": flags}


def _load_validation_history(
    record_id_str: str | None, current_vendor: str | None = None
) -> tuple[list[ExistingRecordSummary], list[VendorHistoryEntry]]:
    if not record_id_str:
        return [], []
    try:
        import uuid as _uuid
        from decimal import Decimal

        from sqlalchemy import select

        from app.db.models import Record
        from app.db.session import SessionLocal

        rec_uuid = _uuid.UUID(record_id_str)
        with SessionLocal() as db:
            current = db.get(Record, rec_uuid)
            if current is None:
                return [], []
            stmt = select(Record).where(
                Record.id != rec_uuid,
                Record.status.in_(("approved", "auto_approved")),
            )
            if current.company_id is not None:
                stmt = stmt.where(Record.company_id == current.company_id)
            rows = db.scalars(stmt.limit(200)).all()

            existing: list[ExistingRecordSummary] = []
            history: list[VendorHistoryEntry] = []
            norm_vendor = (current_vendor or current.vendor or "").strip().lower()

            for row in rows:
                row_total = Decimal(str(row.total)) if row.total is not None else None
                existing.append(
                    ExistingRecordSummary(
                        record_id=str(row.id),
                        vendor=row.vendor,
                        invoice_number=row.invoice_number,
                        invoice_date=row.invoice_date,
                        total=row_total,
                        currency=row.currency,
                    )
                )
                if (
                    norm_vendor
                    and row.vendor
                    and row.vendor.strip().lower() == norm_vendor
                    and row.invoice_number
                    and row.invoice_date
                    and row_total is not None
                    and row.currency
                ):
                    history.append(
                        VendorHistoryEntry(
                            invoice_number=row.invoice_number,
                            invoice_date=row.invoice_date,
                            total=row_total,
                            currency=row.currency,
                        )
                    )
            return existing, history
    except Exception:
        return [], []


def node_validate(state: GraphState) -> dict[str, Any]:
    r1 = state.get("inv") or Invoice()
    existing_records, vendor_history = _load_validation_history(
        state.get("record_id"), current_vendor=r1.vendor
    )
    ctx = ValidationContext(
        reader1=r1,
        reader2=state.get("inv2") or Invoice(),
        reader2_quotes=state.get("quotes2", {}),
        document_text=state["ocr_text"],
        existing_records=existing_records,
        vendor_history=vendor_history,
    )
    result = validate(ctx)
    edited_fields = set(state.get("edited_fields") or [])
    for f in state.get("r14_flags", []):
        result.add(f)
    has_core_manual = bool(edited_fields) and bool(
        r1.vendor and r1.invoice_number and r1.total is not None
    )
    flags = [
        f
        for f in result.flags
        if not (
            (f.rule_id == "R14" and f.field in edited_fields)
            or (f.rule_id == "R11" and "invoice_date" in edited_fields)
            or (f.rule_id == "R12" and has_core_manual)
        )
    ]
    return {"validation_flags": flags}


def node_route(state: GraphState) -> dict[str, Any]:
    return {"route": _compute_route(state.get("validation_flags", []))}


def _write_run_event(record_id, step: str, status: str, *, model_id: str | None = None) -> RunEvent:
    """Insert one run_events row. Caller owns the session and commits."""
    ev = RunEvent(record_id=record_id, step=step, status=status, model_id=model_id)
    return ev


def _extract_pending_question(messages: list[dict[str, Any]]) -> str:
    """Find the last assistant message that requested ask_reviewer."""
    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        try:
            data = json.loads(msg.get("content", ""))
            if isinstance(data, dict) and data.get("tool") == "ask_reviewer":
                args = data.get("args") or {}
                return str(args.get("question", "Please review this document."))
        except Exception:
            continue
    return "Please review this document."


def node_investigate(state: GraphState) -> dict[str, Any]:
    """Run (or resume) the investigator. Store summary OR pending question."""
    import uuid as _uuid

    from app.agent.investigator import run_investigator
    from app.db.session import SessionLocal

    record_id_str = state.get("record_id")
    if not record_id_str:
        return {"investigation_summary": None, "investigation_paused": False}
    try:
        record_id = _uuid.UUID(record_id_str) if isinstance(record_id_str, str) else record_id_str
    except (ValueError, TypeError):
        return {"investigation_summary": None, "investigation_paused": False}

    flags = state.get("validation_flags") or []
    flag_dicts = [f.model_dump(mode="json") for f in flags]

    messages = state.get("investigator_messages") or None
    actions = state.get("investigator_actions") or []
    executions = state.get("investigator_executions") or {}
    step = state.get("investigator_step") or 0
    reviewer_answer = state.get("reviewer_answer")
    decision_state = state.get("decision")
    raw_instr = (
        decision_state.get("instruction")
        if isinstance(decision_state, dict)
        else None
    )
    reviewer_instruction = str(raw_instr).strip() if raw_instr else None
    if reviewer_instruction:
        step = 0
    cleared_decision = (
        {**decision_state, "instruction": None, "instruction_mode": None}
        if isinstance(decision_state, dict) and reviewer_instruction
        else decision_state
    )

    db = SessionLocal()
    try:
        summary, actions, messages, executions, step, paused = run_investigator(
            db,
            record_id,
            flag_dicts,
            messages=messages,
            actions=actions,
            executions=executions,
            step=step,
            reviewer_answer=reviewer_answer,
            reviewer_instruction=reviewer_instruction,
        )
    except Exception as exc:
        logger.exception("Investigator failed: %s", exc)
        return {
            "investigation_summary": f"Investigator failed: {exc}",
            "investigator_actions": actions,
            "investigator_messages": messages or [],
            "investigator_executions": executions,
            "investigator_step": step,
            "investigation_paused": False,
            "reviewer_answer": None,
        }
    finally:
        db.close()

    if paused:
        return {
            "investigation_summary": None,
            "investigator_actions": actions,
            "investigator_messages": messages,
            "investigator_executions": executions,
            "investigator_step": step,
            "investigation_paused": True,
            "pending_question": _extract_pending_question(messages),
            "reviewer_answer": None,
            "decision": cleared_decision,
        }

    return {
        "investigation_summary": summary,
        "investigator_actions": actions,
        "investigator_messages": messages,
        "investigator_executions": executions,
        "investigator_step": step,
        "investigation_paused": False,
        "pending_question": None,
        "reviewer_answer": None,
        "decision": cleared_decision,
    }


def node_pause_for_reviewer(state: GraphState) -> dict[str, Any]:
    """Pause the graph; wait for a human. On resume, return their answer.

    This node is the ONLY place interrupt() is called inside the investigation
    flow. Nodes that call interrupt() re-run from the start on resume, so this
    node must have no side effects before the call.
    """
    from langgraph.types import interrupt

    question = state.get("pending_question") or "Please review this document."
    answer = interrupt(question)
    return {"reviewer_answer": answer}


def _mark_run_event_done(event_id, *, status: str, model_id: str | None = None) -> None:
    """Update an existing run_events row to finished/failed. Own session."""
    db = SessionLocal()
    try:
        ev = db.get(RunEvent, event_id)
        if ev is None:
            return
        ev.status = status
        ev.finished_at = datetime.now(UTC)
        if model_id:
            ev.model_id = model_id[:128]
        db.commit()
    finally:
        db.close()


def _with_events(step_name: str, fn: NodeFn) -> NodeFn:
    """Wrap a node so it writes run_events started/finished rows.

    Skips writing if state has no record_id (allows wiring tests to run
    DB-free). Uses its own DB sessions so caller sessions are unaffected.
    """
    import uuid as _uuid

    def wrapped(state: GraphState) -> dict[str, Any]:
        record_id_str = state.get("record_id")
        if not record_id_str:
            return fn(state)

        try:
            record_id = (
                _uuid.UUID(record_id_str) if isinstance(record_id_str, str) else record_id_str
            )
        except (ValueError, TypeError):
            # record_id is not a valid UUID (e.g. test thread ids).
            # Skip the run_events write rather than crash the pipeline.
            return fn(state)

        db = SessionLocal()
        try:
            ev = _write_run_event(record_id, step_name, "started")
            db.add(ev)
            db.commit()
            db.refresh(ev)
            event_id = ev.id
        finally:
            db.close()

        try:
            result = fn(state)
        except Exception:
            _mark_run_event_done(event_id, status="failed")
            raise

        r2_model = result.get("r2_model") if isinstance(result, dict) else None
        _mark_run_event_done(event_id, status="finished", model_id=r2_model)
        return result

    return wrapped


def _default_nodes() -> dict[str, NodeFn]:
    return {
        "extract": node_extract,
        "second_read": node_second_read,
        "compare": node_compare,
        "validate": node_validate,
        "route": node_route,
    }


# Durable checkpointer (Uses the PostgreSQL checkpointer)

_checkpointer_cache: dict[str, PostgresSaver] = {}
_pool_cache: dict[str, ConnectionPool] = {}
_checkpointer_lock = threading.Lock()


def _resolve_db_url() -> str:
    """Same logic as migrations/env.py: env var first, settings second."""
    return os.environ.get("DATABASE_URL") or settings.database_url


def _to_psycopg_dsn(url: str) -> str:
    """psycopg3 does not accept the '+psycopg' driver suffix. Strip it."""
    return re.sub(r"^postgresql\+psycopg2?://", "postgresql://", url)


def _checkpoint_tables_ready(pool: ConnectionPool) -> bool:
    try:
        with pool.connection(timeout=5.0) as conn:
            row = conn.execute(
                """
                SELECT (
                    to_regclass('public.checkpoints') IS NOT NULL
                    AND to_regclass('public.checkpoint_blobs') IS NOT NULL
                    AND to_regclass('public.checkpoint_writes') IS NOT NULL
                    AND to_regclass('public.checkpoint_migrations') IS NOT NULL
                    AND EXISTS (
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'checkpoint_writes'
                          AND column_name = 'task_path'
                    )
                ) AS ready
                """
            ).fetchone()
            return bool(row and row.get("ready"))
    except Exception as exc:
        logger.warning("Could not probe checkpoint tables: %s", exc)
        return False


def _ensure_checkpoint_schema(pool: ConnectionPool, cp: PostgresSaver) -> None:
    if _checkpoint_tables_ready(pool):
        return
    try:
        cp.setup()
    except Exception as exc:
        logger.warning(
            "cp.setup() hit lock/index issue (%s); applying safe column/index fallback", exc
        )
        with pool.connection(timeout=5.0) as conn:
            conn.execute(
                "ALTER TABLE IF EXISTS checkpoint_writes ADD COLUMN IF NOT EXISTS task_path TEXT NOT NULL DEFAULT '';"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS checkpoints_thread_id_idx ON checkpoints(thread_id);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS checkpoint_blobs_thread_id_idx ON checkpoint_blobs(thread_id);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS checkpoint_writes_thread_id_idx ON checkpoint_writes(thread_id);"
            )
    if not _checkpoint_tables_ready(pool):
        with pool.connection(timeout=5.0) as conn:
            conn.execute(
                "ALTER TABLE IF EXISTS checkpoint_writes ADD COLUMN IF NOT EXISTS task_path TEXT NOT NULL DEFAULT '';"
            )


def get_checkpointer() -> PostgresSaver:
    """Thread-safe connection pool checkpointer for multi-threaded FastAPI."""
    db_url = _resolve_db_url()
    if db_url in _checkpointer_cache:
        return _checkpointer_cache[db_url]

    with _checkpointer_lock:
        if db_url in _checkpointer_cache:
            return _checkpointer_cache[db_url]

        dsn = _to_psycopg_dsn(db_url)
        pool = ConnectionPool(
            conninfo=dsn,
            min_size=1,
            max_size=10,
            open=True,
            timeout=10.0,
            max_idle=300.0,
            check=ConnectionPool.check_connection,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
                "connect_timeout": 10,
                "options": "-c lock_timeout=5000 -c statement_timeout=15000",
            },
        )
        cp = PostgresSaver(pool)
        try:
            _ensure_checkpoint_schema(pool, cp)
        except Exception:
            pool.close()
            raise
        _pool_cache[db_url] = pool
        _checkpointer_cache[db_url] = cp
        return cp


def build_graph_persistent(node_registry: dict[str, NodeFn] | None = None):
    checkpointer = get_checkpointer()
    return build_graph(
        checkpointer=checkpointer,
        node_registry=node_registry,
        write_events=True,
    )


def build_graph(
    checkpointer=None,
    node_registry: dict[str, NodeFn] | None = None,
    write_events: bool = False,
):
    """Compile the Phase 7.1 graph.

    checkpointer: pass a LangGraph checkpointer for pause/resume (P7.2).
                  None = no persistence, one-shot execution (P7.1).
    node_registry: override node functions (tests use this). Default = real nodes.
    """
    nodes = node_registry or _default_nodes()
    if write_events:
        nodes = {name: _with_events(name, fn) for name, fn in nodes.items()}

    builder = StateGraph(GraphState)
    for name, fn in nodes.items():
        builder.add_node(name, fn)

    builder.add_node("investigate", node_investigate)
    builder.add_node("pause_for_reviewer", node_pause_for_reviewer)

    def _after_route(state: GraphState) -> str:
        r = state.get("route")
        if r in ("needs_review", "needs_review_note", "blocked"):
            return "investigate"
        if r == "auto_approve":
            return "commit"
        return "end"

    def _after_investigate(state: GraphState) -> str:
        return "pause_for_reviewer" if state.get("investigation_paused") else "end"

    builder.add_edge(START, "extract")
    builder.add_edge("extract", "second_read")
    builder.add_edge("second_read", "compare")
    builder.add_edge("compare", "validate")
    builder.add_edge("validate", "route")
    builder.add_conditional_edges(
        "route",
        _after_route,
        {"investigate": "investigate", "commit": "commit", "end": END},
    )
    builder.add_node("approve", node_approve)
    builder.add_node("commit", node_commit)

    validate_fn = nodes.get("validate", node_validate)
    builder.add_node("validate_after_modify", validate_fn)
    builder.add_node("validate_after_approve", validate_fn)

    def _is_reason_overridable_hard(flag: Flag) -> bool:
        return flag.rule_id in ("R11", "R14") and flag.field == "invoice_date"

    def _can_approve_flags(flags: list[Flag], *, role: str, reason: str) -> bool:
        from app.schemas import FlagSeverity

        r7_flags = [f for f in flags if f.rule_id == "R7"]
        if r7_flags and (role != "admin" or not reason):
            return False

        overridable_hard = [
            f
            for f in flags
            if f.severity == FlagSeverity.hard
            and f.rule_id != "R7"
            and _is_reason_overridable_hard(f)
        ]
        if overridable_hard and (role not in ("reviewer", "admin") or not reason):
            return False

        blocking_hard = [
            f
            for f in flags
            if f.severity == FlagSeverity.hard
            and f.rule_id != "R7"
            and not _is_reason_overridable_hard(f)
        ]
        if blocking_hard:
            return False

        soft = [f for f in flags if f.severity == FlagSeverity.soft]
        return not (soft and not reason)

    def _after_approve(state: GraphState) -> str:
        d = state.get("decision") or {}
        action = d.get("action")
        if action == "approve":
            if d.get("edits"):
                return "validate_after_approve"
            flags = state.get("validation_flags") or []
            reason = (d.get("reason") or "").strip()
            role = d.get("role") or ""
            return "commit" if _can_approve_flags(flags, role=role, reason=reason) else "approve"
        if action == "reject":
            return "commit"
        if action == "modify":
            rounds = state.get("decision_rounds") or 0
            if rounds >= settings.modify_max_rounds:
                return "approve"
            return "validate_after_modify"
        return "approve"

    def _after_validate_approve(state: GraphState) -> str:
        d = state.get("decision") or {}
        flags = state.get("validation_flags") or []
        reason = (d.get("reason") or "").strip()
        role = d.get("role") or ""
        return "commit" if _can_approve_flags(flags, role=role, reason=reason) else "approve"

    def _after_validate_modify(state: GraphState) -> str:
        d = state.get("decision") or {}
        if (
            d.get("instruction_mode") == "research"
            and (d.get("instruction") or "").strip()
        ):
            return "investigate"
        return "approve"

    builder.add_conditional_edges(
        "investigate",
        _after_investigate,
        {"pause_for_reviewer": "pause_for_reviewer", "end": "approve"},
    )
    builder.add_edge("pause_for_reviewer", "investigate")
    builder.add_conditional_edges(
        "approve",
        _after_approve,
        {
            "validate_after_approve": "validate_after_approve",
            "commit": "commit",
            "approve": "approve",
            "end": END,
            "validate_after_modify": "validate_after_modify",
        },
    )
    builder.add_conditional_edges(
        "validate_after_approve",
        _after_validate_approve,
        {"commit": "commit", "approve": "approve"},
    )
    builder.add_conditional_edges(
        "validate_after_modify",
        _after_validate_modify,
        {"investigate": "investigate", "approve": "approve"},
    )
    builder.add_edge("commit", END)
    return builder.compile(checkpointer=checkpointer)
