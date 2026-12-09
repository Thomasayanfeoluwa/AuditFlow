"""Compute system, quality, operational, and evaluation metrics from PostgreSQL and eval runs."""

from __future__ import annotations

import contextlib
import json
import math
import uuid
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import (
    AgentStep,
    ChatMessage,
    ChatThread,
    ConnectorLog,
    Decision,
    Export,
    Record,
    RunEvent,
    UserAccount,
)
from app.observability.tracing import is_langfuse_configured

_EVAL_RESULTS_DIR = Path(__file__).resolve().parents[2] / "eval" / "results"
_SEVEN_FIELDS = (
    "vendor",
    "invoice_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax",
    "total",
)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return float(ordered[low])
    frac = rank - low
    return float(ordered[low] + (ordered[high] - ordered[low]) * frac)


def _round_opt(value: float | None, digits: int = 4) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def _parse_ratio_from_summary(raw: Any) -> float | None:
    if isinstance(raw, int | float):
        return float(raw)
    if isinstance(raw, str) and "%" in raw:
        try:
            return round(float(raw.split("%")[0].strip()) / 100.0, 4)
        except ValueError:
            return None
    return None


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _load_latest_exam(results_dir: Path | None = None) -> dict[str, Any] | None:
    base = results_dir or _EVAL_RESULTS_DIR
    if not base.exists():
        return None

    r1_r2_runs = sorted(base.glob("run_r1_r2_*.json"), key=lambda p: p.stat().st_mtime)
    all_runs = sorted(base.glob("run_*.json"), key=lambda p: p.stat().st_mtime)
    target = r1_r2_runs[-1] if r1_r2_runs else (all_runs[-1] if all_runs else None)
    if target is None:
        return None

    data = _read_json_safe(target)
    if not data:
        return None

    docs = data.get("documents") or []
    summary = data.get("summary") or {}
    field_accuracy: dict[str, float] = {}
    if isinstance(docs, list) and docs:
        total_docs = len(docs)
        for fname in _SEVEN_FIELDS:
            ok = sum(
                1
                for d in docs
                if isinstance(d, dict) and (d.get("field_results") or {}).get(fname)
            )
            field_accuracy[fname] = round(ok / total_docs, 4)

    return {
        "file": target.name,
        "generated_at": data.get("generated_at"),
        "mode": data.get("mode"),
        "split": data.get("split"),
        "doc_count": len(docs) if isinstance(docs, list) else 0,
        "silent_error_rate": _parse_ratio_from_summary(summary.get("silent_error_rate")),
        "safety_catch_rate": _parse_ratio_from_summary(summary.get("safety_catch_rate")),
        "routing_accuracy": _parse_ratio_from_summary(summary.get("routing_accuracy")),
        "all_fields_accuracy": _parse_ratio_from_summary(summary.get("all_fields")),
        "false_alarm_rate": _parse_ratio_from_summary(summary.get("false_alarm_rate")),
        "field_accuracy": field_accuracy,
        "raw_summary": summary,
    }


def _load_auxiliary_evals(results_dir: Path | None = None) -> dict[str, Any]:
    base = results_dir or _EVAL_RESULTS_DIR
    out: dict[str, Any] = {
        "retrieval": None,
        "chat": None,
        "investigator": None,
    }
    if not base.exists():
        return out

    retrieval = _read_json_safe(base / "retrieval_eval_latest.json")
    if retrieval:
        out["retrieval"] = {
            "winner": retrieval.get("winner"),
            "hit_at_1": retrieval.get("hit_at_1") or retrieval.get("winner_hit_at_1"),
            "hit_at_3": retrieval.get("hit_at_3") or retrieval.get("winner_hit_at_3"),
            "mrr": retrieval.get("mrr") or retrieval.get("winner_mrr"),
            "refusal_accuracy": retrieval.get("refusal_accuracy"),
        }

    chat = _read_json_safe(base / "chat_eval_live_latest.json") or _read_json_safe(
        base / "chat_eval_latest.json"
    )
    if chat:
        out["chat"] = {
            "mode": chat.get("mode"),
            "accuracy": chat.get("accuracy") or chat.get("correctness"),
            "citation_validity": chat.get("citation_validity"),
            "wrong_action_rate": chat.get("wrong_action_rate"),
            "tool_choice_accuracy": chat.get("tool_choice_accuracy"),
        }

    inv = _read_json_safe(base / "investigator_eval_latest.json")
    if inv:
        out["investigator"] = {
            "proposal_accuracy": inv.get("proposal_accuracy"),
            "tool_selection_accuracy": inv.get("tool_selection_accuracy"),
            "silent_error_delta": inv.get("silent_error_delta"),
        }

    return out


