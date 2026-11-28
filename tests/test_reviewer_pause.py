"""Pause/resume tests for the ask_reviewer flow.

All tests mock the LLM (_default_gemini_call) so no API is called.
"""

from __future__ import annotations

import json
import uuid

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from sqlalchemy import select

import app.agent.investigator as inv_mod
from app.db.models import AgentStep, Document, Record
from app.db.session import SessionLocal
from app.graph.build import build_graph


def _seed_record() -> uuid.UUID:
    db = SessionLocal()
    try:
        doc = Document(
            sha256_hash=uuid.uuid4().hex,
            filename=f"pause-{uuid.uuid4().hex[:8]}.txt",
            file_type="text",
            mime_type="text/plain",
            size_bytes=10,
            storage_path="pause-test.txt",
        )
        db.add(doc)
        db.flush()
        rec = Record(
            document_id=doc.id,
            status="needs_review",
            vendor="Acme",
            invoice_number="INV-PAUSE",
            flags=[],
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec.id
    finally:
        db.close()


def _mocks():
    """Only mock the five pipeline stages BEFORE investigate.

    investigate and pause_for_reviewer are added by build_graph itself.
    The investigator's LLM call is mocked separately via _default_gemini_call.
    """
    return {
        "extract": lambda s: {"inv": None, "inv_source": "mock"},
        "second_read": lambda s: {"inv2": None, "quotes2": {}, "r2_model": "mock"},
        "compare": lambda s: {"r14_flags": []},
        "validate": lambda s: {"validation_flags": []},
        "route": lambda s: {"route": "needs_review"},
    }


@pytest.fixture(scope="module", autouse=True)
def db_reachable():
    try:
        db = SessionLocal()
        db.execute(select(1))
        db.close()
    except Exception as e:
        pytest.skip(f"DB not reachable: {e}")


def _input(record_id: str) -> dict:
    return {
        "record_id": record_id,
        "text": "",
        "img_bytes": None,
        "mime": "",
        "ocr_text": "",
    }


def test_graph_pauses_at_ask_reviewer(monkeypatch):
    record_id = _seed_record()

    replies = iter(
        [
            json.dumps(
                {
                    "action": "call_tool",
                    "tool": "ask_reviewer",
                    "args": {"question": "Is the date 3 April or 4 March?"},
                }
            ),
            json.dumps({"action": "done", "summary": "Should not reach here on first pass."}),
        ]
    )

    def mock_gemini(_messages):
        return next(replies)

    monkeypatch.setattr(inv_mod, "_default_gemini_call", mock_gemini)

    graph = build_graph(checkpointer=MemorySaver(), node_registry=_mocks())
    cfg = {"configurable": {"thread_id": str(record_id)}}

    graph.invoke(_input(str(record_id)), config=cfg)

    state = graph.get_state(cfg)
    assert state.values.get("investigation_paused") is True
    assert state.values.get("pending_question") == "Is the date 3 April or 4 March?"

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AgentStep).where(AgentStep.record_id == record_id)
        ).all()
        assert len(rows) == 1
        assert rows[0].tool_name == "ask_reviewer"
        assert json.loads(rows[0].result_summary).get("status") == "pause_needed"
    finally:
        db.close()


def test_resume_completes_with_answer(monkeypatch):
    record_id = _seed_record()

    replies = iter(
        [
            json.dumps(
                {
                    "action": "call_tool",
                    "tool": "ask_reviewer",
                    "args": {"question": "Is the date 3 April or 4 March?"},
                }
            ),
            json.dumps(
                {
                    "action": "done",
                    "summary": "Confirmed: date is 2026-04-03 (reviewer answer).",
                }
            ),
        ]
    )

    def mock_gemini(_messages):
        return next(replies)

    monkeypatch.setattr(inv_mod, "_default_gemini_call", mock_gemini)

    graph = build_graph(checkpointer=MemorySaver(), node_registry=_mocks())
    cfg = {"configurable": {"thread_id": str(record_id)}}

    graph.invoke(_input(str(record_id)), config=cfg)
    assert graph.get_state(cfg).values.get("investigation_paused") is True

    graph.invoke(Command(resume="2026-04-03"), config=cfg)

    state = graph.get_state(cfg)
    assert state.values.get("investigation_paused") is False
    summary = state.values.get("investigation_summary") or ""
    assert "2026-04-03" in summary

    # The paused tool call (ask_reviewer) was executed exactly once.
    # The resumed "done" is not a tool execution, so agent_steps stays at 1.
    db = SessionLocal()
    try:
        rows = db.scalars(
            select(AgentStep).where(AgentStep.record_id == record_id)
        ).all()
        assert len(rows) == 1
    finally:
        db.close()


def test_pause_survives_new_graph_instance(monkeypatch):
    """A new graph instance reading the same checkpointer resumes correctly.

    This is the mechanism LangGraph uses to survive a process restart:
    state lives in the checkpointer, not the graph object.
    """
    record_id = _seed_record()

    replies = iter(
        [
            json.dumps(
                {
                    "action": "call_tool",
                    "tool": "ask_reviewer",
                    "args": {"question": "Which vendor is correct?"},
                }
            ),
            json.dumps({"action": "done", "summary": "Resolved via human answer."}),
        ]
    )

    def mock_gemini(_messages):
        return next(replies)

    monkeypatch.setattr(inv_mod, "_default_gemini_call", mock_gemini)

    shared_cp = MemorySaver()

    g1 = build_graph(checkpointer=shared_cp, node_registry=_mocks())
    cfg = {"configurable": {"thread_id": str(record_id)}}
    g1.invoke(_input(str(record_id)), config=cfg)
    assert g1.get_state(cfg).values.get("investigation_paused") is True

    # Simulate a fresh process by building a new graph against the same checkpointer.
    g2 = build_graph(checkpointer=shared_cp, node_registry=_mocks())
    g2.invoke(Command(resume="London Bookshop Ltd"), config=cfg)

    state = g2.get_state(cfg)
    assert state.values.get("investigation_paused") is False
    assert "Resolved" in (state.values.get("investigation_summary") or "")
