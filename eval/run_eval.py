"""Run the 30-document exam and print full accuracy metrics.

Modes:
  --mode rules   : Deterministic fallback_extract + R1-R15 (0 API calls)
  --mode r1      : Reader 1 (Gemini) + R1-R15 (no Reader 2)
  --mode r1_r2   : Reader 1 (Gemini) + Reader 2 (Groq/fallbacks) + R1-R15 (default)

Splits:
  --split dev    : 20 development documents
  --split locked : 10 locked documents (pre-seeds dev seen_records for R7/R8)
  --split all    : All 30 documents (default)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from app.graph.nodes.compare import compare_readers
from app.graph.nodes.extract import extract_with_source
from app.graph.nodes.fallback import fallback_extract
from app.graph.nodes.second_read import second_read
from app.observability.tracing import score_exam_run
from app.parsers import image as image_parser
from app.parsers import pdf as pdf_parser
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
DOCS_DIR = BASE / "docs"
RESULTS_DIR = BASE / "results"
DEFAULT_BASELINE_FILE = BASE / "baseline_rules.json"

SEVEN_FIELDS = (
    "vendor", "invoice_number", "invoice_date", "currency",
    "subtotal", "tax", "total",
)

SLEEP_BETWEEN_DOCS = 6.0
RETRY_DELAYS = [2.0, 4.0, 8.0]


@dataclass
class PerDoc:
    file: str
    group: str
    split: str
    extraction_source: str = ""
    r2_source: str = "none"
    field_results: dict[str, bool] = field(default_factory=dict)
    line_items_matched: int = 0
    line_items_predicted: int = 0
    line_items_expected: int = 0
    routed: str = ""
    expected_route: str = ""
    flags_fired: list[str] = field(default_factory=list)


def resolve_doc_path(name: str) -> Path:
    base = DOCS_DIR / name
    if base.exists():
        return base
    stem = base.stem
    for ext in (".jpg", ".jpeg", ".png", ".pdf"):
        candidate = DOCS_DIR / f"{stem}{ext}"
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"No file found for case {name} in {DOCS_DIR}")


def extract_with_retry(text: str, img_bytes: bytes | None, mime: str) -> tuple[Invoice | None, str]:
    for delay in [0.0, *RETRY_DELAYS]:
        if delay > 0:
            time.sleep(delay)
        inv, source = extract_with_source(text, img_bytes, mime)
        if source == "gemini":
            return inv, source
    if img_bytes is None:
        fb = fallback_extract(text)
        if fb is not None:
            return fb, "fallback"
    return None, "failed"


def compare_field(a, b) -> bool:
    if (a is None and b == 0) or (b is None and a == 0):
        return True
    if a is None or b is None:
        return a == b
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        try:
            return abs(Decimal(str(a)) - Decimal(str(b))) <= Decimal("0.01")
        except Exception:
            return False
    return str(a).strip().lower() == str(b).strip().lower()


def _norm_desc(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def score_line_items(pred_items: list, expected_items: list[dict]) -> tuple[int, int, int]:
    """Match predicted LineItem objects against label dicts by normalized description + amount."""
    pred_pairs: list[tuple[str, Decimal | None]] = []
    for item in pred_items or []:
        desc = _norm_desc(getattr(item, "description", None))
        amt = getattr(item, "amount", None)
        pred_pairs.append((desc, Decimal(str(amt)) if amt is not None else None))

    exp_pairs: list[tuple[str, Decimal | None]] = []
    for item in expected_items or []:
        desc = _norm_desc(item.get("description"))
        amt = item.get("amount")
        exp_pairs.append((desc, Decimal(str(amt)) if amt is not None else None))

    matched = 0
    used_pred: set[int] = set()
    for e_desc, e_amt in exp_pairs:
        for idx, (p_desc, p_amt) in enumerate(pred_pairs):
            if idx in used_pred:
                continue
            desc_ok = bool(e_desc) and (e_desc == p_desc or e_desc in p_desc or p_desc in e_desc)
            if e_amt is None and p_amt is None:
                amt_ok = True
            elif e_amt is not None and p_amt is not None:
                amt_ok = abs(e_amt - p_amt) <= Decimal("0.01")
            else:
                amt_ok = False
            if desc_ok and amt_ok:
                used_pred.add(idx)
                matched += 1
                break

    return matched, len(pred_pairs), len(exp_pairs)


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
    by_vendor: dict[str, list[float]] = defaultdict(list)
    for d in docs:
        v = (d.get("vendor") or "").lower()
        if v and d.get("total") is not None:
            by_vendor[v].append(float(d["total"]))
    history: dict[str, list[VendorHistoryEntry]] = defaultdict(list)
    for v, totals in by_vendor.items():
        med = median(totals)
        for i in range(5):
            history[v].append(VendorHistoryEntry(
                invoice_number=f"PAST-{v[:3].upper()}-{i}",
                invoice_date=date.today() - timedelta(days=30 * (i + 1)),
                total=Decimal(str(round(med, 2))),
                currency="USD",
            ))
    return history


def _summarize_subset(rows: list[PerDoc]) -> dict[str, str]:
    n = len(rows)
    if n == 0:
        return {}
    field_hits = sum(sum(1 for ok in d.field_results.values() if ok) for d in rows)
    field_total = n * len(SEVEN_FIELDS)
    all_fields = sum(1 for d in rows if all(d.field_results.values()))
    totals_ok = sum(1 for d in rows if d.field_results.get("total"))
    pass_all = sum(1 for d in rows if not d.flags_fired)

    li_m = sum(d.line_items_matched for d in rows)
    li_p = sum(d.line_items_predicted for d in rows)
    li_e = sum(d.line_items_expected for d in rows)
    prec = (100 * li_m / li_p) if li_p else 0.0
    rec = (100 * li_m / li_e) if li_e else 100.0

    wrong_docs = [d for d in rows if any(not ok for ok in d.field_results.values())]
    caught = sum(1 for d in wrong_docs if d.flags_fired)
    silent = sum(1 for d in wrong_docs if not d.flags_fired)

    clean_docs = [
        d for d in rows
        if all(d.field_results.values()) and d.expected_route == "auto_approve"
    ]
    fa = sum(1 for d in clean_docs if d.flags_fired)
    route_ok = sum(1 for d in rows if d.routed == d.expected_route)

    return {
        "docs": str(n),
        "field_acc": f"{100 * field_hits / field_total:.1f}% ({field_hits}/{field_total})",
        "all_fields": f"{100 * all_fields / n:.1f}% ({all_fields}/{n})",
        "line_items": f"P={prec:.1f}% ({li_m}/{li_p}) R={rec:.1f}% ({li_m}/{li_e})",
        "exact_totals": f"{100 * totals_ok / n:.1f}% ({totals_ok}/{n})",
        "pass_all_checks": f"{100 * pass_all / n:.1f}% ({pass_all}/{n})",
        "safety_catch": (
            f"{100 * caught / len(wrong_docs):.1f}% ({caught}/{len(wrong_docs)})"
            if wrong_docs else "n/a (0 wrong)"
        ),
        "silent_errors": f"{100 * silent / n:.1f}% ({silent}/{n})",
        "false_alarm": (
            f"{100 * fa / len(clean_docs):.1f}% ({fa}/{len(clean_docs)})"
            if clean_docs else "n/a"
        ),
        "routing": f"{100 * route_ok / n:.1f}% ({route_ok}/{n})",
    }


def evaluate_gate(per_doc: list[PerDoc], baseline: dict[str, Any]) -> tuple[bool, list[str]]:
    """Compare exam results against saved measured baseline thresholds."""
    failures: list[str] = []
    n = len(per_doc)
    if n == 0:
        return False, ["Exam produced 0 documents"]

    wrong_docs = [d for d in per_doc if any(not ok for ok in d.field_results.values())]
    silent_count = sum(1 for d in wrong_docs if not d.flags_fired)
    max_silent = int(baseline.get("max_silent_errors", 0))
    if silent_count > max_silent:
        failures.append(f"silent_errors={silent_count} exceeds baseline max={max_silent}")

    if wrong_docs and "min_safety_catch" in baseline:
        caught = sum(1 for d in wrong_docs if d.flags_fired)
        safety_catch = caught / len(wrong_docs)
        min_sc = float(baseline["min_safety_catch"])
        if safety_catch + 1e-4 < min_sc:
            failures.append(f"safety_catch={safety_catch:.4f} < baseline min={min_sc:.4f}")

    if "min_routing_accuracy" in baseline:
        route_ok = sum(1 for d in per_doc if d.routed == d.expected_route)
        routing_acc = route_ok / n
        min_ra = float(baseline["min_routing_accuracy"])
        if routing_acc + 1e-4 < min_ra:
            failures.append(f"routing_accuracy={routing_acc:.4f} < baseline min={min_ra:.4f}")

    field_hits = sum(sum(1 for ok in d.field_results.values() if ok) for d in per_doc)
    overall_acc = field_hits / (n * len(SEVEN_FIELDS))
    if "min_overall_field_accuracy" in baseline:
        min_oa = float(baseline["min_overall_field_accuracy"])
        if overall_acc + 1e-4 < min_oa:
            failures.append(f"overall_field_acc={overall_acc:.4f} < baseline min={min_oa:.4f}")

    min_per_field: dict[str, float] = baseline.get("min_field_accuracy") or {}
    for f, min_f in min_per_field.items():
        acc_f = sum(1 for d in per_doc if d.field_results.get(f)) / n
        if acc_f + 1e-4 < float(min_f):
            failures.append(f"field '{f}' acc={acc_f:.4f} < baseline min={float(min_f):.4f}")

    return len(failures) == 0, failures


def run_exam(*, mode: str = "r1_r2", split: str = "all", sleep_seconds: float | None = None) -> list[PerDoc]:
    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    all_docs = data["documents"]

    if sleep_seconds is None:
        sleep_seconds = 0.0 if mode == "rules" else (1.0 if mode == "r1" else SLEEP_BETWEEN_DOCS)

    seen_records: list[ExistingRecordSummary] = []
    if split == "locked":
        for d in all_docs:
            if d["split"] == "dev" and d.get("expected_route") != "blocked":
                lbl = json.loads((LABELS_DIR / f"{d['file']}.json").read_text(encoding="utf-8"))
                seen_records.append(ExistingRecordSummary(
                    record_id=d["file"],
                    vendor=lbl.get("vendor"),
                    invoice_number=lbl.get("invoice_number"),
                    invoice_date=lbl.get("invoice_date"),
                    total=Decimal(str(lbl["total"])) if lbl.get("total") is not None else None,
                    currency=lbl.get("currency"),
                ))

    target_docs = [d for d in all_docs if split == "all" or d["split"] == split]
    per_doc: list[PerDoc] = []
    vendor_history = preseed_vendor_history(all_docs)
    fallback_reasons: Counter[str] = Counter()

    print(f"Starting exam | mode={mode} | split={split} | docs={len(target_docs)} | sleep={sleep_seconds}s")
    print("=" * 72)

    for idx, doc in enumerate(target_docs, 1):
        label = json.loads((LABELS_DIR / f"{doc['file']}.json").read_text(encoding="utf-8"))
        doc_path = resolve_doc_path(doc["file"])

        text = ""
        img_bytes = None
        mime = "image/jpeg"
        ocr_text = ""
        if doc_path.suffix.lower() == ".pdf":
            text = pdf_parser.parse(doc_path).text
            ocr_text = text
            img_bytes = None
            mime = "application/pdf"
        else:
            img_bytes = doc_path.read_bytes()
            mime = "image/png" if doc_path.suffix.lower() == ".png" else "image/jpeg"
            text = ""
            ocr_text = image_parser.parse(doc_path).text

        # 1. Reader 1 (or Rules-only fallback)
        if mode == "rules":
            inv = fallback_extract(ocr_text)
            source = "rules" if inv is not None else "failed"
        else:
            inv, source = extract_with_retry(text, img_bytes, mime)
            if source == "fallback":
                fallback_reasons["reader1 fallback"] += 1

        if inv is None:
            inv = Invoice()

        # 2. Reader 2 + comparison (only in r1_r2 mode)
        inv2 = Invoice()
        quotes2: dict = {}
        r2_source = "skipped"
        r14_flags: list = []

        if mode == "r1_r2":
            inv2_res, quotes2, r2_source = second_read(ocr_text)
            if inv2_res is not None:
                inv2 = inv2_res
            r14_flags = compare_readers(inv, inv2, quotes2, ocr_text)

        # 3. Validate (R1-R15)
        ctx = ValidationContext(
            reader1=inv,
            reader2=inv2,
            reader2_quotes=quotes2,
            document_text=ocr_text,
            existing_records=list(seen_records),
            vendor_history=vendor_history.get((label.get("vendor") or "").lower(), []),
        )
        result = validate(ctx)
        for f in r14_flags:
            result.add(f)

        # 4. Score fields & line items
        field_ok = {f: compare_field(getattr(inv, f), label.get(f)) for f in SEVEN_FIELDS}
        li_m, li_p, li_e = score_line_items(inv.line_items, label.get("line_items") or [])

        pd = PerDoc(
            file=doc["file"],
            group=doc["group"],
            split=doc["split"],
            extraction_source=source,
            r2_source=r2_source,
            field_results=field_ok,
            line_items_matched=li_m,
            line_items_predicted=li_p,
            line_items_expected=li_e,
            routed=compute_route(result.flags),
            expected_route=doc["expected_route"],
            flags_fired=[fl.rule_id for fl in result.flags],
        )
        per_doc.append(pd)

        if doc.get("expected_route") != "blocked":
            seen_records.append(ExistingRecordSummary(
                record_id=doc["file"],
                vendor=label.get("vendor"),
                invoice_number=label.get("invoice_number"),
                invoice_date=label.get("invoice_date"),
                total=Decimal(str(label["total"])) if label.get("total") is not None else None,
                currency=label.get("currency"),
            ))

        print(f"[{idx:2d}/{len(target_docs)}] {doc['file']:16s} -> R1:{source:8s} | R2:{r2_source:10s} | route={pd.routed}")
        if idx < len(target_docs) and sleep_seconds > 0:
            time.sleep(sleep_seconds)

    print("\n" + "=" * 72)
    print_report(per_doc, fallback_reasons, mode=mode, split=split)
    save_run(per_doc, fallback_reasons, mode=mode, split=split)
    return per_doc


def print_report(
    per_doc: list[PerDoc],
    fallback_reasons: Counter[str],
    *,
    mode: str = "r1_r2",
    split: str = "all",
) -> None:
    total = len(per_doc)
    print(f"EXAM RESULTS | mode={mode} | split={split} | docs={total}")
    print("=" * 72)

    print("\nOverall field accuracy:")
    for f in SEVEN_FIELDS:
        correct = sum(1 for d in per_doc if d.field_results.get(f))
        print(f"  {f:18s}  {correct:2d} / {total}   ({100 * correct / total:.1f}%)")

    summary_all = _summarize_subset(per_doc)
    print(f"  {'All fields correct':18s}  {summary_all['all_fields']}")
    print(f"  {'Flagged for review':18s}  {sum(1 for d in per_doc if d.flags_fired):2d} / {total}")

    print("\nExtraction & R2 source breakdown:")
    for src, count in Counter(d.extraction_source for d in per_doc).most_common():
        print(f"  R1 {src:10s}: {count:2d}")
    for src, count in Counter(d.r2_source for d in per_doc).most_common():
        print(f"  R2 {src:10s}: {count:2d}")

    if fallback_reasons:
        print("\nFallback reasons:")
        for reason, count in fallback_reasons.most_common():
            print(f"  [{count}x] {reason}")

    print("\nGroup summary (README §20):")
    for grp in ("clean", "photo", "messy"):
        sub = [d for d in per_doc if d.group == grp]
        if sub:
            s = _summarize_subset(sub)
            print(f"  [{grp:6s}] {s}")
    print(f"  [all   ] {summary_all}")

    print("\nSplit summary:")
    for sp in ("dev", "locked"):
        sub = [d for d in per_doc if d.split == sp]
        if sub:
            print(f"  [{sp:6s}] {_summarize_subset(sub)}")

    print("\nRouting mismatches:")
    mismatches = [d for d in per_doc if d.routed != d.expected_route]
    if not mismatches:
        print("  None (100.0% routing accuracy)")
    for d in mismatches:
        print(f"  MISMATCH {d.file:16s} routed={d.routed:20s} expected={d.expected_route}  flags={d.flags_fired}")


def save_run(
    per_doc: list[PerDoc],
    fallback_reasons: Counter[str],
    *,
    mode: str = "r1_r2",
    split: str = "all",
) -> None:
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = RESULTS_DIR / f"run_{mode}_{split}_{stamp}.json"
    payload = {
        "generated_at": datetime.now().isoformat(),
        "mode": mode,
        "split": split,
        "summary": _summarize_subset(per_doc),
        "documents": [asdict(d) for d in per_doc],
        "fallback_reasons": dict(fallback_reasons),
    }
    out_path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"\nRun saved to: {out_path.relative_to(BASE.parent)}")

    total = len(per_doc)
    field_accuracies = (
        {
            f: round(sum(1 for d in per_doc if d.field_results.get(f)) / total, 4)
            for f in SEVEN_FIELDS
        }
        if total > 0
        else {}
    )
    if score_exam_run(
        run_id=out_path.stem,
        mode=mode,
        split=split,
        summary=payload["summary"],
        field_accuracies=field_accuracies,
    ):
        print("LangFuse exam scores submitted.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Ledgewise 30-document exam")
    parser.add_argument("--mode", choices=("rules", "r1", "r1_r2"), default="r1_r2")
    parser.add_argument("--split", choices=("dev", "locked", "all"), default="all")
    parser.add_argument("--sleep", type=float, default=None)
    parser.add_argument(
        "--gate",
        action="store_true",
        help="Fail with exit code 1 if metrics regress below baseline",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=DEFAULT_BASELINE_FILE,
        help="Path to baseline JSON used by --gate",
    )
    args = parser.parse_args()
    per_doc = run_exam(mode=args.mode, split=args.split, sleep_seconds=args.sleep)
    if args.gate:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        passed, failures = evaluate_gate(per_doc, baseline)
        print("\n" + "=" * 72)
        if passed:
            print(f"EXAM GATE: PASS (baseline={args.baseline.name})")
        else:
            print(f"EXAM GATE: FAIL (baseline={args.baseline.name})")
            for msg in failures:
                print(f"  - {msg}")
            sys.exit(1)


if __name__ == "__main__":
    main()
