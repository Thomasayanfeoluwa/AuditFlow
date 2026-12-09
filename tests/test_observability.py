"""Automated tests for Phase 12 observability, tracing, JSON logging, and /metrics."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.config import settings
from app.db.models import (
    AgentStep,
    ChatMessage,
    ChatThread,
    ConnectorLog,
    Decision,
    Document,
    Export,
    Record,
    RunEvent,
)
from app.db.session import SessionLocal
from app.main import app
from app.observability import tracing
from app.observability.logging import JsonLogFormatter, bind_log_context
from app.observability.metrics import compute_system_metrics


def _signup_staff(client: TestClient) -> tuple[dict, dict, dict, uuid.UUID]:
    tag = uuid.uuid4().hex[:6]
    adm = client.post(
        "/signup",
        json={
            "company_name": f"ObsCo-{tag}",
            "name": "Admin",
            "email": f"adm-{tag}@demo.test",
            "password": "Password123!",
        },
    ).json()
    a_hdr = {"Authorization": f"Bearer {adm['access_token']}"}
    comp_id = uuid.UUID(adm["user"]["company_id"])

    for role in ("reviewer", "uploader"):
        client.post(
            "/users",
            headers=a_hdr,
            json={
                "name": role.title(),
                "email": f"{role}-{tag}@demo.test",
                "password": "Password123!",
                "role": role,
            },
        )

    rev = client.post(
        "/signin",
        json={"email": f"reviewer-{tag}@demo.test", "password": "Password123!"},
    ).json()
    upl = client.post(
        "/signin",
        json={"email": f"uploader-{tag}@demo.test", "password": "Password123!"},
    ).json()
    return (
        a_hdr,
        {"Authorization": f"Bearer {rev['access_token']}"},
        {"Authorization": f"Bearer {upl['access_token']}"},
        comp_id,
    )


class _FakeLangfuseClient:
    def __init__(self) -> None:
        self.scores: list[dict] = []
        self.observations: list[dict] = []
        self.flushed = 0

    def create_score(self, **kwargs) -> None:
        self.scores.append(kwargs)

    def start_as_current_observation(self, **kwargs):
        self.observations.append(kwargs)
        obs = SimpleNamespace(update=lambda **kw: None)

        class _Ctx:
            def __enter__(self):
                return obs

            def __exit__(self, *args):
                return False

        return _Ctx()

    def flush(self) -> None:
        self.flushed += 1


def test_mask_sensitive_data_redacts_secrets_emails_and_binary() -> None:
    payload = {
        "api_key": "sk-super-secret",
        "webhook_url": "https://hooks.slack.com/services/T00/B00/XYZ",
        "password_hash": "hash123",
        "img_bytes": b"\x89PNG\r\n",
        "raw_blob": b"binary",
        "auth_header": "Bearer my-secret-jwt-token",
        "uploader": "alice@acme.test",
        "vendor": "Kora Digital",
        "total": Decimal("1075.50"),
    }
    masked = tracing.mask_sensitive_data(data=payload)
    assert masked["api_key"] == "[REDACTED]"
    assert masked["webhook_url"] == "[REDACTED]"
    assert masked["password_hash"] == "[REDACTED]"
    assert masked["img_bytes"] == "[REDACTED]"
    assert masked["raw_blob"] == "<binary:6 bytes>"
    assert masked["auth_header"] == "Bearer [REDACTED]"
    assert masked["uploader"] == "a***@acme.test"
    assert masked["vendor"] == "Kora Digital"
    assert masked["total"] == 1075.5


def test_get_langgraph_callback_unconfigured_vs_configured(monkeypatch) -> None:
    tracing.reset_langfuse_client()
    monkeypatch.setattr(settings, "langfuse_public_key", "")
    monkeypatch.setattr(settings, "langfuse_secret_key", "")
    cb, tid = tracing.get_langgraph_callback(record_id="rec-1")
    assert cb is None
    assert tid is None

    fake = _FakeLangfuseClient()
    monkeypatch.setattr(tracing, "get_langfuse_client", lambda: fake)
    monkeypatch.setattr(settings, "langfuse_public_key", "pk-lf-test")
    monkeypatch.setattr(settings, "langfuse_secret_key", "sk-lf-test")

    captured: dict = {}

    class _FakeCallbackHandler:
        def __init__(self, *, public_key=None, trace_context=None) -> None:
            captured["public_key"] = public_key
            captured["trace_context"] = trace_context

    monkeypatch.setattr(tracing, "CallbackHandler", _FakeCallbackHandler)
    cb2, tid2 = tracing.get_langgraph_callback(record_id="abc-123")
    assert cb2 is not None
    assert tid2 == tracing.trace_id_for_record("abc-123")
    assert len(tid2) == 32
    assert captured["public_key"] == "pk-lf-test"
    assert captured["trace_context"] == {"trace_id": tid2}


def test_score_human_decision_and_exam_run(monkeypatch) -> None:
    fake = _FakeLangfuseClient()
    monkeypatch.setattr(tracing, "get_langfuse_client", lambda: fake)

    ok = tracing.score_human_decision(
        record_id="rec-42",
        action="approve",
        edits={"total": 1075.0, "vendor": "Kora Ltd"},
        reason="Fixed total and vendor",
        actor="rev@demo.test",
    )
    assert ok is True
    assert fake.flushed == 1
    names = {s["name"]: s["value"] for s in fake.scores}
    assert names["human_decision_clean"] == 0.0
    assert names["human_correction_count"] == 2.0
    assert names["field_corrected_total"] == 1.0
    assert names["field_corrected_vendor"] == 1.0
    assert all(
        s["trace_id"] == tracing.trace_id_for_record("rec-42") for s in fake.scores
    )

    fake.scores.clear()
    ok_exam = tracing.score_exam_run(
        run_id="run_r1_r2_all_test",
        mode="r1_r2",
        split="all",
        summary={
            "silent_error_rate": "0.0% (0/30)",
            "safety_catch_rate": "100.0% (4/4)",
            "routing_accuracy": "100.0% (30/30)",
            "all_fields": "86.7% (26/30)",
            "false_alarm_rate": "0.0% (0/15)",
        },
        field_accuracies={"vendor": 1.0, "total": 0.9667},
    )
    assert ok_exam is True
    exam_scores = {s["name"]: s["value"] for s in fake.scores}
    assert exam_scores["exam_silent_error_rate"] == 0.0
    assert exam_scores["exam_safety_catch_rate"] == 1.0
    assert exam_scores["exam_routing_accuracy"] == 1.0
    assert exam_scores["exam_field_vendor"] == 1.0

def test_score_chat_feedback_up_and_down(monkeypatch) -> None:
    fake = _FakeLangfuseClient()
    monkeypatch.setattr(tracing, "get_langfuse_client", lambda: fake)

    assert tracing.score_chat_feedback(
        thread_id="thread-1", message_id="msg-1", vote="up"
    )
    assert tracing.score_chat_feedback(
        thread_id="thread-1", message_id="msg-2", vote="down"
    )
    assert len(fake.scores) == 2
    assert fake.scores[0]["name"] == "chat_user_feedback"
    assert fake.scores[0]["value"] == 1.0
    assert fake.scores[0]["metadata"]["thread_id"] == "thread-1"
    assert fake.scores[0]["trace_id"] == tracing.trace_id_for_chat("thread-1")
    assert fake.scores[1]["value"] == 0.0

def test_structured_json_logging_and_request_id() -> None:
    rec = logging.LogRecord(
        "app.test", logging.INFO, "test_observability.py", 1, "pipeline.step", (), None
    )
    rec.event = "step.done"
    rec.secret_token = "must-hide"
    with bind_log_context(request_id="req-99", record_id="rec-99", user_id="u@test"):
        formatted = JsonLogFormatter().format(rec)

    parsed = json.loads(formatted)
    assert parsed["level"] == "INFO"
    assert parsed["event"] == "step.done"
    assert parsed["request_id"] == "req-99"
    assert parsed["record_id"] == "rec-99"
    assert parsed["user_id"] == "u@test"
    assert parsed["secret_token"] == "[REDACTED]"

    with TestClient(app) as client:
        res = client.get("/health", headers={"X-Request-ID": "trace-req-1"})
        assert res.status_code == 200
        assert res.headers.get("X-Request-ID") == "trace-req-1"


def test_metrics_endpoint_rbac_and_computation(tmp_path: Path) -> None:
    with TestClient(app) as client:
        a_hdr, r_hdr, u_hdr, comp_id = _signup_staff(client)

        # Uploader blocked
        assert client.get("/metrics", headers=u_hdr).status_code == 403

        # Seed realistic records, decisions, run_events, agent_steps, connectors, chat, exports
        now = datetime.now(UTC)
        with SessionLocal() as db:
            d1 = Document(
                company_id=comp_id,
                sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                filename="auto.pdf",
                file_type="pdf",
                size_bytes=1200,
                storage_path="local/auto.pdf",
                uploaded_by="adm@demo.test",
            )
            d2 = Document(
                company_id=comp_id,
                sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                filename="flagged.pdf",
                file_type="pdf",
                size_bytes=1400,
                storage_path="local/flagged.pdf",
                uploaded_by="adm@demo.test",
            )
            db.add_all([d1, d2])
            db.flush()

            r1 = Record(
                document_id=d1.id,
                company_id=comp_id,
                vendor="Acme",
                invoice_number="INV-1",
                currency="USD",
                total=Decimal("100.00"),
                status="auto_approved",
                flags=[],
                created_at=now - timedelta(seconds=60),
                updated_at=now - timedelta(seconds=50),
            )
            r2 = Record(
                document_id=d2.id,
                company_id=comp_id,
                vendor="Beta",
                invoice_number="INV-2",
                currency="USD",
                total=Decimal("200.00"),
                status="approved",
                flags=[{"rule_id": "R14", "field": "total", "severity": "hard"}],
                created_at=now - timedelta(seconds=120),
                updated_at=now - timedelta(seconds=20),
            )
            db.add_all([r1, r2])
            db.flush()

            db.add_all([
                RunEvent(
                    record_id=r1.id,
                    step="extract",
                    status="finished",
                    started_at=now - timedelta(seconds=59),
                    finished_at=now - timedelta(seconds=58),
                    detail={"cost_usd": 0.0005},
                ),
                RunEvent(
                    record_id=r2.id,
                    step="extract",
                    status="finished",
                    started_at=now - timedelta(seconds=118),
                    finished_at=now - timedelta(seconds=115),
                    detail={"cost_usd": 0.0005},
                ),
                Decision(
                    record_id=r2.id,
                    decision_key=f"k1-{uuid.uuid4().hex[:6]}",
                    action="modify",
                    edits=None,
                    instruction="check total",
                    user_id="rev@demo.test",
                    user_role="reviewer",
                    record_version=1,
                    created_at=now - timedelta(seconds=60),
                ),
                Decision(
                    record_id=r2.id,
                    decision_key=f"k2-{uuid.uuid4().hex[:6]}",
                    action="approve",
                    edits={"total": 205.0},
                    user_id="rev@demo.test",
                    user_role="reviewer",
                    record_version=2,
                    created_at=now - timedelta(seconds=20),
                ),
                AgentStep(
                    record_id=r2.id,
                    step_number=1,
                    tool_name="get_vendor_history",
                    arguments={"vendor": "Beta"},
                    result_summary="ok",
                    duration_ms=250,
                    cost_usd=Decimal("0.001000"),
                ),
                ConnectorLog(
                    record_id=r1.id,
                    connector_name="slack",
                    status="success",
                ),
                ConnectorLog(
                    record_id=r2.id,
                    connector_name="xero",
                    status="failed",
                    error_message="429",
                ),
            ])

            th = ChatThread(company_id=comp_id, user_id="u1", title="Test")
            db.add(th)
            db.flush()
            db.add(
                ChatMessage(
                    thread_id=th.id,
                    role="assistant",
                    content="Done",
                    feedback="up",
                )
            )
            db.add(
                Export(
                    user_id=f"adm-{comp_id}",
                    export_type="excel",
                    status="completed",
                )
            )
            db.commit()

            # Write a synthetic exam result file and test compute_system_metrics directly
            eval_file = tmp_path / "run_r1_r2_all_20261209_000000.json"
            eval_file.write_text(
                json.dumps(
                    {
                        "generated_at": "2026-12-09T00:00:00",
                        "mode": "r1_r2",
                        "split": "all",
                        "summary": {
                            "silent_error_rate": "0.0% (0/2)",
                            "safety_catch_rate": "100.0% (1/1)",
                            "routing_accuracy": "100.0% (2/2)",
                            "all_fields": "100.0% (2/2)",
                            "false_alarm_rate": "0.0% (0/1)",
                        },
                        "documents": [
                            {"field_results": {"vendor": True, "total": True}},
                            {"field_results": {"vendor": True, "total": True}},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            computed = compute_system_metrics(
                db, company_id=str(comp_id), results_dir=tmp_path
            )

        assert computed["quality"]["total_records"] == 2
        assert computed["quality"]["second_reader_catch_rate"] == 0.5
        assert computed["quality"]["extra_reviews_from_second_reader"] == 1
        assert computed["quality"]["human_correction_rate"] == 1.0
        assert computed["quality"]["corrections_by_field"] == {"total": 1}
        assert computed["quality"]["silent_error_rate"] == 0.0
        assert computed["quality"]["safety_catch_rate"] == 1.0
        assert computed["operations"]["auto_approve_rate"] == 0.5
        assert computed["operations"]["stage_latency"]["extract"]["median_ms"] == 2000.0
        assert computed["operations"]["investigator"]["avg_tool_calls_per_doc"] == 1.0
        assert computed["operations"]["total_cost_usd"] > 0
        assert computed["connectors"]["success_rate"] == 0.5
        assert computed["chat"]["thumbs_up_rate"] == 1.0
        assert computed["exam"]["field_accuracy"]["vendor"] == 1.0

        # Reviewer & Admin both receive 200 from GET /metrics
        res_rev = client.get("/metrics", headers=r_hdr)
        assert res_rev.status_code == 200
        assert res_rev.json()["quality"]["total_records"] == 2

        res_adm = client.get("/metrics", headers=a_hdr)
        assert res_adm.status_code == 200
        assert res_adm.json()["operations"]["auto_approve_rate"] == 0.5


def test_submit_decision_triggers_langfuse_correction_score(monkeypatch) -> None:
    fake = _FakeLangfuseClient()
    monkeypatch.setattr(tracing, "get_langfuse_client", lambda: fake)

    with TestClient(app) as client:
        a_hdr, r_hdr, _, comp_id = _signup_staff(client)

        with SessionLocal() as db:
            doc = Document(
                company_id=comp_id,
                sha256_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                filename="hitl.pdf",
                file_type="pdf",
                size_bytes=500,
                storage_path="local/hitl.pdf",
                uploaded_by="adm@demo.test",
            )
            db.add(doc)
            db.flush()
            rec = Record(
                document_id=doc.id,
                company_id=comp_id,
                vendor="Kora",
                invoice_number="INV-9",
                currency="USD",
                total=Decimal("100.00"),
                status="needs_review",
                flags=[],
                version=1,
            )
            db.add(rec)
            db.commit()
            rec_id = str(rec.id)

        class _FakeGraph:
            def get_state(self, config):
                return SimpleNamespace(
                    interrupts=[SimpleNamespace(value="review")],
                    values={"record_id": rec_id},
                )

            def invoke(self, cmd, config=None):
                with SessionLocal() as db:
                    r = db.get(Record, uuid.UUID(rec_id))
                    if r is not None:
                        r.status = "approved"
                        r.total = Decimal("120.00")
                        db.commit()
                return {"route": "approved"}

        monkeypatch.setattr("app.main.build_graph_persistent", lambda: _FakeGraph())

        res = client.post(
            f"/records/{rec_id}/decision",
            headers=r_hdr,
            json={
                "action": "approve",
                "edits": {"total": 120.0},
                "reason": "Updated total from invoice",
                "record_version": 1,
                "decision_key": f"dec-{uuid.uuid4().hex[:8]}",
            },
        )
        assert res.status_code == 200
        score_names = {s["name"]: s["value"] for s in fake.scores}
        assert score_names["human_decision_clean"] == 0.0
        assert score_names["human_correction_count"] == 1.0
        assert score_names["field_corrected_total"] == 1.0

