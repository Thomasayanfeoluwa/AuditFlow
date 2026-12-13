"""Generate one redacted correction exam case for Phase 15 learning loop."""

from __future__ import annotations

import json
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

EVAL_DIR = Path(__file__).resolve().parent
DOCS_DIR = EVAL_DIR / "docs"
LABELS_DIR = EVAL_DIR / "labels"
CASES_FILE = EVAL_DIR / "cases.json"

CASE_ENTRY = {
    "file": "learning_01.pdf",
    "group": "messy",
    "split": "dev",
    "source_type": "redacted_correction",
    "layout": "redacted_balance_forward",
    "trap": "learning_loop_redacted_balance_forward",
    "duplicate_of": None,
    "near_duplicate_of": None,
    "vendor": "Redacted Freight Ltd",
    "invoice_number": "LRN-2026-001",
    "invoice_date": "2026-05-18",
    "currency": "USD",
    "subtotal": 850.00,
    "tax": 68.00,
    "total": 918.00,
    "line_items": [],
    "expected_route": "auto_approve",
    "expected_flags": [],
}

LABEL_ENTRY = {
    "file": "learning_01.pdf",
    "group": "messy",
    "split": "dev",
    "vendor": "Redacted Freight Ltd",
    "invoice_number": "LRN-2026-001",
    "invoice_date": "2026-05-18",
    "currency": "USD",
    "subtotal": 850.00,
    "tax": 68.00,
    "total": 918.00,
    "line_items": [],
    "expected_route": "auto_approve",
    "trap": "learning_loop_redacted_balance_forward",
}


def build_learning_case() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    LABELS_DIR.mkdir(parents=True, exist_ok=True)

    pdf_path = DOCS_DIR / "learning_01.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=LETTER)
    y = 740
    lines = [
        "INVOICE",
        "Vendor: Redacted Freight Ltd",
        "Bill To: [REDACTED CUSTOMER]",
        "Invoice Number: LRN-2026-001",
        "Order Ref: PO-99104",
        "Invoice Date: 2026-05-18",
        "Due Date: 2026-06-17",
        "Currency: USD",
        "",
        "Subtotal: 850.00",
        "Tax: 68.00",
        "Total: 918.00",
        "",
        "Note: Prior statement balance of $1,200.00 handled separately.",
    ]
    c.setFont("Helvetica", 11)
    for line in lines:
        c.drawString(54, y, line)
        y -= 20
    c.save()

    label_path = LABELS_DIR / "learning_01.pdf.json"
    label_path.write_text(json.dumps(LABEL_ENTRY, indent=2) + "\n", encoding="utf-8")

    cases_data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    docs = cases_data["documents"]
    replaced = False
    for i, d in enumerate(docs):
        if d.get("file") == "learning_01.pdf":
            docs[i] = CASE_ENTRY
            replaced = True
            break
    if not replaced:
        docs.append(CASE_ENTRY)
    CASES_FILE.write_text(json.dumps(cases_data, indent=2) + "\n", encoding="utf-8")
    print("[OK] Wrote learning_01.pdf, learning_01.pdf.json, and updated cases.json")


if __name__ == "__main__":
    build_learning_case()
