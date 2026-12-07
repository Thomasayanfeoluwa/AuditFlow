"""Automated gate for Investigator Agent evaluation."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.db.session import SessionLocal
from eval.run_investigator_eval import run_investigator_eval


def test_investigator_eval_meets_bounds():
    try:
        with SessionLocal() as db:
            db.execute(select(1))
    except Exception as exc:
        pytest.skip(f"DB not reachable: {exc}")

    report = run_investigator_eval(mode="mock")
    assert report["cases_evaluated"] == 5
    assert report["proposal_accuracy"] == 1.0
    assert report["tool_selection_accuracy"] == 1.0
    assert report["avg_tool_calls_per_doc"] <= 2.0
    assert report["silent_error_delta"] == "0.0% -> 0.0%"
