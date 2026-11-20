"""Run the 30-document exam and print accuracy metrics.

Uses a STUB extractor for now — perfect extraction, except photo_09 where
it simulates a reader-disagreement (to exercise R14).

Run:  python -m eval.run_eval
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from statistics import median

from app.schemas import (
    ExistingRecordSummary,
    Invoice,
    ValidationContext,
    VendorHistoryEntry,
)
from app.validation.rules import validate

BASE = Path(__file__).resolve().parent
CASES_FILE = BASE / "cases.json"
LABELS_DIR = BASE / "labels"

SEVEN_FIELDS = ("vendor", "invoice_number", "invoice_date", "currency",
                "subtotal", "tax", "total")

PHOTO_09_DISAGREEMENT = {
    "total": Decimal("1705.00"),  # reader2 "sees" 1705 instead of 1075
}


# ---------- stub extractor ----------

def stub_extract(label: dict, file: str) -> tuple[Invoice, Invoice | None]:
    r1 = Invoice(
        vendor=label.get("vendor"),
        invoice_number=label.get("invoice_number"),
        invoice_date=label.get("invoice_date"),
        currency=label.get("currency"),
        subtotal=Decimal(str(label["subtotal"])) if label.get("subtotal") is not None else None,
        tax=Decimal(str(label["tax"])) if label.get("tax") is not None else None,
        total=Decimal(str(label["total"])) if label.get("total") is not None else None,
        line_items=label.get("line_items") or [],
    )
    r2 = None
    if file == "photo_09.png":
        r2 = r1.model_copy(update=PHOTO_09_DISAGREEMENT)
    return r1, r2


# ---------- scoring helpers ----------

@dataclass
class PerDoc:
    file: str
    group: str
    split: str
    field_results: dict[str, bool] = field(default_factory=dict)
    routed: str = ""
    expected_route: str = ""
    flags_fired: list[str] = field(default_factory=list)


def compare_field(a, b) -> bool:
    if a is None or b is None:
        return a == b
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        try:
            return abs(Decimal(str(a)) - Decimal(str(b))) <= Decimal("0.01")
        except Exception:
            return False
    return str(a).strip().lower() == str(b).strip().lower()


def compute_route(flags: list) -> str:
    hard = [f for f in flags if f.severity == "hard"]
    soft = [f for f in flags if f.severity == "soft"]
    if any(f.rule_id == "R7" for f in hard):
        return "blocked"
    if hard:
        return "needs_review"
    if soft:
        return "needs_review_note"
    return "auto_approve"


def preseed_vendor_history(docs: list[dict]) -> dict[str, list[VendorHistoryEntry]]:
    """Per vendor, seed 5 past invoices at the vendor's median total.

    Using the median (all identical) gives std=0, so R10 (unusual amount)
    does not fire on legitimate exam invoices. This is what the labels assume.
    """
    by_vendor: dict[str, list[float]] = defaultdict(list)
    for d in docs:
        v = (d.get("vendor") or "").lower()
        if v and d.get("total") is not None:
            by_vendor[v].append(float(d["total"]))
    history: dict[str, list[VendorHistoryEntry]] = defaultdict(list)
    from datetime import date, timedelta
    for v, totals in by_vendor.items():
        med = median(totals)
        for i in range(5):
            history[v].append(
                VendorHistoryEntry(
                    invoice_number=f"PAST-{v[:3].upper()}-{i}",
                    invoice_date=date.today() - timedelta(days=30 * (i + 1)),
                    total=Decimal(str(round(med, 2))),
                    currency="USD",
                )
            )
    return history


def build_context(label: dict, file: str,
                  seen_records: list[ExistingRecordSummary],
                  vendor_history: dict[str, list[VendorHistoryEntry]]) -> ValidationContext:
    r1, r2 = stub_extract(label, file)
    text_parts = [
        f"Vendor {label.get('vendor') or ''}",
        f"Invoice {label.get('invoice_number') or ''}",
        f"Date {label.get('invoice_date') or ''}",
        f"Total {label.get('total') or ''} {label.get('currency') or ''}",
    ]
    # The stub simulates the trap-specific text so R11 can fire.
    if label.get("trap") == "ambiguous_date":
        text_parts.append("Invoice Date: 03/04/2026")
    return ValidationContext(
        reader1=r1,
        reader2=r2,
        document_text=" ".join(text_parts),
        existing_records=list(seen_records),
        vendor_history=vendor_history.get((label.get("vendor") or "").lower(), []),
    )


def main() -> None:
    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    docs = data["documents"]

    per_doc: list[PerDoc] = []
    seen_records: list[ExistingRecordSummary] = []
    vendor_history = preseed_vendor_history(docs)

    for doc in docs:
        label_file = LABELS_DIR / f"{doc['file']}.json"
        label = json.loads(label_file.read_text(encoding="utf-8"))

        ctx = build_context(label, doc["file"], seen_records, vendor_history)
        result = validate(ctx)

        inv = ctx.reader1
        field_ok = {
            f: compare_field(getattr(inv, f), label.get(f))
            for f in SEVEN_FIELDS
        }

        routed = compute_route(result.flags)
        per_doc.append(PerDoc(
            file=doc["file"],
            group=doc["group"],
            split=doc["split"],
            field_results=field_ok,
            routed=routed,
            expected_route=doc["expected_route"],
            flags_fired=[fl.rule_id for fl in result.flags],
        ))

        # Feed forward for later docs (R7/R8 depend on already-seen records)
        if doc.get("expected_route") != "blocked":
            seen_records.append(ExistingRecordSummary(
                record_id=doc["file"],
                vendor=label.get("vendor"),
                invoice_number=label.get("invoice_number"),
                invoice_date=label.get("invoice_date"),
                total=Decimal(str(label["total"])) if label.get("total") is not None else None,
                currency=label.get("currency"),
            ))

    print_report(per_doc)


def print_report(per_doc: list[PerDoc]) -> None:
    total = len(per_doc)
    print("=" * 70)
    print(f"EXAM RESULTS  ({total} documents, stub extractor)")
    print("=" * 70)
    print()

    print("Field accuracy:")
    for f in SEVEN_FIELDS:
        correct = sum(1 for d in per_doc if d.field_results.get(f))
        print(f"  {f:18s}  {correct:2d} / {total}   ({100 * correct / total:.1f}%)")

    print()
    print("Routing:")
    routing_ok = sum(1 for d in per_doc if d.routed == d.expected_route)
    print(f"  routing accuracy   {routing_ok:2d} / {total}   ({100 * routing_ok / total:.1f}%)")
    for d in per_doc:
        if d.routed != d.expected_route:
            print(f"    MISMATCH {d.file:16s} routed={d.routed:20s} expected={d.expected_route}  flags={d.flags_fired}")

    silent = sum(
        1 for d in per_doc
        if any(not ok for ok in d.field_results.values()) and not d.flags_fired
    )
    print()
    print(f"Silent errors:       {silent:2d} / {total}  (wrong value, not flagged)")

    wrong_docs = [d for d in per_doc if any(not ok for ok in d.field_results.values())]
    if wrong_docs:
        caught = sum(1 for d in wrong_docs if d.flags_fired)
        print(f"Safety catch rate:   {caught:2d} / {len(wrong_docs)}")
    else:
        print("Safety catch rate:   n/a  (no wrong values — stub is perfect)")

    clean_docs = [d for d in per_doc if d.expected_route == "auto_approve"]
    fa = sum(1 for d in clean_docs if d.flags_fired)
    print(f"False alarm rate:    {fa:2d} / {len(clean_docs)}  "
          f"({100 * fa / len(clean_docs):.1f}%) of auto_approve docs got flagged")

    print()
    print("Per group:")
    groups: dict[str, list[PerDoc]] = defaultdict(list)
    for d in per_doc:
        groups[d.group].append(d)
    for g in sorted(groups):
        rows = groups[g]
        print(f"  {g:8s}  {len(rows):2d} docs")
    print()


if __name__ == "__main__":
    main()
