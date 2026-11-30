"""Test the investigator loop with a mocked LLM. No API cost, sub-second."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import select

from app.agent.investigator import run_investigator
from app.agent.limits import MAX_TOOL_CALLS
from app.db.models import AgentStep, Document, Record
from app.db.session import SessionLocal


def _seed_record() -> tuple[uuid.UUID, uuid.UUID]:
    db = SessionLocal()
    try:
        doc = Document(
            sha256_hash=uuid.uuid4().hex,
            filename=f"inv-{uuid.uuid4().hex[:8]}.txt",
            file_type="text",
            mime_type="text/plain",
            size_bytes=10,
            storage_path="inv-test.txt",
        )
        db.add(doc)
        db.flush()
        rec = Record(
            document_id=doc.id,
            status="needs_review",
            vendor="Acme",
            invoice_number="INV-1",
            flags=[],
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec.id, doc.id
    finally:
        db.close()


def _seed_another_with_same_vendor(vendor: str = "Acme") -> None:
    db = SessionLocal()
    try:
        doc = Document(
            sha256_hash=uuid.uuid4().hex,
            filename=f"seed-{uuid.uuid4().hex[:8]}.txt",
            file_type="text",
            mime_type="text/plain",
            size_bytes=10,
            storage_path="seed.txt",
        )
        db.add(doc)
        db.flush()
        rec = Record(
            document_id=doc.id,
            status="auto_approved",
            vendor=vendor,
            invoice_number=f"PAST-{uuid.uuid4().hex[:6]}",
            flags=[],
        )
        db.add(rec)
        db.commit()
    finally:
        db.close()


@pytest.fixture(scope="module", autouse=True)
def db_reachable():
    try:
        db = SessionLocal()
        db.execute(select(1))
        db.close()
    except Exception as e:
        pytest.skip(f"DB not reachable: {e}")


def test_investigator_calls_tool_then_done():
    record_id, _ = _seed_record()
    _seed_another_with_same_vendor("Acme")

    replies = iter([
        json.dumps({
            "action": "call_tool",
            "tool": "get_vendor_history",
            "args": {"vendor": "Acme"},
        }),
        json.dumps({"action": "done", "summary": "Acme looks normal."}),
    ])

    def mock_llm(_messages):
        return next(replies)

    db = SessionLocal()
    try:
        summary, actions, _msgs, _execs, _step, _paused = run_investigator(
            db, record_id,
            flags=[{"rule_id": "R14", "field": "total", "message": "readers disagree"}],
            llm_call=mock_llm,
        )
    finally:
        db.close()

    assert _paused is False
    assert summary == "Acme looks normal."
    assert len(actions) == 1
    assert actions[0]["tool"] == "get_vendor_history"
    assert actions[0]["status"] == "ok"

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AgentStep).where(AgentStep.record_id == record_id)
        ).all()
        assert len(rows) == 1
        assert rows[0].tool_name == "get_vendor_history"
    finally:
        db.close()


def test_investigator_handles_stub_tools():
    record_id, _ = _seed_record()

    replies = iter([
        json.dumps({"action": "call_tool", "tool": "search_document", "args": {"query": "total"}}),
        json.dumps({"action": "call_tool", "tool": "check_xero_for_bill", "args": {"invoice_number": "INV-1"}}),
        json.dumps({"action": "done", "summary": "Vector and Xero not available; flag stays."}),
    ])

    def mock_llm(_messages):
        return next(replies)

    db = SessionLocal()
    try:
        summary, actions, _msgs, _execs, _step, _paused = run_investigator(
            db, record_id, flags=[{"rule_id": "R14", "field": "total", "message": "x"}],
            llm_call=mock_llm,
        )
    finally:
        db.close()

    assert _paused is False
    assert "not available" in summary
    assert len(actions) == 2
    assert actions[0]["status"] == "not_available"
    assert actions[1]["status"] == "not_available"

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AgentStep).where(AgentStep.record_id == record_id)
        ).all()
        assert len(rows) == 2
        names = {r.tool_name for r in rows}
        assert names == {"search_document", "check_xero_for_bill"}
    finally:
        db.close()


def test_investigator_stops_at_tool_call_limit():
    """Hit MAX_TOOL_CALLS by using a different signature each call."""
    record_id, _ = _seed_record()
    _seed_another_with_same_vendor("Acme")

    counter = iter(range(100))

    def mock_llm(_messages):
        n = next(counter)
        return json.dumps({
            "action": "call_tool",
            "tool": "get_vendor_history",
            "args": {"vendor": f"Vendor{n}"},
        })

    db = SessionLocal()
    try:
        summary, actions, _msgs, _execs, _step, _paused = run_investigator(
            db, record_id, flags=[{"rule_id": "R14", "field": "total", "message": "x"}],
            llm_call=mock_llm,
        )
    finally:
        db.close()

    assert _paused is False
    assert "limit" in summary.lower()
    assert len(actions) == MAX_TOOL_CALLS

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AgentStep).where(AgentStep.record_id == record_id)
        ).all()
        assert len(rows) == MAX_TOOL_CALLS
    finally:
        db.close()


def test_investigator_stops_after_two_executions_of_same_signature():
    """Livelock guard: same failing tool+args requested repeatedly must
    execute at most twice, then return done on the third request."""
    record_id, _ = _seed_record()

    def mock_llm(_messages):
        # Always the same failing call (missing 'vendor' arg → tool returns error)
        return json.dumps({
            "action": "call_tool",
            "tool": "get_vendor_history",
            "args": {},
        })

    db = SessionLocal()
    try:
        summary, actions, _msgs, _execs, _step, _paused = run_investigator(
            db, record_id,
            flags=[{"rule_id": "R14", "field": "total", "message": "x"}],
            llm_call=mock_llm,
        )
    finally:
        db.close()

    assert _paused is False
    assert len(actions) == 2, f"expected 2 executions, got {len(actions)}: {actions}"
    assert all(a["status"] == "error" for a in actions)

    low = summary.lower()
    assert ("twice" in low) or ("repeatedly" in low) or ("already executed" in low), (
        f"summary should explain the refusal, got: {summary}"
    )

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AgentStep).where(AgentStep.record_id == record_id)
        ).all()
        assert len(rows) == 2, f"expected 2 agent_steps, got {len(rows)}"
    finally:
        db.close()

def test_forced_tool_failure_recovers_gracefully(monkeypatch):
    """Master prompt Phase 7: A forced tool failure sends the document
    to a human with the original flags."""
    from app.agent.investigator import TOOL_REGISTRY

    record_id, _ = _seed_record()

    # Force a tool to raise an unexpected RuntimeError
    def exploding_tool(db, rec_id, **kwargs):
        raise RuntimeError("Simulated external service timeout / tool failure")

    monkeypatch.setitem(TOOL_REGISTRY, "get_vendor_history", exploding_tool)

    replies = iter([
        json.dumps({
            "action": "call_tool",
            "tool": "get_vendor_history",
            "args": {"vendor": "Acme"},
        }),
        json.dumps({"action": "done", "summary": "Tool failed; continuing to human review."}),
    ])

    def mock_llm(_messages):
        return next(replies)

    original_flags = [{"rule_id": "R14", "field": "total", "message": "readers disagree"}]

    db = SessionLocal()
    try:
        summary, actions, _msgs, _execs, _step, _paused = run_investigator(
            db, record_id, flags=original_flags, llm_call=mock_llm,
        )
    finally:
        db.close()

    assert _paused is False
    assert len(actions) == 1
    assert actions[0]["status"] == "error"

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AgentStep).where(AgentStep.record_id == record_id)
        ).all()
        assert len(rows) == 1
        assert json.loads(rows[0].result_summary).get("status") == "error"
    finally:
        db.close()
