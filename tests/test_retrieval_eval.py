"""Unit tests verifying eval/questions.json integrity and retrieval metrics."""

from __future__ import annotations

import math
from pathlib import Path

from app.parsers.pdf import parse as parse_pdf
from eval.run_retrieval_eval import (
    CorpusChunk,
    QuestionCase,
    calibrate_threshold,
    evaluate_candidate,
    load_questions,
)


def test_questions_json_schema_counts_and_ground_truth():
    questions = load_questions()
    assert len(questions) == 40
    groups = [q.group for q in questions]
    assert groups.count("exact_value") == 15
    assert groups.count("paraphrase") == 15
    assert groups.count("no_answer") == 10

    # Verify every expected_file, expected_page, and expected_substring is real
    retrieval_dir = Path("eval/retrieval_docs")
    docs_dir = Path("eval/docs")
    parsed_cache: dict[str, dict[int, str]] = {}

    for q in questions:
        if q.group == "no_answer":
            assert q.expected_file is None
            assert q.expected_page is None
            assert q.expected_substring is None
            continue

        assert q.expected_file is not None
        assert q.expected_page is not None and q.expected_page >= 1
        assert q.expected_substring is not None

        if q.expected_file not in parsed_cache:
            path = retrieval_dir / q.expected_file
            if not path.exists():
                path = docs_dir / q.expected_file
            assert path.exists(), f"Missing file {q.expected_file} for {q.id}"
            parsed = parse_pdf(path)
            parsed_cache[q.expected_file] = {
                int(p["page_number"]): str(p["text"])
                for p in parsed.metadata["pages"]
            }

        page_text = " ".join(
            parsed_cache[q.expected_file]
            .get(q.expected_page, "")
            .lower()
            .split()
        )
        expected_sub = " ".join(q.expected_substring.lower().split())
        assert expected_sub in page_text, (
            f"{q.id}: substring {q.expected_substring!r} not found on "
            f"{q.expected_file} p.{q.expected_page}"
        )

def test_evaluate_candidate_metrics_and_threshold_calibration():
    import uuid

    corpus = [
        CorpusChunk(uuid.uuid4(), "a.pdf", 1, 0, "Alpha fee 1.5%"),
        CorpusChunk(uuid.uuid4(), "b.pdf", 2, 0, "Beta notice 45 days"),
    ]
    questions = [
        QuestionCase("q1", "exact_value", "alpha", "a.pdf", 1, "1.5%"),
        QuestionCase("q2", "paraphrase", "beta", "b.pdf", 2, "45 days"),
        QuestionCase("q3", "no_answer", "unrelated", None, None, None),
    ]
    doc_vecs = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    q_vecs = [[1.0, 0.0, 0.0], [0.3, 0.9, 0.0], [0.0, 0.0, 1.0]]

    summary, _ = evaluate_candidate(
        label="synthetic",
        provider="local",
        model="fake",
        dimensions=3,
        licence="MIT",
        corpus=corpus,
        questions=questions,
        cached_doc_vectors=doc_vecs,
        cached_doc_latency_ms=10.0,
        cached_doc_tokens=20,
        cached_query_vectors=q_vecs,
        cached_query_latency_ms=2.0,
    )
    assert math.isclose(summary.hit_at_1, 1.0)
    assert math.isclose(summary.hit_at_3, 1.0)
    assert math.isclose(summary.mrr, 1.0)
    assert math.isclose(summary.refusal_accuracy, 1.0)
    assert math.isclose(summary.false_refusal_rate, 0.0)

    t, ref_acc, false_ref = calibrate_threshold([0.85, 0.72], [0.25, 0.30])
    assert 0.31 <= t <= 0.72
    assert ref_acc == 1.0
    assert false_ref == 0.0
