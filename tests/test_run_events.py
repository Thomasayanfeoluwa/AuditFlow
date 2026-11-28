"""Every node must write one run_events row.

Uses stub extract and second_read (no AI calls). Real compare, validate,
route are pure code, safe to use. Pre-seeds one Document + Record row so the
FK constraint on run_events.record_id is satisfied.
"""

from __future__ import annotations

import uuid

import pytest
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import select

from app.db.models import Document, Record, RunEvent
from app.db.session import SessionLocal
from app.graph.build import build_graph, node_compare, node_route, node_validate


def _seed_document_and_record() -> uuid.UUID:
    """Insert one Document + one Record. Return the record id."""
    db = SessionLocal()
    try:
        doc = Document(
            sha256_hash=uuid.uuid4().hex,
            filename="p74.txt",
            file_type="text",
            mime_type="text/plain",
            size_bytes=10,
            storage_path="p74-test.txt",
        )
        db.add(doc)
        db.flush()
        rec = Record(document_id=doc.id, status="pending", flags=[])
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec.id
    finally:
        db.close()


def _mocks():
    def mock_extract(state):
        return {"inv": None, "inv_source": "mock"}

    def mock_second_read(state):
        return {"inv2": None, "quotes2": {}, "r2_model": "mock:model"}

    return {
        "extract": mock_extract,
        "second_read": mock_second_read,
        "compare": node_compare,
        "validate": node_validate,
        "route": node_route,
    }


@pytest.fixture
def record_id():
    try:
        db = SessionLocal()
        db.execute(select(1))
        db.close()
    except Exception as e:
        pytest.skip(f"DB not reachable: {e}")
    return _seed_document_and_record()


def test_run_events_written_for_every_node(record_id):
    graph = build_graph(
        checkpointer=MemorySaver(),
        node_registry=_mocks(),
        write_events=True,
    )
    config = {"configurable": {"thread_id": str(record_id)}}
    graph.invoke(
        {
            "record_id": str(record_id),
            "text": "",
            "img_bytes": None,
            "mime": "",
            "ocr_text": "",
        },
        config=config,
    )

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(RunEvent).where(RunEvent.record_id == record_id)
        ).all()
        assert len(rows) == 5, f"expected 5 rows, got {len(rows)}: {[(r.step, r.status) for r in rows]}"
        assert {r.step for r in rows} == {
            "extract", "second_read", "compare", "validate", "route"
        }
        assert all(r.status == "finished" for r in rows), [(r.step, r.status) for r in rows]
        assert all(r.finished_at is not None for r in rows)
        assert all(r.started_at is not None for r in rows)
        # The second_read step carries the model_id from its result
        sr = next(r for r in rows if r.step == "second_read")
        assert sr.model_id == "mock:model"
    finally:
        db.close()


def test_run_events_not_written_when_flag_off(record_id):
    """write_events=False must not write anything — keeps P7.1 tests DB-free."""
    graph = build_graph(
        checkpointer=MemorySaver(),
        node_registry=_mocks(),
        write_events=False,
    )
    config = {"configurable": {"thread_id": str(record_id)}}
    graph.invoke(
        {
            "record_id": str(record_id),
            "text": "",
            "img_bytes": None,
            "mime": "",
            "ocr_text": "",
        },
        config=config,
    )

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(RunEvent).where(RunEvent.record_id == record_id)
        ).all()
        assert len(rows) == 0
    finally:
        db.close()