def compute_system_metrics(
    db: Session,
    *,
    company_id: str | None = None,
    results_dir: Path | None = None,
) -> dict[str, Any]:
    """Aggregate all quality, operational, decision, connector, chat, and export metrics."""
    comp_uuid: uuid.UUID | None = None
    if company_id:
        try:
            comp_uuid = uuid.UUID(company_id)
        except (ValueError, TypeError):
            comp_uuid = None

    # 1. Records
    rec_stmt = select(Record)
    if comp_uuid is not None:
        rec_stmt = rec_stmt.where(Record.company_id == comp_uuid)
    records = db.scalars(rec_stmt).all()
    total_records = len(records)
    record_ids = [r.id for r in records]
    records_by_id = {r.id: r for r in records}

    by_status = dict(Counter(r.status for r in records))
    auto_approved_count = by_status.get("auto_approved", 0)
    approved_count = by_status.get("approved", 0)
    rejected_count = by_status.get("rejected", 0)
    blocked_count = by_status.get("blocked", 0)
    pending_review_count = (
        by_status.get("needs_review", 0)
        + by_status.get("needs_review_note", 0)
        + blocked_count
    )

    flagged_records_count = 0
    r14_flagged_count = 0
    r14_only_count = 0
    flags_by_rule: Counter[str] = Counter()
    for r in records:
        flags = r.flags or []
        if flags:
            flagged_records_count += 1
        rule_ids = [str(f.get("rule_id", "")) for f in flags if isinstance(f, dict)]
        for rid in rule_ids:
            if rid:
                flags_by_rule[rid] += 1
        if "R14" in rule_ids:
            r14_flagged_count += 1
            if all(rid == "R14" for rid in rule_ids):
                r14_only_count += 1

    # 2. Decisions & Human Corrections
    if record_ids:
        decisions = db.scalars(
            select(Decision).where(Decision.record_id.in_(record_ids))
        ).all()
    else:
        decisions = []

    decision_mix = dict(Counter(d.action for d in decisions))
    corrections_by_field: Counter[str] = Counter()
    edited_record_ids: set[uuid.UUID] = set()
    decided_record_ids: set[uuid.UUID] = set()
    modify_counts_per_record: Counter[uuid.UUID] = Counter()
    approve_time_by_record: dict[uuid.UUID, Any] = {}
    rejected_record_ids: set[uuid.UUID] = set()

    for d in decisions:
        decided_record_ids.add(d.record_id)
        if d.action == "modify":
            modify_counts_per_record[d.record_id] += 1
        elif d.action == "approve":
            prev = approve_time_by_record.get(d.record_id)
            if prev is None or d.created_at > prev:
                approve_time_by_record[d.record_id] = d.created_at
        elif d.action == "reject":
            rejected_record_ids.add(d.record_id)

        if isinstance(d.edits, dict) and d.edits:
            edited_record_ids.add(d.record_id)
            for field_name in d.edits:
                corrections_by_field[str(field_name)] += 1

    reviewed_total = len(decided_record_ids)
    human_correction_rate = (
        round(len(edited_record_ids) / reviewed_total, 4) if reviewed_total > 0 else None
    )
    avg_modify_rounds = (
        round(
            sum(modify_counts_per_record.values()) / len(modify_counts_per_record), 2
        )
        if modify_counts_per_record
        else 0.0
    )

    flagged_reviewed = [
        rid
        for rid in decided_record_ids
        if (records_by_id[rid].flags or [])
    ]
    confirmed_issues = [
        rid
        for rid in flagged_reviewed
        if rid in edited_record_ids or rid in rejected_record_ids
    ]
    flag_precision = (
        round(len(confirmed_issues) / len(flagged_reviewed), 4)
        if flagged_reviewed
        else None
    )

    # 3. Run Events & Stage Latency + Time to Approval
    if record_ids:
        run_events = db.scalars(
            select(RunEvent).where(RunEvent.record_id.in_(record_ids))
        ).all()
    else:
        run_events = []

    step_durations: dict[str, list[float]] = {}
    step_counts: dict[str, dict[str, int]] = {}
    latest_event_finish_by_record: dict[uuid.UUID, Any] = {}
    run_event_cost_total = 0.0

    for ev in run_events:
        counts = step_counts.setdefault(
            ev.step, {"started": 0, "finished": 0, "failed": 0}
        )
        if ev.status in counts:
            counts[ev.status] += 1
        if ev.started_at and ev.finished_at:
            ms = max(0.0, (ev.finished_at - ev.started_at).total_seconds() * 1000.0)
            step_durations.setdefault(ev.step, []).append(ms)
            prev_fin = latest_event_finish_by_record.get(ev.record_id)
            if prev_fin is None or ev.finished_at > prev_fin:
                latest_event_finish_by_record[ev.record_id] = ev.finished_at
        if isinstance(ev.detail, dict) and ev.detail.get("cost_usd") is not None:
            with contextlib.suppress(TypeError, ValueError):
                run_event_cost_total += float(ev.detail["cost_usd"])

    stage_latency: dict[str, dict[str, Any]] = {}
    for step_name, counts in step_counts.items():
        durs = step_durations.get(step_name, [])
        stage_latency[step_name] = {
            "count": len(durs),
            "started": counts["started"],
            "finished": counts["finished"],
            "failed": counts["failed"],
            "avg_ms": _round_opt(sum(durs) / len(durs), 1) if durs else None,
            "median_ms": _round_opt(median(durs), 1) if durs else None,
            "p95_ms": _round_opt(_percentile(durs, 95), 1) if durs else None,
        }

    approval_durations_sec: list[float] = []
    for r in records:
        if r.status not in ("auto_approved", "approved"):
            continue
        end_ts = approve_time_by_record.get(r.id)
        if end_ts is None and r.status == "auto_approved":
            end_ts = latest_event_finish_by_record.get(r.id) or r.updated_at
        if end_ts is None:
            end_ts = r.updated_at
        if r.created_at and end_ts:
            sec = max(0.0, (end_ts - r.created_at).total_seconds())
            approval_durations_sec.append(sec)

    # 4. Investigator Agent Steps & Cost
    if record_ids:
        agent_steps = db.scalars(
            select(AgentStep).where(AgentStep.record_id.in_(record_ids))
        ).all()
    else:
        agent_steps = []

    investigated_record_ids = {s.record_id for s in agent_steps}
    investigated_count = len(investigated_record_ids)
    total_tool_calls = len(agent_steps)
    questions_asked = sum(1 for s in agent_steps if s.tool_name == "ask_reviewer")
    agent_cost_total = sum(
        float(s.cost_usd) for s in agent_steps if s.cost_usd is not None
    )
    total_cost_usd = agent_cost_total + run_event_cost_total

    # 5. Connectors
    if comp_uuid is not None:
        if record_ids:
            connector_logs = db.scalars(
                select(ConnectorLog).where(ConnectorLog.record_id.in_(record_ids))
            ).all()
        else:
            connector_logs = []
    else:
        connector_logs = db.scalars(select(ConnectorLog)).all()

    conn_total = len(connector_logs)
    conn_success = sum(1 for c in connector_logs if c.status == "success")
    conn_failed = sum(1 for c in connector_logs if c.status == "failed")
    conn_by_name: dict[str, dict[str, int]] = {}
    xero_pushes = 0
    xero_matched = 0
    for c in connector_logs:
        bucket = conn_by_name.setdefault(
            c.connector_name, {"total": 0, "success": 0, "failed": 0}
        )
        bucket["total"] += 1
        if c.status == "success":
            bucket["success"] += 1
        elif c.status == "failed":
            bucket["failed"] += 1
        if c.connector_name == "xero" and c.status == "success":
            xero_pushes += 1
            resp = c.response_payload or {}
            if resp.get("total_matched", True):
                xero_matched += 1

    # 6. Chat & Feedback
    thread_stmt = select(ChatThread)
    if comp_uuid is not None:
        thread_stmt = thread_stmt.where(ChatThread.company_id == comp_uuid)
    threads = db.scalars(thread_stmt).all()
    thread_ids = [t.id for t in threads]

    if thread_ids:
        chat_msgs = db.scalars(
            select(ChatMessage).where(ChatMessage.thread_id.in_(thread_ids))
        ).all()
    else:
        chat_msgs = []

    fb_up = sum(1 for m in chat_msgs if m.feedback == "up")
    fb_down = sum(1 for m in chat_msgs if m.feedback == "down")
    fb_total = fb_up + fb_down

    # 7. Exports
    exp_stmt = select(Export)
    if comp_uuid is not None:
        company_emails = db.scalars(
            select(UserAccount.email).where(UserAccount.company_id == comp_uuid)
        ).all()
        if company_emails:
            exp_stmt = exp_stmt.where(Export.user_id.in_(company_emails))
        else:
            exp_stmt = exp_stmt.where(Export.id.is_(None))
    exports = db.scalars(exp_stmt).all()
    export_total = len(exports)
    export_completed = sum(1 for e in exports if e.status == "completed")
    export_failed = sum(1 for e in exports if e.status == "failed")

    # 8. Exam & Auxiliary Evaluations
    latest_exam = _load_latest_exam(results_dir=results_dir)
    aux_evals = _load_auxiliary_evals(results_dir=results_dir)

    return {
        "observability": {
            "langfuse_enabled": is_langfuse_configured(),
            "langfuse_host": settings.langfuse_host,
            "input_masking_enabled": True,
            "structured_logging": True,
            "environment": settings.environment,
            "app_version": settings.app_version,
        },
        "quality": {
            "total_records": total_records,
            "by_status": by_status,
            "flagged_records": flagged_records_count,
            "second_reader_flagged": r14_flagged_count,
            "second_reader_catch_rate": (
                round(r14_flagged_count / total_records, 4)
                if total_records > 0
                else None
            ),
            "extra_reviews_from_second_reader": r14_only_count,
            "duplicate_blocks": blocked_count,
            "flags_by_rule": dict(flags_by_rule),
            "human_correction_rate": human_correction_rate,
            "corrections_by_field": dict(corrections_by_field),
            "flag_precision": flag_precision,
            "silent_error_rate": (
                latest_exam.get("silent_error_rate") if latest_exam else None
            ),
            "safety_catch_rate": (
                latest_exam.get("safety_catch_rate") if latest_exam else None
            ),
            "routing_accuracy": (
                latest_exam.get("routing_accuracy") if latest_exam else None
            ),
        },
        "operations": {
            "auto_approved_count": auto_approved_count,
            "approved_count": approved_count,
            "rejected_count": rejected_count,
            "pending_review_count": pending_review_count,
            "auto_approve_rate": (
                round(auto_approved_count / total_records, 4)
                if total_records > 0
                else None
            ),
            "review_rate": (
                round(flagged_records_count / total_records, 4)
                if total_records > 0
                else None
            ),
            "time_to_approval_median_sec": _round_opt(
                median(approval_durations_sec), 2
            )
            if approval_durations_sec
            else None,
            "time_to_approval_p95_sec": _round_opt(
                _percentile(approval_durations_sec, 95), 2
            )
            if approval_durations_sec
            else None,
            "stage_latency": stage_latency,
            "total_cost_usd": round(total_cost_usd, 6),
            "avg_cost_per_doc_usd": (
                round(total_cost_usd / total_records, 6)
                if total_records > 0
                else 0.0
            ),
            "investigator": {
                "investigated_records": investigated_count,
                "total_tool_calls": total_tool_calls,
                "avg_tool_calls_per_doc": (
                    round(total_tool_calls / investigated_count, 2)
                    if investigated_count > 0
                    else 0.0
                ),
                "questions_asked": questions_asked,
                "questions_per_investigated_doc": (
                    round(questions_asked / investigated_count, 2)
                    if investigated_count > 0
                    else 0.0
                ),
                "total_cost_usd": round(agent_cost_total, 6),
                "avg_cost_per_doc_usd": (
                    round(agent_cost_total / investigated_count, 6)
                    if investigated_count > 0
                    else 0.0
                ),
            },
        },
        "decisions": {
            "total_decisions": len(decisions),
            "reviewed_records": reviewed_total,
            "mix": decision_mix,
            "avg_modify_rounds": avg_modify_rounds,
        },
        "connectors": {
            "total_attempts": conn_total,
            "success_count": conn_success,
            "failed_count": conn_failed,
            "success_rate": (
                round(conn_success / conn_total, 4) if conn_total > 0 else None
            ),
            "by_connector": conn_by_name,
            "xero_total_match_rate": (
                round(xero_matched / xero_pushes, 4) if xero_pushes > 0 else None
            ),
        },
        "chat": {
            "threads_count": len(threads),
            "messages_count": len(chat_msgs),
            "feedback_up": fb_up,
            "feedback_down": fb_down,
            "thumbs_up_rate": (
                round(fb_up / fb_total, 4) if fb_total > 0 else None
            ),
        },
        "exports": {
            "total_exports": export_total,
            "completed_exports": export_completed,
            "failed_exports": export_failed,
            "success_rate": (
                round(export_completed / export_total, 4)
                if export_total > 0
                else None
            ),
        },
        "exam": latest_exam,
        "aux_evals": aux_evals,
    }
