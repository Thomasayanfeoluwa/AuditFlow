import json
import uuid
from pathlib import Path

from app.db.models import Document, Record
from app.db.session import SessionLocal
from app.graph import runner
from eval.post_weekly_report import format_slack_message, post_to_slack


def test_run_pipeline_records_provenance(monkeypatch, tmp_path) -> None:
    sample_file = tmp_path / "sample.txt"
    sample_file.write_text("Vendor: Acme\nTotal: 100.00\n", encoding="utf-8")

    class _FakeStorage:
        def path_for(self, key: str) -> Path:
            return sample_file

    class _FakeGraph:
        def invoke(self, state, config=None):
            return {
                "route": "auto_approve",
                "inv_source": "gemini",
                "r2_model": "groq:120b",
                "validation_flags": [],
            }

    monkeypatch.setattr(runner, "get_storage", lambda: _FakeStorage())
    monkeypatch.setattr(runner, "_get_graph", lambda: _FakeGraph())
    monkeypatch.setattr(runner, "deliver_approved_record", lambda *a, **kw: None)
    monkeypatch.setattr(runner, "index_parsed_document", lambda *a, **kw: None)
    monkeypatch.setattr(runner, "_resolve_git_sha", lambda: "abc1234")

    with SessionLocal() as db:
        doc = Document(
            sha256_hash=uuid.uuid4().hex * 2,
            filename="sample.txt",
            file_type="text",
            mime_type="text/plain",
            size_bytes=24,
            storage_path="sample.txt",
            uploaded_by="mlops-test@example.test",
        )
        db.add(doc)
        db.flush()
        rec = Record(document_id=doc.id, status="pending", flags=[])
        db.add(rec)
        db.commit()
        rec_id = str(rec.id)

    runner.run_pipeline(rec_id)

    with SessionLocal() as db:
        saved = db.get(Record, uuid.UUID(rec_id))
        assert saved is not None
        assert saved.reader1_model_id == runner.settings.gemini_model
        assert saved.reader1_prompt_version == "v1"
        assert saved.reader2_model_id == "groq:120b"
        assert saved.reader2_prompt_version == "v1"
        assert saved.git_sha == "abc1234"


def test_learning_loop_case_and_baseline_exist() -> None:
    cases = json.loads(Path("eval/cases.json").read_text(encoding="utf-8"))["documents"]
    assert any(c["file"] == "learning_01.pdf" for c in cases)
    assert Path("eval/docs/learning_01.pdf").exists()
    assert Path("eval/labels/learning_01.pdf.json").exists()
    baseline = json.loads(Path("eval/baseline_r1_r2.json").read_text(encoding="utf-8"))
    assert baseline["max_silent_errors"] == 0


def test_weekly_report_formatting_and_slack_post(monkeypatch) -> None:
    run_data = {
        "summary": {
            "docs": "31",
            "silent_errors": "0.0% (0/31)",
            "safety_catch": "100.0% (4/4)",
            "routing": "100.0% (31/31)",
            "field_acc": "97.2% (211/217)",
            "false_alarm": "0.0% (0/16)",
        },
        "fallback_reasons": {},
    }
    msg = format_slack_message(
        run_data, gate_passed=True, run_url="https://example.test/run/1"
    )
    assert "PASSED" in msg
    assert "0.0% (0/31)" in msg

    sent: list[dict] = []

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr(
        "eval.post_weekly_report.httpx.post",
        lambda url, json, timeout: sent.append({"url": url, "json": json}) or _FakeResp(),
    )
    post_to_slack("https://hooks.slack.com/services/T00/B00/XXX", msg)
    assert len(sent) == 1
    assert sent[0]["json"]["text"] == msg
