"""Recent Third-Party Benchmark Runner (2024-2026 Dataset, 50 Invoices).

Scores Reader 1, Reader 2, R14 Disagreement, False-Alarm Rate,
Safety Catch Rate, and Silent Error Rate against eval/recent_third_party/ground_truth.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.graph.build import _compute_route  # noqa: E402
from app.graph.nodes.compare import compare_readers  # noqa: E402
from app.graph.nodes.extract import extract_with_source  # noqa: E402
from app.graph.nodes.second_read import second_read  # noqa: E402
from app.parsers import pdf as pdf_parser  # noqa: E402
from app.schemas import Invoice, ValidationContext, VendorHistoryEntry  # noqa: E402
from app.validation.rules import validate  # noqa: E402

BENCHMARK_DIR = Path(__file__).resolve().parent
INVOICES_DIR = BENCHMARK_DIR / "invoices"
GT_FILE = BENCHMARK_DIR / "ground_truth.json"
RESULTS_DIR = BENCHMARK_DIR / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

SEVEN_FIELDS = (
    "vendor", "invoice_number", "invoice_date", "currency",
    "subtotal", "tax", "total",
)
RETRY_DELAYS = [2.0, 4.0, 8.0]


def _render_pdf_first_page_png(pdf_path: Path) -> bytes | None:
    try:
        import io

        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(pdf_path))
        page = pdf[0]
        image = page.render(scale=2.0).to_pil()
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return None


def _extract_with_retry(text: str, img_bytes: bytes | None, mime: str) -> tuple[Invoice | None, str]:
    for delay in [0.0, *RETRY_DELAYS]:
        if delay > 0:
            time.sleep(delay)
        inv, source = extract_with_source(text, img_bytes, mime)
        if source == "gemini":
            return inv, source
    return None, "failed"


def _eq(actual: Any, expected: Any, field_name: str) -> bool:
    if expected is None:
        return actual is None
    if actual is None:
        return False
    if field_name in ("subtotal", "tax", "total"):
        try:
            return abs(Decimal(str(actual)) - Decimal(str(expected))) <= Decimal("0.01")
        except Exception:
            return False
    if field_name == "invoice_date":
        return str(actual) == str(expected)
    return str(actual).strip().lower() == str(expected).strip().lower()


def _preseed_vendor_history(docs: list[dict[str, Any]]) -> dict[str, list[VendorHistoryEntry]]:
    by_vendor: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for d in docs:
        v = (d.get("vendor") or "").strip().lower()
        if v and d.get("total") is not None:
            by_vendor[v].append((float(d["total"]), d.get("currency") or "USD"))
    history: dict[str, list[VendorHistoryEntry]] = defaultdict(list)
    for v, pairs in by_vendor.items():
        med = median(p[0] for p in pairs)
        curr = Counter(p[1] for p in pairs).most_common(1)[0][0]
        for i in range(5):
            history[v].append(VendorHistoryEntry(
                invoice_number=f"PAST-{v[:3].upper()}-{i}",
                invoice_date=date.today() - timedelta(days=30 * (i + 1)),
                total=Decimal(str(round(med, 2))),
                currency=curr,
            ))
    return history


def run_benchmark(label: str = "recent_v1", limit: int | None = None, sleep_s: float = 7.0) -> Path:
    gt_data = json.loads(GT_FILE.read_text(encoding="utf-8"))
    all_docs = gt_data["documents"]
    documents = all_docs[:limit] if limit else all_docs
    vendor_history_map = _preseed_vendor_history(all_docs)

    print("\n========================================================")
    print(f"  RECENT THIRD-PARTY BENCHMARK (2024-2026): [{label.upper()}]")
    print(f"  Total Invoices: {len(documents)} | Money Tol: <= 0.01")
    print(f"  Rate Limit Delay: {sleep_s}s per doc")
    print("========================================================\n")

    results = []
    r1_correct = 0
    r1_total = 0
    r2_correct = 0
    r2_total = 0
    r14_fired_count = 0
    strict_routes: Counter[str] = Counter()
    op_routes: Counter[str] = Counter()
    rule_counts: Counter[str] = Counter()
    model_sources: Counter[str] = Counter()

    # 5-metric scorecard counters (evaluated on Operational recurring-vendor routing)
    valid_clean_total = 0
    false_alarm_count = 0
    invalid_or_wrong_total = 0
    safety_catch_count = 0
    silent_errors = 0

    for idx, doc in enumerate(documents, start=1):
        filename = doc["file"]
        pdf_path = INVOICES_DIR / filename
        print(f"[{idx:02d}/{len(documents):02d}] {filename[:36]:<36}", end=" ... ", flush=True)

        if not pdf_path.exists():
            print("FILE MISSING!")
            continue

        parsed = pdf_parser.parse(pdf_path)
        doc_text = parsed.text
        img_bytes = _render_pdf_first_page_png(pdf_path)

        # 1. Reader 1 with 503 retry
        inv1, r1_src = _extract_with_retry(doc_text, img_bytes, "image/png")

        # 2. Reader 2 blind second read
        inv2, quotes, r2_src = second_read(doc_text)
        model_sources[r2_src] += 1

        # 3. Compare readers
        r14_flags = compare_readers(inv1 or Invoice(), inv2, quotes, doc_text)

        # 4A. Strict Cold-Start Validation (empty vendor history)
        strict_ctx = ValidationContext(
            reader1=inv1 or Invoice(),
            reader2=inv2,
            reader2_quotes=quotes,
            document_text=doc_text,
            existing_records=[],
            vendor_history=[],
        )
        strict_res = validate(strict_ctx)
        for fl in r14_flags:
            strict_res.add(fl)
        strict_route = _compute_route(strict_res.flags)

        # 4B. Operational Routing (recurring vendor history, keeping R2 active!)
        v_key = ((inv1.vendor if inv1 and inv1.vendor else doc.get("vendor")) or "").strip().lower()
        op_ctx = ValidationContext(
            reader1=inv1 or Invoice(),
            reader2=inv2,
            reader2_quotes=quotes,
            document_text=doc_text,
            existing_records=[],
            vendor_history=vendor_history_map.get(v_key, []),
        )
        op_res = validate(op_ctx)
        for fl in r14_flags:
            op_res.add(fl)
        op_route = _compute_route(op_res.flags)
        op_flags = sorted({f.rule_id for f in op_res.flags})

        has_r14 = "R14" in op_flags
        if has_r14:
            r14_fired_count += 1
        strict_routes[strict_route] += 1
        op_routes[op_route] += 1
        for rid in op_flags:
            rule_counts[rid] += 1

        # 5. Score all 7 fields
        doc_r1_matches = {}
        doc_r2_matches = {}
        for f in SEVEN_FIELDS:
            exp_val = doc.get(f)
            r1_val = getattr(inv1, f, None) if inv1 else None
            r2_val = getattr(inv2, f, None) if inv2 else None
            m1 = _eq(r1_val, exp_val, f)
            m2 = _eq(r2_val, exp_val, f)
            doc_r1_matches[f] = m1
            doc_r2_matches[f] = m2
            r1_total += 1
            r2_total += 1
            if m1:
                r1_correct += 1
            if m2:
                r2_correct += 1

        all_r1_ok = all(doc_r1_matches.values())
        exp_route = doc.get("expected_route", "auto_approve")

        # False-alarm / Safety-catch / Silent-error tracking
        if exp_route == "auto_approve" and all_r1_ok:
            valid_clean_total += 1
            if op_route != "auto_approve":
                false_alarm_count += 1
        else:
            invalid_or_wrong_total += 1
            if op_route != "auto_approve":
                safety_catch_count += 1

        is_silent_error = op_route == "auto_approve" and (
            not all_r1_ok or exp_route != "auto_approve"
        )
        if is_silent_error:
            silent_errors += 1

        r1_acc_doc = sum(1 for v in doc_r1_matches.values() if v) / len(SEVEN_FIELDS) * 100
        r2_acc_doc = sum(1 for v in doc_r2_matches.values() if v) / len(SEVEN_FIELDS) * 100
        print(
            f"R1:{r1_acc_doc:4.0f}% | R2:{r2_acc_doc:4.0f}% | R14:{'YES' if has_r14 else 'no '} "
            f"| strict={strict_route:<17s} | route={op_route}"
        )

        results.append({
            "doc_id": doc["doc_id"],
            "file": filename,
            "category": doc["category"],
            "reader1_source": r1_src,
            "reader2_source": r2_src,
            "strict_route": strict_route,
            "route": op_route,
            "expected_route": exp_route,
            "r14_fired": has_r14,
            "flags_fired": op_flags,
            "r14_messages": [f.message for f in op_res.flags if f.rule_id == "R14"],
            "all_r1_fields_correct": all_r1_ok,
            "silent_error": is_silent_error,
            "r1_matches": doc_r1_matches,
            "r2_matches": doc_r2_matches,
            "r1_extracted": inv1.model_dump(mode="json") if inv1 else None,
            "r2_extracted": inv2.model_dump(mode="json") if inv2 else None,
        })

        if idx < len(documents) and sleep_s > 0:
            time.sleep(sleep_s)

    n = len(results)
    r1_acc = (r1_correct / max(1, r1_total)) * 100
    r2_acc = (r2_correct / max(1, r2_total)) * 100
    r14_rate = (r14_fired_count / max(1, n)) * 100
    false_alarm_rate = (
        (false_alarm_count / valid_clean_total) * 100 if valid_clean_total else 0.0
    )
    safety_catch_rate = (
        (safety_catch_count / invalid_or_wrong_total) * 100 if invalid_or_wrong_total else 100.0
    )
    silent_rate = (silent_errors / max(1, n)) * 100

    summary = {
        "benchmark_label": label,
        "timestamp": datetime.now().isoformat(),
        "total_documents": n,
        "reader1_field_accuracy_pct": round(r1_acc, 2),
        "reader1_correct_fields": f"{r1_correct}/{r1_total}",
        "reader2_field_accuracy_pct": round(r2_acc, 2),
        "reader2_correct_fields": f"{r2_correct}/{r2_total}",
        "r14_disagreement_rate_pct": round(r14_rate, 2),
        "r14_disagreement_count": f"{r14_fired_count}/{n}",
        "false_alarm_rate_pct": round(false_alarm_rate, 2),
        "false_alarm_count": f"{false_alarm_count}/{valid_clean_total}",
        "safety_catch_rate_pct": round(safety_catch_rate, 2),
        "safety_catch_count": f"{safety_catch_count}/{invalid_or_wrong_total}",
        "silent_errors": silent_errors,
        "silent_error_rate_pct": round(silent_rate, 2),
        "strict_routes": dict(strict_routes),
        "operational_routes": dict(op_routes),
        "rule_counts": dict(rule_counts.most_common()),
        "reader2_sources": dict(model_sources),
        "documents": results,
    }

    out_file = RESULTS_DIR / f"benchmark_{label}.json"
    out_file.write_text(json.dumps(summary, indent=2, default=str) + "\n", encoding="utf-8")

    print("\n" + "=" * 68)
    print(f"  RECENT THIRD-PARTY BENCHMARK [{label.upper()}] COMPLETED")
    print("=" * 68)
    print(f"Total Documents:                 {n}")
    print(f"1. Reader 1 Field Accuracy:      {r1_acc:.1f}% ({r1_correct}/{r1_total})")
    print(f"   Reader 2 Field Accuracy:      {r2_acc:.1f}% ({r2_correct}/{r2_total})")
    print(f"2. R14 Disagreement Rate:        {r14_rate:.1f}% ({r14_fired_count}/{n})")
    print(f"3. False-Alarm Rate:             {false_alarm_rate:.1f}% ({false_alarm_count}/{valid_clean_total})")
    print(f"4. Safety Catch Rate:            {safety_catch_rate:.1f}% ({safety_catch_count}/{invalid_or_wrong_total})")
    print(f"5. Silent Error Rate:            {silent_rate:.1f}% ({silent_errors}/{n})")
    print(f"Strict Routes (cold-start):      {dict(strict_routes)}")
    print(f"Operational Routes (recurring):  {dict(op_routes)}")
    print(f"Rule Counts:                     {dict(rule_counts.most_common())}")
    print(f"Reader 2 Providers Used:         {dict(model_sources)}")
    print(f"Results saved to:                {out_file}\n")
    return out_file


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="recent_v1")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--sleep", type=float, default=7.0)
    args = parser.parse_args()
    run_benchmark(label=args.label, limit=args.limit, sleep_s=args.sleep)
