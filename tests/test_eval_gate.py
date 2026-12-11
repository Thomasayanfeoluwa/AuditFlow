from eval.run_eval import SEVEN_FIELDS, PerDoc, evaluate_gate


def _doc(
    name: str,
    *,
    wrong_field: str | None = None,
    flags: list[str] | None = None,
    routed: str = "auto_approve",
    expected_route: str = "auto_approve",
) -> PerDoc:
    results = {f: (f != wrong_field) for f in SEVEN_FIELDS}
    return PerDoc(
        file=name,
        group="clean",
        split="dev",
        field_results=results,
        routed=routed,
        expected_route=expected_route,
        flags_fired=flags or [],
    )


def test_exam_gate_passes_at_baseline() -> None:
    docs = [_doc(f"doc_{i}.pdf") for i in range(10)]
    baseline = {
        "max_silent_errors": 0,
        "min_safety_catch": 1.0,
        "min_routing_accuracy": 1.0,
        "min_overall_field_accuracy": 1.0,
        "min_field_accuracy": {f: 1.0 for f in SEVEN_FIELDS},
    }
    passed, failures = evaluate_gate(docs, baseline)
    assert passed is True
    assert failures == []


def test_exam_gate_fails_on_new_silent_error_and_broken_rule() -> None:
    docs = [
        _doc("good.pdf"),
        _doc(
            "broken_r4.pdf",
            wrong_field="total",
            flags=[],
            routed="auto_approve",
            expected_route="needs_review",
        ),
    ]
    baseline = {
        "max_silent_errors": 0,
        "min_safety_catch": 1.0,
        "min_routing_accuracy": 1.0,
        "min_overall_field_accuracy": 0.9,
        "min_field_accuracy": {"total": 1.0},
    }
    passed, failures = evaluate_gate(docs, baseline)
    assert passed is False
    assert any("silent_errors" in m for m in failures)
    assert any("safety_catch" in m for m in failures)
    assert any("routing_accuracy" in m for m in failures)
    assert any("field 'total'" in m for m in failures)
