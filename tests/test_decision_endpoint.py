"""Decision endpoint tests: approve, reject, idempotency, version, audit."""

from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

import app.agent.investigator as inv_mod
from app.db.models import AuditEvent, Decision, Document, Record
from app.db.session import SessionLocal
from app.graph.build import build_graph_persistent
from app.main import app
from app.schemas import Invoice


def _seed_invoice() -> Invoice:
    return Invoice(
        vendor="Acme",
        invoice_number="INV-DEC",
        invoice_date=date(2026, 1, 1),
        currency="USD",
        subtotal=Decimal("100.00"),
        tax=Decimal("0.00"),
        total=Decimal("100.00"),
    )


def _seed_record() -> uuid.UUID:
    db = SessionLocal()
    try:
        doc = Document(
            sha256_hash=uuid.uuid4().hex,
            filename=f"dec-{uuid.uuid4().hex[:8]}.txt",
            file_type="text",
            mime_type="text/plain",
            size_bytes=10,
            storage_path="dec-test.txt",
        )
        db.add(doc)
        db.flush()
        rec = Record(
            document_id=doc.id,
            status="needs_review",
            vendor="Acme",
            invoice_number="INV-DEC",
            flags=[],
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        _CREATED_RECORD_IDS.append(rec.id)
        return rec.id
    finally:
        db.close()


def _seed_paused_thread(record_id: uuid.UUID) -> None:
    """Drive the real (Postgres-backed) graph to the approval interrupt.

    Uses build_graph_persistent() so the seed lands on the same checkpointer
    the endpoint reads. MemorySaver would prove the endpoint resumes *a*
    graph, not *the* graph.
    """
    def mock_gemini(_messages):
        return json.dumps({"action": "done", "summary": "no tools needed"})

    original = inv_mod._default_gemini_call
    inv_mod._default_gemini_call = mock_gemini
    seed_text = "Acme Corporation Invoice INV-DEC Date 2026-01-01 Total 100.00 USD"
    try:
        graph = build_graph_persistent(node_registry={
            "extract": lambda s: {"inv": _seed_invoice(), "inv_source": "mock"},
            "second_read": lambda s: {"inv2": None, "quotes2": {}, "r2_model": "mock"},
            "compare": lambda s: {"r14_flags": []},
            "validate": lambda s: {"validation_flags": []},
            "route": lambda s: {"route": "needs_review"},
        })
        cfg = {"configurable": {"thread_id": str(record_id)}}
        graph.invoke(
            {
                "record_id": str(record_id),
                "text": seed_text,
                "img_bytes": None,
                "mime": "text/plain",
                "ocr_text": seed_text,
            },
            config=cfg,
        )
        snapshot = graph.get_state(cfg)
        assert snapshot.interrupts, "seed did not pause at approve"
    finally:
        inv_mod._default_gemini_call = original


@pytest.fixture(scope="module", autouse=True)
def db_reachable():
    try:
        db = SessionLocal()
        db.execute(select(1))
        db.close()
    except Exception as e:
        pytest.skip(f"DB not reachable: {e}")


_CREATED_RECORD_IDS: list[uuid.UUID] = []


@pytest.fixture(autouse=True)
def _cleanup_seeded_records():
    yield
    if not _CREATED_RECORD_IDS:
        return
    ids = list(_CREATED_RECORD_IDS)
    _CREATED_RECORD_IDS.clear()
    db = SessionLocal()
    try:
        doc_ids = list(
            db.scalars(select(Record.document_id).where(Record.id.in_(ids))).all()
        )
        db.execute(delete(AuditEvent).where(AuditEvent.record_id.in_(ids)))
        for rid in ids:
            rec = db.get(Record, rid)
            if rec is not None:
                db.delete(rec)
        db.flush()
        for did in doc_ids:
            doc = db.get(Document, did)
            if doc is not None:
                db.delete(doc)
        db.commit()
    finally:
        db.close()


@pytest.fixture
def client():
    return TestClient(app)


def test_approve_marks_record_approved(client):
    rid = _seed_record()
    _seed_paused_thread(rid)
    db = SessionLocal()
    try:
        rec = db.get(Record, rid)
        version = rec.version
    finally:
        db.close()

    r = client.post(f"/records/{rid}/decision", json={
        "action": "approve",
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r.status_code == 200, r.text

    db = SessionLocal()
    try:
        rec = db.get(Record, rid)
        assert rec.status == "approved"
        assert rec.version == version + 1
        dec = db.scalar(select(Decision).where(Decision.record_id == rid))
        assert dec is not None
        assert dec.action == "approve"
    finally:
        db.close()


def test_reject_requires_reason(client):
    rid = _seed_record()
    _seed_paused_thread(rid)
    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    r = client.post(f"/records/{rid}/decision", json={
        "action": "reject",
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r.status_code == 400

    r = client.post(f"/records/{rid}/decision", json={
        "action": "reject",
        "reason": "duplicate",
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r.status_code == 200, r.text
    db = SessionLocal()
    try:
        assert db.get(Record, rid).status == "rejected"
    finally:
        db.close()


def test_idempotent_duplicate_decision(client):
    rid = _seed_record()
    _seed_paused_thread(rid)
    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    key = uuid.uuid4().hex
    payload = {
        "action": "approve",
        "record_version": version,
        "decision_key": key,
    }
    r1 = client.post(f"/records/{rid}/decision", json=payload)
    assert r1.status_code == 200, r1.text

    r2 = client.post(f"/records/{rid}/decision", json=payload)
    assert r2.status_code == 200
    assert "duplicate" in r2.json()["detail"].lower()

    db = SessionLocal()
    try:
        rows = db.scalars(
            select(Decision).where(Decision.record_id == rid)
        ).all()
        assert len(rows) == 1
    finally:
        db.close()


def test_version_conflict_returns_409(client):
    rid = _seed_record()
    _seed_paused_thread(rid)
    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    r = client.post(f"/records/{rid}/decision", json={
        "action": "approve",
        "record_version": version + 99,
        "decision_key": uuid.uuid4().hex,
    })
    assert r.status_code == 409


def test_audit_trail_written(client):
    rid = _seed_record()
    _seed_paused_thread(rid)
    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    r = client.post(f"/records/{rid}/decision", json={
        "action": "approve",
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
        "user_id": "reviewer-1",
    })
    assert r.status_code == 200, r.text

    db = SessionLocal()
    try:
        audits = db.scalars(
            select(AuditEvent).where(AuditEvent.record_id == rid)
        ).all()
        assert len(audits) >= 1
        assert any(a.event_type.startswith("decision.") for a in audits)
        assert any(a.actor == "reviewer-1" for a in audits)
    finally:
        db.close()


def test_decision_without_paused_thread_returns_409(client):
    """No paused thread -> 409; no Decision written; version unchanged."""
    rid = _seed_record()
    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    r = client.post(f"/records/{rid}/decision", json={
        "action": "approve",
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r.status_code == 409, r.text
    assert "awaiting review" in r.json()["detail"].lower()

    db = SessionLocal()
    try:
        rec = db.get(Record, rid)
        assert rec.status == "needs_review"
        assert rec.version == version
        rows = db.scalars(
            select(Decision).where(Decision.record_id == rid)
        ).all()
        assert rows == []
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Gap 5: audit trail must carry edits, reason, instruction
# ---------------------------------------------------------------------------

def test_audit_trail_carries_full_payload(client):
    """Audit event payload must include reason, instruction, and edits fields."""
    rid = _seed_record()
    _seed_paused_thread(rid)
    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    r = client.post(f"/records/{rid}/decision", json={
        "action": "reject",
        "reason": "duplicate",
        "instruction": "check invoice date again",
        "edits": {"vendor": "NewVendor"},
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
        "user_id": "reviewer-99",
    })
    assert r.status_code == 200, r.text

    db = SessionLocal()
    try:
        audit = db.scalar(
            select(AuditEvent).where(AuditEvent.record_id == rid)
        )
        assert audit is not None
        p = audit.payload
        assert p.get("reason") == "duplicate"
        assert p.get("instruction") == "check invoice date again"
        assert p.get("edits") == {"vendor": "NewVendor"}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Gap 6: three Modify rounds then Approve — extract/second_read not re-called
# ---------------------------------------------------------------------------

def test_three_modify_rounds_then_approve_no_reextraction(client):
    """Three modify rounds then approve on one thread.

    extract and second_read must NOT be re-called between modify rounds —
    only validate_after_modify should run. We count calls via mock counters.
    """
    import threading

    rid = _seed_record()

    extract_calls = 0
    second_read_calls = 0
    lock = threading.Lock()

    def counting_extract(s):
        nonlocal extract_calls
        with lock:
            extract_calls += 1
        return {"inv": _seed_invoice(), "inv_source": "mock"}

    def counting_second_read(s):
        nonlocal second_read_calls
        with lock:
            second_read_calls += 1
        return {"inv2": None, "quotes2": {}, "r2_model": "mock"}

    import app.agent.investigator as inv_mod2
    original_gemini = inv_mod2._default_gemini_call
    inv_mod2._default_gemini_call = lambda m: json.dumps(
        {"action": "done", "summary": "no tools needed"}
    )
    try:
        graph = build_graph_persistent(node_registry={
            "extract": counting_extract,
            "second_read": counting_second_read,
            "compare": lambda s: {"r14_flags": []},
            "validate": lambda s: {"validation_flags": []},
            "route": lambda s: {"route": "needs_review"},
        })
        seed_text = "Acme Corporation Invoice INV-DEC Date 2026-01-01 Total 100.00 USD"
        cfg = {"configurable": {"thread_id": str(rid)}}
        graph.invoke(
            {
                "record_id": str(rid),
                "text": seed_text,
                "img_bytes": None,
                "mime": "text/plain",
                "ocr_text": seed_text,
            },
            config=cfg,
        )
        snapshot = graph.get_state(cfg)
        assert snapshot.interrupts, "graph did not pause at approve"
    finally:
        inv_mod2._default_gemini_call = original_gemini

    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    # Round 1: modify
    r1 = client.post(f"/records/{rid}/decision", json={
        "action": "modify",
        "edits": {"vendor": "EditedVendor1"},
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r1.status_code == 200, r1.text

    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    # Round 2: modify
    r2 = client.post(f"/records/{rid}/decision", json={
        "action": "modify",
        "edits": {"vendor": "EditedVendor2"},
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r2.status_code == 200, r2.text

    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    # Round 3: modify
    r3 = client.post(f"/records/{rid}/decision", json={
        "action": "modify",
        "edits": {"vendor": "EditedVendor3"},
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r3.status_code == 200, r3.text

    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    # Final: approve
    r4 = client.post(f"/records/{rid}/decision", json={
        "action": "approve",
        "reason": "Approved by test",
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r4.status_code == 200, r4.text

    db = SessionLocal()
    try:
        assert db.get(Record, rid).status == "approved"
    finally:
        db.close()

    # extract and second_read must have been called exactly once (at the start).
    assert extract_calls == 1, f"extract called {extract_calls}x (should be 1)"
    assert second_read_calls == 1, f"second_read called {second_read_calls}x (should be 1)"


# ---------------------------------------------------------------------------
# Gap 7: hard flag blocks Approve until fixed
# ---------------------------------------------------------------------------

def test_hard_flag_blocks_approve(client):
    """A document with an active hard flag must bounce back to the approve node
    rather than committing. The record status must NOT become 'approved'."""
    from app.schemas import Flag, FlagSeverity

    rid = _seed_record()

    # Seed the graph with a hard flag still active.
    hard_flag = Flag(
        rule_id="R1",
        field="vendor",
        severity=FlagSeverity.hard,
        message="vendor missing — test sentinel",
    )

    import app.agent.investigator as inv_mod3
    original_gemini = inv_mod3._default_gemini_call
    inv_mod3._default_gemini_call = lambda m: json.dumps(
        {"action": "done", "summary": "no tools needed"}
    )
    try:
        graph = build_graph_persistent(node_registry={
            "extract": lambda s: {"inv": None, "inv_source": "mock"},
            "second_read": lambda s: {"inv2": None, "quotes2": {}, "r2_model": "mock"},
            "compare": lambda s: {"r14_flags": []},
            "validate": lambda s: {"validation_flags": [hard_flag]},
            "route": lambda s: {"route": "needs_review"},
        })
        seed_text = "Acme Corporation Invoice INV-DEC Date 2026-01-01 Total 100.00 USD"
        cfg = {"configurable": {"thread_id": str(rid)}}
        graph.invoke(
            {
                "record_id": str(rid),
                "text": seed_text,
                "img_bytes": None,
                "mime": "text/plain",
                "ocr_text": seed_text,
            },
            config=cfg,
        )
        snapshot = graph.get_state(cfg)
        assert snapshot.interrupts, "graph did not pause at approve"
    finally:
        inv_mod3._default_gemini_call = original_gemini

    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    # Try to approve while the hard flag is still present.
    r = client.post(f"/records/{rid}/decision", json={
        "action": "approve",
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    # The endpoint returns 200 (graph resumes successfully) but the graph must
    # have bounced back to the approve interrupt — NOT committed.
    assert r.status_code == 200, r.text

    db = SessionLocal()
    try:
        rec = db.get(Record, rid)
        # Must NOT be approved while a hard flag is active.
        assert rec.status != "approved", (
            f"record was approved despite hard flag; status={rec.status}"
        )
    finally:
        db.close()

    # The definitive proof: the graph must be interrupted again (waiting for
    # the reviewer to fix the flag before approving).
    paused_graph = build_graph_persistent(node_registry={
        "extract": lambda s: {"inv": None, "inv_source": "mock"},
        "second_read": lambda s: {"inv2": None, "quotes2": {}, "r2_model": "mock"},
        "compare": lambda s: {"r14_flags": []},
        "validate": lambda s: {"validation_flags": [hard_flag]},
        "route": lambda s: {"route": "needs_review"},
    })
    paused_snapshot = paused_graph.get_state({"configurable": {"thread_id": str(rid)}})
    assert paused_snapshot.interrupts, (
        "graph is NOT interrupted after blocked approve — "
        "hard flag did not stop commit as required by §8A"
    )


# ---------------------------------------------------------------------------
# Gap 8: restart mid-Modify preserves state (PostgresSaver)
# ---------------------------------------------------------------------------

def test_restart_mid_modify_preserves_state(client):
    """Simulate a process restart in the middle of a modify round.

    Strategy: seed the paused thread, do one modify (which re-pauses at
    approve), then build a *new* graph instance (simulating a fresh process)
    using the same PostgresSaver and resume — state must be intact.
    """
    rid = _seed_record()
    _seed_paused_thread(rid)

    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    # Round 1: modify — graph re-pauses at approve.
    r = client.post(f"/records/{rid}/decision", json={
        "action": "modify",
        "edits": {"vendor": "RestartTest"},
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r.status_code == 200, r.text

    # "Restart": build a fresh graph instance (new object, same checkpointer DB).
    fresh_graph = build_graph_persistent(node_registry={
        "extract": lambda s: {"inv": _seed_invoice(), "inv_source": "mock"},
        "second_read": lambda s: {"inv2": None, "quotes2": {}, "r2_model": "mock"},
        "compare": lambda s: {"r14_flags": []},
        "validate": lambda s: {"validation_flags": []},
        "route": lambda s: {"route": "needs_review"},
    })
    cfg = {"configurable": {"thread_id": str(rid)}}
    snapshot = fresh_graph.get_state(cfg)

    # State must be intact: thread still paused, decision_rounds preserved.
    assert snapshot.interrupts, "state lost after simulated restart"
    assert snapshot.values.get("decision_rounds", 0) >= 1, (
        "decision_rounds not preserved after restart"
    )

    # Approve on the fresh graph instance to verify full resume works.
    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    r2 = client.post(f"/records/{rid}/decision", json={
        "action": "approve",
        "reason": "Approved by test",
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    })
    assert r2.status_code == 200, r2.text

    db = SessionLocal()
    try:
        assert db.get(Record, rid).status == "approved"
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Gap 9: two reviewers → one 200 success + one 409 version conflict
# ---------------------------------------------------------------------------

def test_two_reviewers_one_409(client):
    """Two concurrent reviewers submit against the same record version.

    One must succeed (200) and the other must receive a 409 version conflict.
    """
    rid = _seed_record()
    _seed_paused_thread(rid)

    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    # Both submit with the SAME record_version — only the first should win.
    payload_a = {
        "action": "approve",
        "record_version": version,
        "decision_key": uuid.uuid4().hex,
    }
    payload_b = {
        "action": "approve",
        "record_version": version,       # <-- same version as A
        "decision_key": uuid.uuid4().hex,
    }

    r_a = client.post(f"/records/{rid}/decision", json=payload_a)
    # After A succeeds, the record version has been bumped; B must 409.
    r_b = client.post(f"/records/{rid}/decision", json=payload_b)

    statuses = {r_a.status_code, r_b.status_code}
    assert 200 in statuses, f"Neither reviewer got 200: {r_a.status_code}, {r_b.status_code}"
    assert 409 in statuses, f"No 409 raised: {r_a.status_code}, {r_b.status_code}"

# ---------------------------------------------------------------------------
# V2 / P7B-3: Modify edit introducing a hard flag re-blocks Approve
# ---------------------------------------------------------------------------

def test_modify_edit_introducing_hard_flag_reblocks_approve(client):
    """Proves that a Modify round introducing a hard flag updates validation_flags
    and blocks a subsequent Approve until corrected (README §8A, P7B-3)."""
    rid = _seed_record()
    _seed_paused_thread(rid)

    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    # 1. Modify with an edit that introduces a hard flag: R1 missing invoice_number
    r_mod = client.post(
        f"/records/{rid}/decision",
        json={
            "action": "modify",
            "edits": {"invoice_number": ""},
            "record_version": version,
            "decision_key": uuid.uuid4().hex,
        },
    )
    assert r_mod.status_code == 200, r_mod.text

    db = SessionLocal()
    try:
        rec = db.get(Record, rid)
        version = rec.version
    finally:
        db.close()

    # 2. Attempt to Approve — validate_after_approve re-checks and blocks it
    r_app = client.post(
        f"/records/{rid}/decision",
        json={
            "action": "approve",
            "reason": "Trying to approve invalid invoice",
            "record_version": version,
            "decision_key": uuid.uuid4().hex,
        },
    )
    assert r_app.status_code == 200, r_app.text

    db = SessionLocal()
    try:
        rec = db.get(Record, rid)
        assert rec.status != "approved", "Record approved despite R1 hard flag!"
        version = rec.version
    finally:
        db.close()

    # Thread must still be interrupted at approve
    graph = build_graph_persistent()
    snapshot = graph.get_state({"configurable": {"thread_id": str(rid)}})
    assert snapshot.interrupts, "Graph did not pause back at approve after hard flag"

    # 3. Now Approve with edits fixing the invoice_number -> should succeed and commit
    fixed_invoice_number = f"INV-VALID-FIXED-{uuid.uuid4().hex[:8]}"
    r_fix = client.post(
        f"/records/{rid}/decision",
        json={
            "action": "approve",
            "reason": "Fixed invoice number in review",
            "edits": {"invoice_number": fixed_invoice_number},
            "record_version": version,
            "decision_key": uuid.uuid4().hex,
        },
    )
    assert r_fix.status_code == 200, r_fix.text

    db = SessionLocal()
    try:
        rec = db.get(Record, rid)
        assert rec.status == "approved", "Record failed to approve after fixing hard flag"
        assert rec.invoice_number == fixed_invoice_number
    finally:
        db.close()

# ---------------------------------------------------------------------------
# V3 / P7B-2 + P7B-7: graph.invoke runs BEFORE insert_decision / audit
# ---------------------------------------------------------------------------

def test_decision_and_audit_not_written_if_graph_invoke_fails(client, monkeypatch):
    """If graph.invoke raises, the DB must NOT record a decision or bump the
    version, proving audit reflects committed decisions only (P7B-2 + P7B-7)."""
    rid = _seed_record()
    _seed_paused_thread(rid)

    db = SessionLocal()
    try:
        version = db.get(Record, rid).version
    finally:
        db.close()

    # Force graph.invoke to raise an unexpected runtime error
    from langgraph.graph.state import CompiledStateGraph
    def broken_invoke(self, *args, **kwargs):
        raise RuntimeError("Simulated crash during graph resume")

    monkeypatch.setattr(CompiledStateGraph, "invoke", broken_invoke)

    decision_key = uuid.uuid4().hex
    r = client.post(
        f"/records/{rid}/decision",
        json={
            "action": "approve",
            "record_version": version,
            "decision_key": decision_key,
        },
    )
    assert r.status_code == 500
    assert "resume failed" in r.json()["detail"].lower()

    # Database must remain clean: no Decision, version unchanged, no audit for this decision
    db = SessionLocal()
    try:
        rec = db.get(Record, rid)
        assert rec.version == version, "Version was bumped despite graph failure!"
        dec = db.scalar(select(Decision).where(Decision.decision_key == decision_key))
        assert dec is None, "Decision was written to DB despite graph failure!"
        audit = db.scalar(
            select(AuditEvent).where(
                AuditEvent.record_id == rid,
                AuditEvent.payload["decision_key"].as_string() == decision_key,
            )
        )
        assert audit is None, "Audit was written despite graph failure!"
    finally:
        db.close()


def test_date_r11_r14_hard_flags_require_reason_and_write_rule_override_audit(client):
    """R11 and R14 on invoice_date are blocked without reason, allowed with reason,
    and write rule_override audit rows."""
    from app.schemas import Flag, FlagSeverity

    rid = _seed_record()
    date_flags = [
        Flag(
            rule_id="R11",
            field="invoice_date",
            severity=FlagSeverity.hard,
            message="Ambiguous date(s) in document: 09/03/2026",
        ),
        Flag(
            rule_id="R14",
            field="invoice_date",
            severity=FlagSeverity.hard,
            message="Readers disagree on invoice_date: '2026-03-09' vs 'None'",
        ),
    ]

    original_gemini = inv_mod._default_gemini_call
    inv_mod._default_gemini_call = lambda m: json.dumps(
        {"action": "done", "summary": "date needs human confirmation"}
    )
    try:
        graph = build_graph_persistent(node_registry={
            "extract": lambda s: {"inv": _seed_invoice(), "inv_source": "mock"},
            "second_read": lambda s: {"inv2": None, "quotes2": {}, "r2_model": "mock"},
            "compare": lambda s: {"r14_flags": []},
            "validate": lambda s: {"validation_flags": date_flags},
            "route": lambda s: {"route": "needs_review"},
        })
        seed_text = "Calanque Hardware SARL Invoice AC-87051 Date 09/03/2026 Total 100.00 EUR"
        cfg = {"configurable": {"thread_id": str(rid)}}
        graph.invoke(
            {
                "record_id": str(rid),
                "text": seed_text,
                "img_bytes": None,
                "mime": "text/plain",
                "ocr_text": seed_text,
            },
            config=cfg,
        )
    finally:
        inv_mod._default_gemini_call = original_gemini

    with SessionLocal() as db:
        version = db.get(Record, rid).version

    # Without reason -> still blocked at approve
    r_no_reason = client.post(
        f"/records/{rid}/decision",
        json={
            "action": "approve",
            "record_version": version,
            "decision_key": uuid.uuid4().hex,
        },
    )
    assert r_no_reason.status_code == 200, r_no_reason.text
    with SessionLocal() as db:
        rec = db.get(Record, rid)
        assert rec.status != "approved"
        version = rec.version

    # With reason -> approved and rule_override audit rows written
    r_with_reason = client.post(
        f"/records/{rid}/decision",
        json={
            "action": "approve",
            "reason": "Confirmed French dd/mm/yyyy date is 2026-03-09",
            "record_version": version,
            "decision_key": uuid.uuid4().hex,
            "user_id": "reviewer-date@example.com",
        },
    )
    assert r_with_reason.status_code == 200, r_with_reason.text
    with SessionLocal() as db:
        assert db.get(Record, rid).status == "approved"
        overrides = db.scalars(
            select(AuditEvent).where(
                AuditEvent.record_id == rid,
                AuditEvent.event_type == "rule_override",
            )
        ).all()
        assert {(o.payload.get("rule_id"), o.payload.get("field")) for o in overrides} == {
            ("R11", "invoice_date"),
            ("R14", "invoice_date"),
        }
        assert all(
            o.payload.get("reason") == "Confirmed French dd/mm/yyyy date is 2026-03-09"
            and o.payload.get("actor") == "reviewer-date@example.com"
            for o in overrides
        )


def test_non_date_r14_hard_flag_remains_blocked_even_with_reason(client):
    """R14 on non-date fields (e.g. total) must stay blocked even with a reason."""
    from app.schemas import Flag, FlagSeverity

    rid = _seed_record()
    total_flag = Flag(
        rule_id="R14",
        field="total",
        severity=FlagSeverity.hard,
        message="Readers disagree on total: '100.00' vs '120.00'",
    )

    original_gemini = inv_mod._default_gemini_call
    inv_mod._default_gemini_call = lambda m: json.dumps(
        {"action": "done", "summary": "total mismatch"}
    )
    try:
        graph = build_graph_persistent(node_registry={
            "extract": lambda s: {"inv": _seed_invoice(), "inv_source": "mock"},
            "second_read": lambda s: {"inv2": None, "quotes2": {}, "r2_model": "mock"},
            "compare": lambda s: {"r14_flags": []},
            "validate": lambda s: {"validation_flags": [total_flag]},
            "route": lambda s: {"route": "needs_review"},
        })
        seed_text = "Acme Invoice INV-DEC Date 2026-01-01 Total 100.00 USD"
        graph.invoke(
            {
                "record_id": str(rid),
                "text": seed_text,
                "img_bytes": None,
                "mime": "text/plain",
                "ocr_text": seed_text,
            },
            config={"configurable": {"thread_id": str(rid)}},
        )
    finally:
        inv_mod._default_gemini_call = original_gemini

    with SessionLocal() as db:
        version = db.get(Record, rid).version

    r = client.post(
        f"/records/{rid}/decision",
        json={
            "action": "approve",
            "reason": "Trying to bypass total mismatch",
            "record_version": version,
            "decision_key": uuid.uuid4().hex,
        },
    )
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert db.get(Record, rid).status != "approved"


def test_modify_instruction_default_note_skips_investigator(client):
    """Modify with instruction text and default/note mode skips AI Investigator."""
    rid = _seed_record()
    _seed_paused_thread(rid)
    with SessionLocal() as db:
        version = db.get(Record, rid).version

    investigator_calls = 0
    original_gemini = inv_mod._default_gemini_call

    def counting_gemini(_messages):
        nonlocal investigator_calls
        investigator_calls += 1
        return json.dumps({"action": "done", "summary": "should not run"})

    inv_mod._default_gemini_call = counting_gemini
    try:
        r = client.post(
            f"/records/{rid}/decision",
            json={
                "action": "modify",
                "edits": {"vendor": "Acme Updated"},
                "instruction": "yes, looks fine",
                "record_version": version,
                "decision_key": uuid.uuid4().hex,
            },
        )
        assert r.status_code == 200, r.text
        assert investigator_calls == 0, "Investigator should NOT run for note mode"
    finally:
        inv_mod._default_gemini_call = original_gemini

    with SessionLocal() as db:
        dec = db.scalar(select(Decision).where(Decision.record_id == rid))
        assert dec is not None
        assert dec.instruction == "yes, looks fine"


def test_modify_instruction_mode_research_runs_investigator(client):
    """Modify with instruction_mode='research' and instruction runs Investigator."""
    rid = _seed_record()
    _seed_paused_thread(rid)
    with SessionLocal() as db:
        version = db.get(Record, rid).version

    investigator_calls = 0
    original_gemini = inv_mod._default_gemini_call

    def counting_gemini(_messages):
        nonlocal investigator_calls
        investigator_calls += 1
        return json.dumps({"action": "done", "summary": "re-checked page 2"})

    inv_mod._default_gemini_call = counting_gemini
    try:
        r = client.post(
            f"/records/{rid}/decision",
            json={
                "action": "modify",
                "instruction": "Check the invoice date on page 2",
                "instruction_mode": "research",
                "record_version": version,
                "decision_key": uuid.uuid4().hex,
            },
        )
        assert r.status_code == 200, r.text
        assert investigator_calls == 1, "Investigator should run once for research mode"
    finally:
        inv_mod._default_gemini_call = original_gemini


def test_modify_invalid_instruction_mode_returns_400(client):
    rid = _seed_record()
    _seed_paused_thread(rid)
    with SessionLocal() as db:
        version = db.get(Record, rid).version

    r = client.post(
        f"/records/{rid}/decision",
        json={
            "action": "modify",
            "instruction": "check",
            "instruction_mode": "invalid_mode",
            "record_version": version,
            "decision_key": uuid.uuid4().hex,
        },
    )
    assert r.status_code == 400
