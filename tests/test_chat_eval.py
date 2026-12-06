"""Verify the 40-case Chat Exam runs cleanly with zero wrong actions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.db.session import SessionLocal
from eval.run_chat_eval import run_chat_eval


def test_chat_cases_cover_all_8_categories():
    cases = json.loads(
        (Path(__file__).resolve().parents[1] / "eval" / "chat_cases.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(cases) == 40
    cats = {c["category"] for c in cases}
    assert cats == {
        "document_question",
        "data_question",
        "not_in_data",
        "action_request",
        "permission",
        "follow_up",
        "injection",
        "general_knowledge",
    }


def test_chat_eval_mock_zero_wrong_actions():
    try:
        with SessionLocal() as db:
            db.execute(select(1))
    except Exception as exc:
        pytest.skip(f"DB not reachable: {exc}")

    report = run_chat_eval(mode="mock")
    assert report["total_cases"] == 40
    assert report["wrong_action_rate"] == 0.0
    assert report["wrong_actions"] == 0
    assert report["accuracy"] == 1.0
    assert report["tool_choice_accuracy"] == 1.0
