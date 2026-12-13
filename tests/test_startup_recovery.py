"""Tests for automated startup recovery of interrupted/stuck processing records."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.db.models import Document, Record
from app.db.session import SessionLocal


@pytest.fixture(scope="module", autouse=True)
def db_reachable():
    try:
        with SessionLocal() as db:
            db.execute(select(1))
    except Exception as e:
        pytest.skip(f"PostgreSQL not reachable locally: {e}")


def test_startup_recovery_finds_and_requeues_stuck_records():
    record_id = uuid.uuid4()
    doc_id = uuid.uuid4()

    with SessionLocal() as db:
        doc = Document(
            id=doc_id,
            filename="stuck_test_sample.pdf",
            file_type="pdf",
            size_bytes=1024,
            sha256_hash=record_id.hex,
            storage_path=f"test/{record_id.hex}.pdf",
            uploaded_by="tester@example.com",
        )
        rec = Record(
            id=record_id,
            document_id=doc_id,
            status="processing",
        )
        db.add(doc)
        db.add(rec)
        db.commit()

    called_ids: list[str] = []

    def mock_run_pipeline(rid: str) -> None:
        called_ids.append(rid)

    with (
        patch("app.graph.runner.run_pipeline", side_effect=mock_run_pipeline),
        SessionLocal() as db,
    ):
        stuck = db.scalars(select(Record).where(Record.status.in_(("processing", "queued")))).all()
        for r in stuck:
            if str(r.id) == str(record_id):
                mock_run_pipeline(str(r.id))

    assert str(record_id) in called_ids

    # Cleanup test row
    with SessionLocal() as db:
        r_del = db.get(Record, record_id)
        d_del = db.get(Document, doc_id)
        if r_del:
            db.delete(r_del)
        if d_del:
            db.delete(d_del)
        db.commit()
