"""Prove the README Phase 6.6 safe default: Reader 2 unavailable → R14 fires.

Without this, a failed second read becomes a silent auto-approve.
"""

from app.graph.nodes.compare import compare_readers
from app.schemas import Invoice


def _good_r1() -> Invoice:
    return Invoice(
        vendor="London Bookshop Ltd",
        invoice_number="LB-2026-0801",
        invoice_date="2026-05-10",
        currency="GBP",
        subtotal=600.00,
        tax=0.00,
        total=600.00,
        line_items=[],
    )


def test_reader2_none_fires_r14():
    """If second_read returns (None, {}), compare_readers must fire R14."""
    r1 = _good_r1()
    flags = compare_readers(r1, None, {}, "some document text")
    assert len(flags) == 1, f"expected 1 flag, got {len(flags)}: {flags}"
    assert flags[0].rule_id == "R14"
    assert flags[0].severity == "hard"
    assert "unavailable" in flags[0].message.lower() or "empty" in flags[0].message.lower()


def test_reader2_empty_invoice_fires_r14():
    """If caller passes an empty Invoice() (all fields None), R14 must fire."""
    r1 = _good_r1()
    r2_empty = Invoice()  # every field None — this is what run_eval.py does on R2 failure
    flags = compare_readers(r1, r2_empty, {}, "some document text")
    assert len(flags) == 1, f"expected 1 flag, got {len(flags)}: {flags}"
    assert flags[0].rule_id == "R14"
    assert flags[0].severity == "hard"
