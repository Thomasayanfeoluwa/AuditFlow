"""Phase 2 Done-when: insert and read one row from each of the 15 tables.

Uses one transaction, rolls back at the end — no data persists.
"""

import os
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import (
    AgentStep,
    AuditEvent,
    Batch,
    ChatMessage,
    ChatThread,
    Chunk,
    ConnectorLog,
    Decision,
    Document,
    Export,
    LineItem,
    PendingAction,
    Record,
    Review,
    RunEvent,
)

DATABASE_URL = os.environ.get("DATABASE_URL") or settings.database_url


@pytest.fixture(scope="module")
def engine():
    eng = create_engine(DATABASE_URL, future=True)
    # CI (GitHub Actions) has no Postgres. Skip cleanly instead of failing.
    try:
        with eng.connect():
            pass
    except Exception as exc:
        pytest.skip(f"database not reachable: {exc}", allow_module_level=True)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine):
    with engine.connect() as conn:
        trans = conn.begin()
        s = Session(bind=conn)
        try:
            yield s
        finally:
            s.close()
            trans.rollback()


def test_insert_and_read_one_row_per_table(session: Session) -> None:
    now = datetime.now(UTC)
    today = date.today()

    # 1. batches
    batch = Batch(uploaded_by="tester", file_count=1, status="pending")
    session.add(batch)
    session.flush()

    # 2. documents
    doc = Document(
        sha256_hash="a" * 64,
        filename="invoice.pdf",
        file_type="pdf",
        size_bytes=1234,
        storage_path="/tmp/invoice.pdf",
        uploaded_by="tester",
        batch_id=batch.id,
    )
    session.add(doc)
    session.flush()

    # 3. records
    record = Record(
        document_id=doc.id,
        vendor="Test Vendor",
        invoice_number="INV-1",
        invoice_date=today,
        currency="NGN",
        subtotal=Decimal("1000.00"),
        tax=Decimal("75.00"),
        total=Decimal("1075.00"),
        status="pending",
        flags=[],
    )
    session.add(record)
    session.flush()

    # 4. line_items
    li = LineItem(
        record_id=record.id,
        position=0,
        description="Consulting",
        quantity=Decimal("2"),
        unit_price=Decimal("500.00"),
        amount=Decimal("1000.00"),
    )
    session.add(li)

    # 5. reviews
    review = Review(
        record_id=record.id,
        fields={"vendor": {"value": "Test Vendor", "quote": "Test Vendor"}},
        model_id="test-model",
        prompt_version="v1",
    )
    session.add(review)

    # 6. decisions
    decision = Decision(
        record_id=record.id,
        decision_key=str(uuid.uuid4()),
        action="approve",
        user_id="tester",
        user_role="admin",
        record_version=1,
    )
    session.add(decision)

    # 7. audit_events
    audit = AuditEvent(
        record_id=record.id,
        event_type="test_event",
        actor="tester",
        payload={"k": "v"},
    )
    session.add(audit)

    # 8. connector_log
    clog = ConnectorLog(
        record_id=record.id,
        connector_name="slack",
        status="success",
        attempt=1,
    )
    session.add(clog)

    # 9. chunks
    chunk = Chunk(
        record_id=record.id,
        document_id=doc.id,
        chunk_text="Test chunk",
        page_number=1,
        position=0,
        embedding=[0.0] * 1536,
        embedding_model="test-embed",
    )
    session.add(chunk)

    # 10. agent_steps
    step = AgentStep(
        record_id=record.id,
        step_number=1,
        tool_name="get_vendor_history",
        arguments={"vendor": "Test Vendor"},
        result_summary="ok",
    )
    session.add(step)

    # 11. chat_threads
    thread = ChatThread(user_id="tester", title="test")
    session.add(thread)
    session.flush()

    # 12. chat_messages
    msg = ChatMessage(thread_id=thread.id, role="user", content="hello")
    session.add(msg)

    # 13. pending_actions
    pa = PendingAction(
        thread_id=thread.id,
        user_id="tester",
        action_type="approve_record",
        arguments={"record_id": str(record.id)},
        status="pending",
        expires_at=now + timedelta(minutes=5),
    )
    session.add(pa)

    # 14. exports
    export = Export(user_id="tester", export_type="excel", status="pending")
    session.add(export)

    # 15. run_events
    run_ev = RunEvent(
        record_id=record.id,
        step="extract",
        status="started",
        model_id="test-model",
    )
    session.add(run_ev)

    session.flush()

    # Read back and assert
    assert session.get(Batch, batch.id).uploaded_by == "tester"
    assert session.get(Document, doc.id).filename == "invoice.pdf"
    got_rec = session.get(Record, record.id)
    assert got_rec is not None and got_rec.total == Decimal("1075.00")
    assert session.get(LineItem, li.id).description == "Consulting"
    assert session.get(Review, review.id).model_id == "test-model"
    assert session.get(Decision, decision.id).action == "approve"
    assert session.get(AuditEvent, audit.id).event_type == "test_event"
    assert session.get(ConnectorLog, clog.id).connector_name == "slack"
    assert session.get(Chunk, chunk.id).chunk_text == "Test chunk"
    assert session.get(AgentStep, step.id).tool_name == "get_vendor_history"
    assert session.get(ChatThread, thread.id).user_id == "tester"
    assert session.get(ChatMessage, msg.id).content == "hello"
    assert session.get(PendingAction, pa.id).action_type == "approve_record"
    assert session.get(Export, export.id).export_type == "excel"
    assert session.get(RunEvent, run_ev.id).step == "extract"
